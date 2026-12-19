#!/usr/bin/env python3
"""Synthetic hook payload tests for agent-sendmessage-guard."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
script = Path(__file__).with_name("agent-sendmessage-guard.py")


def run(env, cmd, payload, raw=None):
    e = {**os.environ, **env}
    e.pop("AGENT_SENDMESSAGE_DEDUP", None)
    e.update(env)
    data = raw if raw is not None else json.dumps(payload)
    return subprocess.run([sys.executable, str(script), cmd], input=data, text=True,
                          capture_output=True, env=e)


def send(env, to, text, sid="s1"):
    return run(env, "pre-tool", {"session_id": sid, "tool_name": "SendMessage",
                                 "tool_input": {"to": to, "message": text}})


with tempfile.TemporaryDirectory() as tmp:
    env = {"XDG_STATE_HOME": tmp, "XDG_CONFIG_HOME": tmp + "/cfg", "AGENT_SENDMESSAGE_CONFIG": tmp + "/none.json"}
    r = send(env, "peer", "Build is at 10:15 ready")
    assert r.returncode == 0, r.stderr
    r = send(env, "peer", "build is at 11:42  ready")
    assert r.returncode == 2 and "Duplicate" in r.stderr
    assert send(env, "other", "Build is at 10:15 ready").returncode == 0
    assert send(env, "peer", "Build is at 10:15 ready", sid="s2").returncode == 0
    assert send(env, "peer", "different").returncode == 0
    for ack in ("ok", "Thanks!", "got it.", "收到", "好的。"):
        assert send(env, "peer", ack).returncode == 2, ack
    assert send(env, "peer", "ok but the deploy failed").returncode == 0
    assert send(env, "peer", "ok urgent").returncode == 0
    assert send(env, "peer", "收到,但是有错误").returncode == 0

    # TTL via config
    cfg = Path(tmp) / "cfg.json"
    cfg.write_text(json.dumps({"ttl_hours": 0, "ack_patterns": ["ping"]}))
    env2 = {**env, "AGENT_SENDMESSAGE_CONFIG": str(cfg)}
    assert send(env2, "peer", "same text", sid="t").returncode == 0
    assert send(env2, "peer", "same text", sid="t").returncode == 0
    assert send(env2, "peer", "ping", sid="t").returncode == 2
    assert send(env2, "peer", "ok", sid="t").returncode == 0

    # fail-open and off switch
    assert run(env, "pre-tool", None, raw="{not json").returncode == 0
    assert run(env, "pre-tool", {"tool_name": "Bash", "tool_input": {}}).returncode == 0
    assert run(env, "pre-tool", {"tool_name": "SendMessage", "tool_input": "x"}).returncode == 0
    assert run({**env, "XDG_STATE_HOME": "/dev/null/x"}, "pre-tool", {
        "session_id": "z", "tool_name": "SendMessage", "tool_input": {"to": "a", "message": "hi"}}).returncode == 0
    assert run({**env, "AGENT_SENDMESSAGE_DEDUP": "off"}, "pre-tool", {
        "session_id": "s1", "tool_name": "SendMessage", "tool_input": {"to": "peer", "message": "ok"}}
    ).returncode == 0
    assert not list(Path(tmp, "agent-sendmessage/sessions").glob("*.tmp*"))

    # FYI: unregistered receiver passes through
    assert send(env, "rx", "FYI: heads up").returncode == 0
    assert not Path(tmp, "agent-sendmessage/inbox/rx.jsonl").exists()
    # register via empty drain
    renv = {**env, "AGENT_SENDMESSAGE_ID": "rx"}
    r = run(renv, "drain", {"session_id": "rs"})
    assert r.returncode == 0 and r.stdout == ""
    r = send(env, "rx", "fyi: first note")
    assert r.returncode == 2 and "deferred" in r.stderr
    assert send(env, "rx", "FYI: second note").returncode == 2
    assert send(env, "rx", "FYI: failed job").returncode == 0  # exempt passes
    out = json.loads(run(renv, "drain", {"session_id": "rs"}).stdout)["hookSpecificOutput"]
    assert out["hookEventName"] == "UserPromptSubmit"
    assert "first note" in out["additionalContext"] and "second note" in out["additionalContext"]
    assert run(renv, "drain", {"session_id": "rs"}).stdout == ""  # drained once
    assert Path(tmp, "agent-sendmessage/inbox/rx.read.jsonl").read_text().count("\n") == 2

    # char cap: remainder rotates to the next turn
    for i in range(3):
        send(env, "rx", "FYI: " + str(i) * 7000)
    first = json.loads(run(renv, "drain", {}).stdout)["hookSpecificOutput"]["additionalContext"]
    assert "0000000" in first and "2222222" not in first
    second = json.loads(run(renv, "drain", {}).stdout)["hookSpecificOutput"]["additionalContext"]
    assert "1111111" in second

    # receivers alias map
    cfg.write_text(json.dumps({"receivers": {"nick": "rx"}}))
    assert send(env2, "nick", "FYI: via alias").returncode == 2
print("agent-sendmessage-guard tests passed")
