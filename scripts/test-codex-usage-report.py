#!/usr/bin/env python3
"""Fixture tests for codex-usage-report with synthetic sessions."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("cur", Path(__file__).with_name("codex-usage-report.py"))
cur = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cur)


def usage(i, c, o, r):
    return {"input_tokens": i, "cached_input_tokens": c, "output_tokens": o,
            "reasoning_output_tokens": r, "total_tokens": i + o}


def tc(ts, last, cumulative):
    return {"timestamp": ts, "type": "event_msg", "payload": {"type": "token_count", "info": {
        "last_token_usage": last, "total_token_usage": cumulative}}}


SECRET = "SECRET-PROMPT-TEXT"
a = [
    {"timestamp": "2026-01-01T00:00:00Z", "type": "session_meta", "payload": {"id": "sess-a", "cwd": "/work/alpha"}},
    {"timestamp": "2026-01-01T00:00:01Z", "type": "turn_context", "payload": {"cwd": "/work/alpha", "model": "m1"}},
    {"timestamp": "2026-01-01T00:00:02Z", "type": "response_item",
     "payload": {"type": "function_call", "name": "shell", "arguments": SECRET}},
    {"timestamp": "2026-01-01T00:00:02Z", "type": "response_item",
     "payload": {"type": "custom_tool_call", "name": "apply_patch", "input": SECRET}},
    {"timestamp": "2026-01-01T00:00:03Z", "type": "response_item",
     "payload": {"type": "message", "content": SECRET}},
    tc("2026-01-01T00:00:04Z", usage(100, 40, 10, 5), usage(100, 40, 10, 5)),
    tc("2026-01-02T00:00:04Z", usage(50, 20, 20, 0), usage(150, 60, 30, 5)),
    {"timestamp": "2026-01-02T00:00:05Z", "type": "event_msg", "payload": {"type": "task_complete"}},
    {"timestamp": "2026-01-02T00:00:06Z", "type": "event_msg", "payload": {"type": "token_count", "info": None}},
]
b = [{"timestamp": "2026-01-03T00:00:00Z", "type": "session_meta", "payload": {"id": "sess-b"}},
     tc("2026-01-03T00:00:01Z", usage(1, 0, 1, 0), usage(1, 0, 1, 0))]

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    (root / "2026" / "01").mkdir(parents=True)
    (root / "2026/01/a.jsonl").write_text("\n".join(json.dumps(r) for r in a) + "\nnot json\n[1]\n")
    (root / "2026/01/b.jsonl").write_text("\n".join(json.dumps(r) for r in b))
    (root / "2026/01/empty.jsonl").write_text("")

    rep = cur.build(root, None, 10)
    top = rep["sessions"][0]
    assert top["session"] == "sess-a" and top["cwd"] == "/work/alpha" and top["model"] == "m1"
    # delta sum (110 + 70), not cumulative (150 + 180 ...)
    assert top["input"] == 150 and top["cached_input"] == 60 and top["output"] == 30
    assert top["reasoning"] == 5 and top["total"] == 180 and top["turns"] == 1 and top["tool_calls"] == 2
    assert rep["sessions"][1]["session"] == "sess-b" and rep["sessions"][1]["cwd"] is None
    assert rep["days"]["2026-01-01"]["total"] == 110 and rep["days"]["2026-01-02"]["total"] == 70
    assert {t["tool"] for t in rep["tools"]} == {"shell", "apply_patch"}
    assert rep["projects"][0]["cwd"] == "/work/alpha"

    since = cur.parse_since("2026-01-02")
    assert cur.build(root, since, 10)["sessions"][0]["total"] == 70
    assert len(cur.build(root, None, 1)["sessions"]) == 1
    assert cur.parse_since("7d") < cur.parse_since("24h")

    out = json.dumps(cur.build(root, None, 10)) + cur.table(cur.build(root, None, 10))
    assert SECRET not in out
    assert cur.main(["--sessions", str(root), "--format", "json"]) == 0
    assert cur.main(["--sessions", str(root / "missing")]) == 0
    assert cur.main(["--since", "garbage"]) == 2
print("codex-usage-report tests passed")
