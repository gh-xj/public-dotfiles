#!/usr/bin/env python3
import base64
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile

repo = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("hook", repo / "scripts/rex-resume-hook.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

settings = json.loads((repo / "config/claude/settings.json").read_text())
assert '"$HOME/.local/bin/agent-rex-resume"' in {h["command"] for e in settings["hooks"]["SessionStart"] for h in e["hooks"]}


def owner(table, agent="claude"):
    """Resolve the owner for a fake process table {pid: (ppid, tty, name, argv)}; the hook's parent is pid 10."""
    hook.process = table.get
    os.getppid = lambda: 10
    return hook.agent_process(agent)


wrapper = (1, "ttys001", "python3", ["python3", "/x/claude-shape/claude"])
assert owner({10: (20, "??", "sh", []), 20: (1, "ttys001", "claude", ["claude"])}) == (20, "/dev/ttys001")
assert owner({10: (30, "ttys002", "claude", ["claude"]), 30: wrapper}) == (30, "/dev/ttys001")
# A Claude started from another session's shell tool has no terminal: it must not take over the pane.
assert owner({10: (20, "??", "claude", ["claude", "-p"]), 20: (1, "ttys001", "claude", ["claude"])}) is None
assert owner({10: (20, "ttys003", "codex", ["codex"])}, "codex") == (10, "/dev/ttys003")

with tempfile.NamedTemporaryFile() as tty:
    hook.agent_process = lambda agent: (4242, tty.name)
    os.environ["OSC7577_TOKEN"] = "dummy-token-replace-me"
    sys.stdin = io.StringIO(json.dumps({"session_id": "abc", "cwd": "/tmp/work"}))
    hook.main()
    report = re.fullmatch(rb"\x1b\]7577;(.*):mac=([0-9a-f]{64})\x1b\\", Path(tty.name).read_bytes())
body, mac = report.group(1).decode(), report.group(2).decode()
assert mac == hashlib.sha256(f"{body}:dummy-token-replace-me".encode()).hexdigest()
fields = dict(pair.split("=", 1) for pair in body.split(":"))
assert fields["pid"] == "4242"
assert [base64.b64decode(a).decode() for a in fields["argv"].split(",")] == ["claude", "--resume", "abc"]
assert base64.b64decode(fields["cwd"]).decode() == "/tmp/work"
# Codex hooks get no token in their environment: it comes from the Codex process.
codex = json.loads((repo / "config/codex/hooks.json").read_text())
assert '"$HOME/.local/bin/agent-rex-resume" codex' in {h["command"] for e in codex["hooks"]["SessionStart"] for h in e["hooks"]}
with tempfile.NamedTemporaryFile() as tty:
    hook.agent_process = lambda agent: (4343, tty.name)
    hook.process_token = lambda pid: "dummy-token-replace-me" if pid == 4343 else None
    del os.environ["OSC7577_TOKEN"]
    sys.stdin = io.StringIO(json.dumps({"session_id": "xyz", "cwd": "/tmp/work"}))
    hook.main("codex")
    sent = Path(tty.name).read_bytes().decode()
argv = re.search(r":argv=([^:]*):", sent).group(1)
assert [base64.b64decode(a).decode() for a in argv.split(",")] == ["codex", "resume", "xyz"]
print("Rex resume hook checks passed")
