#!/usr/bin/env python3
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

script = Path(__file__).resolve().parent / "agent-pending.py"
spec = importlib.util.spec_from_file_location("agent_pending", script)
pending = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pending)


def typed(keys, listed):
    """Every id chosen while pressing keys, and the final state."""
    state, chosen = pending.IDLE, []
    for key in keys:
        state, picked = pending.press(state, key, listed)
        if picked:
            chosen.append(picked)
    return state, chosen


many = [{"id": f"i{n}", "todo": f"thing {n}"} for n in range(1, 36)]
state, chosen = typed("d12", many)
assert not chosen and "[12] thing 12" in pending.prompt(state, many), "show the item, strike nothing yet"
assert typed("d12\n", many)[1] == ["i12"] and typed("35\r", many)[1] == ["i35"]
assert typed("o2\n", many)[1] == ["i2"] and not typed("d40\n", many)[1] and not typed("d12\033\n", many)[1]
assert typed("d12\x7f\n", many)[1] == ["i1"], "backspace edits the number"
state, _ = typed("d12", many)
assert pending.press(state, "\n", many[3:])[1] == "i12", "the choice follows the item, not its position"
few = many[:9]
assert typed("3", few)[1] == ["i3"] and not typed("d3", few)[1] and typed("d3\n", few)[1] == ["i3"]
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

    linked = run("add", "on a site", "--url", "https://example.com", "--ttl-hours", "0").stdout.strip()
    assert "on a site" in run("list").stdout and "不过期" in run("list").stdout, "a linked item never expires"
    assert run("done", linked).returncode == 0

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

    # Reply waits: a local server stands in for AgentMail.
    seen, answer = [], {"status": 200, "messages": []}

    class Mail(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, self.headers["Authorization"]))
            self.send_response(answer["status"])
            self.end_headers()
            self.wfile.write(json.dumps({"messages": answer["messages"]}).encode())

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Mail)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env["AGENTMAIL_API_URL"] = f"http://127.0.0.1:{server.server_port}/v0"
    wait = ("add", "click allow", "--block", "", "--reply-from", "bot@example.test", "--reply-inbox", "me@example.test")
    security = home / "bin/security"
    security.write_text("#!/bin/sh\nexit 44\n")
    security.chmod(0o755)
    assert run(*wait).returncode, "without a key the wait is not listed"
    env["AGENTMAIL_API_KEY"] = "test-key"
    assert run("add", "half", "--reply-from", "bot@example.test").returncode
    identifier = run(*wait).stdout.strip()
    assert run("check").returncode == 0 and identifier in run("list").stdout, "no reply yet"
    path, authorization = seen[-1]
    assert path.startswith("/v0/inboxes/me%40example.test/messages?") and "from=bot%40example.test" in path, path
    assert "after=" in path and authorization == "Bearer test-key"
    answer["status"] = 401
    failed = run("check")
    assert failed.returncode and "AgentMail 401" in run("list").stdout and "test-key" not in failed.stderr
    answer.update(status=200, messages=[{"from": "bot@example.test"}])
    assert run("check").returncode == 0 and history()[-1] == "replied"
    server.shutdown()

    # Work items: a fake `work` answers from a status file the test rewrites.
    work = home / "bin/work"
    work.write_text(f"#!{sys.executable}\n"
                    "import json, pathlib, sys\n"
                    f"status = pathlib.Path({str(home / 'work-status')!r}).read_text()\n"
                    "if not status: sys.exit('no such item')\n"
                    f"print(json.dumps({{'item': {{'status': status}}, 'store': {str(home / '.work')!r}}}))\n")
    work.chmod(0o755)
    state = lambda status: (home / "work-status").write_text(status)
    step = ("add", "change the password", "--block", "", "--work", "W-0001")
    state("done")
    assert run(*step).returncode, "a finished work item is not listed"
    state("")
    assert run(*step).returncode, "an unreadable work item is not listed"
    state("waiting")
    identifier = run(*step).stdout.strip()
    assert run("check").returncode == 0 and identifier in run("list").stdout, "still open"
    state("")
    assert run("check").returncode and identifier in run("list").stdout, "an unreadable store keeps the item"
    state("cancelled")
    assert run("check").returncode == 0 and history()[-1] == "work cancelled"

    # Adding from a Rex pane pops one unfocused layer for that pane; a fake rex records what it is asked.
    calls = home / "rex-calls"
    rex.write_text(f"#!{sys.executable}\n"
                   "import json, pathlib, sys\n"
                   "a = sys.argv[1:]\n"
                   "if a[:2] == ['block', 'inspect']: print(json.dumps({'session_id': 's', 'block': {'window_id': 'w'}}))\n"
                   "elif a[:2] == ['api', 'call']:\n"
                   f"    open({str(calls)!r}, 'a').write(a[-1] + '\\n')\n"
                   "    print(json.dumps({'block_ids': ['block:layer'], 'layer_id': 'l'}))\n"
                   "else: print('{}')\n")
    layers = lambda: [json.loads(x) for x in calls.read_text().splitlines()] if calls.exists() else []
    env["REX_BLOCK"] = "block:agent"
    assert run("add", "quiet", "--no-float").returncode == 0 and not layers()
    first = run("add", "first", "--url", "https://example.com")
    assert first.returncode == 0 and len(first.stdout.split()) == 1, (first.stdout, first.stderr)
    assert run("add", "second").returncode == 0 and len(layers()) == 1, "one layer per pane"
    assert layers()[0]["focus"] is False and layers()[0]["layout"]["block"]["options"]["command"][-2:] == \
        ["--raised-by", "block:agent"]
    rex.write_text("#!/bin/sh\nexit 1\n")
    env["REX_BLOCK"] = "block:other"
    failed = run("add", "no rex")
    assert failed.returncode == 0 and failed.stdout.strip() and "no layer" in failed.stderr, "listing never fails"

