#!/usr/bin/env python3
"""Privacy-preserving Codex usage report from session JSONL (stdlib only).

Reads only structural fields: session_meta, turn_context, response_item tool
names, task_complete and event_msg token_count deltas. Message text and tool
arguments are never read into output. Session ids and cwd paths are printed.
Token usage uses last_token_usage (per-update delta); cumulative totals are
never summed.
"""
import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

FIELDS = ("input", "cached_input", "output", "reasoning", "total")
KEYS = {"input": "input_tokens", "cached_input": "cached_input_tokens",
        "output": "output_tokens", "reasoning": "reasoning_output_tokens",
        "total": "total_tokens"}


def parse_since(value):
    m = re.fullmatch(r"(\d+)([dh])", value)
    if m:
        n = int(m.group(1))
        return datetime.now(timezone.utc) - (timedelta(days=n) if m.group(2) == "d" else timedelta(hours=n))
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def parse_ts(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def blank():
    return {"turns": 0, "tool_calls": 0, **{f: 0 for f in FIELDS}}


def add_usage(bucket, usage):
    for f in FIELDS:
        v = usage.get(KEYS[f])
        if isinstance(v, int):
            bucket[f] += v


def scan(path, since):
    """Yield per-file summary; malformed lines and missing fields are skipped."""
    sid, cwd, model = path.stem, None, None
    days = defaultdict(blank)
    tools = Counter()
    total = blank()
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if not isinstance(rec, dict):
                continue
            p = rec.get("payload")
            if not isinstance(p, dict):
                continue
            kind, ptype = rec.get("type"), p.get("type")
            ts = parse_ts(rec.get("timestamp"))
            if ts and since and ts < since:
                continue
            day = ts.date().isoformat() if ts else "unknown"
            if kind == "session_meta":
                sid = p.get("id") or sid
                cwd = p.get("cwd") or cwd
            elif kind == "turn_context":
                cwd = p.get("cwd") or cwd
                model = p.get("model") or model
            elif kind == "response_item" and ptype in ("function_call", "custom_tool_call"):
                name = p.get("name")
                if isinstance(name, str):
                    tools[name] += 1
                    total["tool_calls"] += 1
                    days[day]["tool_calls"] += 1
            elif kind == "event_msg" and ptype == "task_complete":
                total["turns"] += 1
                days[day]["turns"] += 1
            elif kind == "event_msg" and ptype == "token_count":
                info = p.get("info")
                last = info.get("last_token_usage") if isinstance(info, dict) else None
                if isinstance(last, dict):
                    add_usage(total, last)
                    add_usage(days[day], last)
    return {"session": sid, "cwd": cwd, "model": model, "usage": total,
            "days": days, "tools": tools}


def build(root, since, top):
    sessions = []
    for path in sorted(Path(root).expanduser().rglob("*.jsonl")):
        s = scan(path, since)
        u = s["usage"]
        if any(u[k] for k in u):
            sessions.append(s)
    per_day, projects, tools = defaultdict(blank), defaultdict(blank), Counter()
    for s in sessions:
        for d, b in s["days"].items():
            for k, v in b.items():
                per_day[d][k] += v
        for k, v in s["usage"].items():
            projects[s["cwd"] or "unknown"][k] += v
        tools.update(s["tools"])
    ranked = sorted(sessions, key=lambda s: -s["usage"]["total"])[:top]
    return {
        "sessions": [{"session": s["session"], "cwd": s["cwd"], "model": s["model"], **s["usage"]} for s in ranked],
        "days": {d: per_day[d] for d in sorted(per_day)},
        "projects": [{"cwd": c, **b} for c, b in sorted(projects.items(), key=lambda kv: -kv[1]["total"])[:top]],
        "tools": [{"tool": t, "calls": n} for t, n in tools.most_common(top)],
    }


def table(rep):
    out = ["Top sessions (session, total, input, cached, output, reasoning, turns, tools, cwd)"]
    for s in rep["sessions"]:
        out.append("  ".join(str(x) for x in (s["session"], s["total"], s["input"], s["cached_input"],
                                              s["output"], s["reasoning"], s["turns"], s["tool_calls"], s["cwd"])))
    out.append("\nPer day (day, total, input, cached, output, reasoning, turns, tools)")
    for d, b in rep["days"].items():
        out.append("  ".join(str(x) for x in (d, b["total"], b["input"], b["cached_input"], b["output"],
                                              b["reasoning"], b["turns"], b["tool_calls"])))
    out.append("\nTop projects (cwd, total)")
    out += [f"{p['cwd']}  {p['total']}" for p in rep["projects"]]
    out.append("\nTop tools (tool, calls)")
    out += [f"{t['tool']}  {t['calls']}" for t in rep["tools"]]
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sessions", default="~/.codex/sessions")
    ap.add_argument("--since", help="7d, 24h or ISO date")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--format", choices=("table", "json"), default="table")
    a = ap.parse_args(argv)
    try:
        since = parse_since(a.since) if a.since else None
    except ValueError:
        print("invalid --since", file=sys.stderr)
        return 2
    rep = build(a.sessions, since, a.top)
    print(json.dumps(rep, indent=2) if a.format == "json" else table(rep))
    return 0


if __name__ == "__main__":
    sys.exit(main())
