#!/usr/bin/env python3
"""Opt-in SendMessage dedup/ack guard and deferred FYI inbox (stdlib, fail-open).

  agent-sendmessage-guard pre-tool   PreToolUse hook, matcher SendMessage
  agent-sendmessage-guard drain      UserPromptSubmit hook for a receiver

pre-tool exits 2 with a reason on stderr to refuse: a repeat of the last
message to the same recipient within the TTL, a pure acknowledgement, or an
"FYI:" message to a receiver that registered a drain hook (it is queued and
delivered on that receiver's next prompt). Malformed input or any internal
error allows the send. AGENT_SENDMESSAGE_DEDUP=off disables everything.

Optional config at $XDG_CONFIG_HOME/agent-sendmessage/config.json (or the path
in AGENT_SENDMESSAGE_CONFIG): ttl_hours, ack_patterns, exempt_patterns (regex
lists replacing the defaults), receivers (recipient name -> receiver id).
A receiver id defaults to the recipient name; a drain hook identifies itself
with AGENT_SENDMESSAGE_ID, else its session_id.
"""
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

TTL_HOURS = 6
DRAIN_CHARS = 12000
ACK = [r"(ok|okay|k|ack|acked|noted|thanks|thank you|thx|got it|understood|sounds good|will do|done)",
       r"(收到|好的|好|嗯|谢谢|明白|了解|知道了|没问题)"]
EXEMPT = [r"fail|error|approv|urgent|owner|block|denied|cannot|can't",
          r"失败|错误|紧急|批准|阻塞|无法"]


def state_dir():
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local/state")
    return Path(base) / "agent-sendmessage"


def load_config():
    path = os.environ.get("AGENT_SENDMESSAGE_CONFIG") or str(
        Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "agent-sendmessage/config.json")
    try:
        cfg = json.loads(Path(path).read_text())
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def safe(name):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", str(name))[:120] or "_"


def normalize(text):
    text = re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\s*([ap]m)?\b", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def is_ack(norm, cfg):
    stripped = re.sub(r"[\s.!?,~。！？，、]+", " ", norm).strip()
    return any(re.fullmatch(p, stripped) for p in cfg.get("ack_patterns", ACK))


def is_exempt(norm, cfg):
    return any(re.search(p, norm) for p in cfg.get("exempt_patterns", EXEMPT))


def receiver_id(cfg, recipient):
    m = cfg.get("receivers")
    return safe(m.get(recipient, recipient) if isinstance(m, dict) else recipient)


def pre_tool(payload, cfg, now):
    """Return a refusal reason or None."""
    if payload.get("tool_name") != "SendMessage":
        return None
    inp = payload.get("tool_input")
    if not isinstance(inp, dict):
        return None
    to, text = inp.get("to"), inp.get("message")
    if not isinstance(to, str) or not isinstance(text, str) or not text.strip():
        return None
    norm = normalize(text)
    if is_exempt(norm, cfg):
        return None
    root = state_dir()
    if norm.startswith("fyi:"):
        rid = receiver_id(cfg, to)
        if (root / "receivers" / rid).exists():
            line = json.dumps({"from": payload.get("session_id"), "text": text, "at": int(now)})
            inbox = root / "inbox" / f"{rid}.jsonl"
            inbox.parent.mkdir(parents=True, exist_ok=True)
            with inbox.open("a") as fh:
                fh.write(line + "\n")
            return "FYI deferred to the receiver's next turn; do not resend."
        return None
    if is_ack(norm, cfg):
        return "Pure acknowledgement refused; send only when it carries new information."
    ttl = float(cfg.get("ttl_hours", TTL_HOURS)) * 3600
    sess = root / "sessions" / f"{safe(payload.get('session_id') or '_')}.json"
    try:
        sent = json.loads(sess.read_text())
        sent = sent if isinstance(sent, dict) else {}
    except (OSError, ValueError):
        sent = {}
    digest = hashlib.sha256(norm.encode()).hexdigest()
    prev = sent.get(to)
    if isinstance(prev, dict) and prev.get("hash") == digest and now - prev.get("at", 0) < ttl:
        return f"Duplicate of the last message to this recipient within {cfg.get('ttl_hours', TTL_HOURS)}h."
    sent[to] = {"hash": digest, "at": now}
    atomic_write(sess, json.dumps(sent))
    return None


def drain(payload, cfg):
    """Register this receiver and return additionalContext JSON or None."""
    rid = safe(os.environ.get("AGENT_SENDMESSAGE_ID") or payload.get("session_id") or "_")
    root = state_dir()
    marker = root / "receivers" / rid
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    inbox = root / "inbox" / f"{rid}.jsonl"
    claimed = inbox.with_name(f"{rid}.draining.{os.getpid()}")
    try:
        os.replace(inbox, claimed)
    except OSError:
        return None
    lines = claimed.read_text(errors="replace").splitlines()
    out, used, rest = [], 0, []
    for i, line in enumerate(lines):
        try:
            item = json.loads(line)
            msg = f"FYI from {item.get('from')}: {item.get('text')}"
        except ValueError:
            continue
        if out and used + len(msg) > DRAIN_CHARS:
            rest = lines[i:]
            break
        out.append(msg[:DRAIN_CHARS])
        used += len(msg)
    with inbox.with_suffix(".read.jsonl").open("a") as fh:
        fh.write("".join(l + "\n" for l in lines[: len(lines) - len(rest)]))
    if rest:
        with inbox.open("a") as fh:
            fh.write("".join(l + "\n" for l in rest))
    claimed.unlink()
    if not out:
        return None
    return json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                              "additionalContext": "\n".join(out)}})


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if os.environ.get("AGENT_SENDMESSAGE_DEDUP", "").lower() == "off" or not argv:
        return 0
    try:
        payload = json.loads(sys.stdin.read() or "{}")
        if not isinstance(payload, dict):
            return 0
        cfg = load_config()
        if argv[0] == "pre-tool":
            reason = pre_tool(payload, cfg, time.time())
            if reason:
                print(reason, file=sys.stderr)
                return 2
        elif argv[0] == "drain":
            out = drain(payload, cfg)
            if out:
                print(out)
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
