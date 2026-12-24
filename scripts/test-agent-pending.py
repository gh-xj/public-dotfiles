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

    # Gmail drafts: a fake gws answers from a file the test rewrites.
    fake = home / "bin/gws"
    fake.parent.mkdir()
    fake.write_text(f"#!{sys.executable}\n"
                    "import json, pathlib, sys\n"
                    f"print(json.dumps(json.loads(pathlib.Path({str(home / 'mail.json')!r}).read_text())[sys.argv[3]]))\n")
    fake.chmod(0o755)
    env["PATH"] = f"{fake.parent}:{env['PATH']}"
    mail = lambda **answers: (home / "mail.json").write_text(json.dumps(answers))
    gone = {"error": {"code": 404, "message": "not found"}}
    denied = {"error": {"code": 401, "message": "no credentials"}}
    draft = {"message": {"id": "m2", "threadId": "t1"}}
    mail(drafts=denied)
    assert run("add", "reply", "--gmail-draft", "d1").returncode, "an unwatchable draft is not listed"

    def watched():
        mail(drafts=draft)
        return run("add", "reply", "--block", "", "--gmail-draft", "d1").stdout.strip()

    identifier = watched()
    assert run("check").returncode == 0 and identifier in run("list").stdout, "an unsent draft stays"
    for answers in ({"drafts": denied}, {"drafts": gone, "threads": gone}):
        mail(**answers)
        assert run("check").returncode and "自动检查失败" in run("list").stdout, answers
    mail(drafts=gone, threads={"messages": [{"labelIds": ["SENT"], "internalDate": "9999999999000"}]})
    assert run("check").returncode == 0 and history()[-1] == "sent"
    watched()
    mail(drafts=gone, threads={"messages": [{"labelIds": ["SENT"], "internalDate": "1000"}]})
    assert run("check").returncode == 0 and history()[-1] == "draft deleted", "an older sent mail is not this draft"

    # Panes: a fake rex that, like the real one, finds another session's block only when told where to look.
    rex = home / "bin/rex"
    rex.write_text(f"#!{sys.executable}\n"
                   "import sys\n"
                   "a = sys.argv[1:]\n"
                   "block = a[4] if a[2:3] == ['-s'] else a[2]\n"
                   "if block == 'block:alive' and a[2:4] == ['-s', block]:\n"
                   "    sys.exit(print('{\\\"session_id\\\": \\\"s\\\", \\\"block\\\": {}}'))\n"
                   "sys.exit(f'Error: block target \"{block}\" not found')\n")
    rex.chmod(0o755)
    run("add", "handoff-alive", "--block", "block:alive", "--done-file", str(home / "never"))
    run("add", "handoff-gone", "--block", "block:gone", "--done-file", str(home / "never"))
    run("add", "manual-gone", "--block", "block:gone")
    listed = run("list").stdout
    assert "handoff-alive" in listed and "manual-gone" in listed and "handoff-gone" not in listed, listed
