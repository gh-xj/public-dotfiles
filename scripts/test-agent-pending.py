#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

script = Path(__file__).resolve().parent / "agent-pending.py"
with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    env = {"HOME": tmp, "PATH": "/usr/bin:/bin", "AGENT_PENDING_DIR": str(home / "pending")}
    run = lambda *a: subprocess.run([sys.executable, "-I", str(script), *a], capture_output=True, text=True, env=env)
    history = lambda: [json.loads(x)["outcome"] for x in (home / "pending/history.jsonl").read_text().splitlines()]

    first = run("add", "send the draft\033[2J", "--why", "reply waits").stdout.strip()
    listed = run("list").stdout
    assert "send the draft" in listed and "\033" not in listed, "item text must not drive the terminal"
    assert run("count").stdout.strip() == "1"
    assert run("done", first).returncode == 0 and run("done", first).returncode != 0
    assert run("done", "../x").returncode != 0

    run("add", "from a file", "--done-file", str(home / "flag"))
    run("add", "stale", "--ttl-hours", "0")
    assert run("count").stdout.strip() == "1", "expired items leave the list"
    (home / "flag").touch()
    assert run("count").stdout.strip() == "0"
    assert history() == ["marked done", "expired", "done"], history()

    # Without a reachable Rex server an item tied to a block stays: only "not found" removes it.
    run("add", "handoff", "--block", "block:nope")
    assert "handoff" in run("list").stdout
