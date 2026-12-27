#!/usr/bin/env python3
import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
import os
from pathlib import Path
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time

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


def drive(command, env, steps):
    """Run a program on a terminal; for each (text to wait for, keys) type the keys once the text shows."""
    child, terminal = pty.fork()
    if not child:
        os.execve(command[0], command, env)
    screen = ""
    for expected, keys in [*steps, (None, "")]:
        deadline = time.time() + 8
        while expected is None or expected not in screen:
            assert time.time() < deadline, f"never saw {expected!r} in {screen!r}"
            if not select.select([terminal], [], [], 1)[0]:
                continue
            try:
                data = os.read(terminal, 65536)
            except OSError:
                data = b""
            if not data:
                assert expected is None, f"it ended before {expected!r}: {screen!r}"
                return os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
            screen += data.decode(errors="ignore")
        screen = ""
        os.write(terminal, keys.encode())


many = [{"id": f"i{n}", "todo": f"thing {n}"} for n in range(1, 36)]
state, chosen = typed("d12", many)
assert not chosen and "[12] thing 12" in pending.prompt(state, many), "show the item, strike nothing yet"
assert typed("d12\n", many)[1] == ["i12"] and typed("35\r", many)[1] == ["i35"]
assert typed("o2\n", many)[1] == ["i2"] and not typed("d40\n", many)[1] and not typed("d12\033\n", many)[1]
assert typed("d12\x7f\n", many)[1] == ["i1"], "backspace edits the number"
state, _ = typed("d12", many)
assert pending.press(state, "\n", many[3:])[1] == "i12", "the choice follows the item, not its position"
few = many[:9]
two = [{"id": "x", "todo": "看两处：① 打 (408) 555-0100 ② 看账单"}, {"id": "y", "todo": "打 (408) 555-0100，按 1) 再说"}]
assert "写着 2 步" in pending.prompt(typed("d1", two)[0], two) and "步" not in pending.prompt(typed("d2", two)[0], two)
assert pending.steps("1）登录 2) 改 3）退出") == 3 and "步" not in pending.prompt({**pending.IDLE, "picked": "x"}, two)
body = "\n".join(["head", *("字" * 30 for _ in range(20))])  # each of the 20 lines takes two rows of 40 columns
screen, page = pending.paged(body, "keys", 0, (40, 12))
assert screen.startswith("head") and screen.endswith("keys") and "第 1/" in screen and page == 0, screen
assert len(screen.split("\n")) <= 11 and all(len(row.encode("gbk")) <= 40 for row in screen.split("\n")), "it fits"
pages = int(re.search(r"第 1/([0-9]+) 页", screen)[1])
every = [pending.paged(body, "keys", n, (40, 12))[0].split("\n")[:-2] for n in range(pages)]
assert sum(every, []) == pending.fold(body, 40), "the pages together are the whole list"
assert pending.paged(body, "keys", 99, (40, 12))[1] == pages - 1 and pending.paged("a", "keys", 3, (40, 12)) == ("a\nkeys", 0)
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

    # Work items, with the real CLI: a hub store that registers a second one.
    real = shutil.which("work")
    assert real, "work is not on PATH (check.sh puts the built generation there)"
    (home / "bin/work").symlink_to(real)
    hub, other, plain = home / "hub/.work", home / "other/.work", home / "plain"
    plain.mkdir()
    for store in (hub, other):
        store.parent.mkdir()
        subprocess.run([real, "init"], cwd=store.parent, env=env, check=True, capture_output=True)
    with (hub / "config.yaml").open("a") as config:
        config.write("stores:\n  me: .work\n  bee: ../other/.work\n  aged: ../other/.work # an older name\n")
    env["WORK_ACTOR"] = "lane"

    def work(store, *a):
        ran = subprocess.run([real, "--json", "--store", str(store), *a], capture_output=True, text=True, env=env, check=True)
        return json.loads(ran.stdout)

    show = lambda store, identifier: work(store, "show", identifier)["item"]
    run = lambda *a, cwd=plain: subprocess.run([sys.executable, "-I", str(script), *a], capture_output=True, text=True,
                                               env=env, cwd=cwd)
    cards = lambda: [json.loads(p.read_text()) for p in (home / "pending").glob("*.json")]
    ids = lambda: {card["id"] for card in cards()}
    day = lambda n: (datetime.date.today() + datetime.timedelta(days=n)).isoformat()
    for card in cards():
        run("done", card["id"])
    assert run("list").stdout.strip() == "没有等你处理的事。" and run("count").stdout.strip() == "0"

    env["AGENT_PENDING_STORE"] = str(hub)
    filed = run("add", "sign the form", "--why", "rent", "--url", "https://example.com/f", "--deadline", day(2),
                "--no-float", cwd=other.parent)
    assert filed.stdout.strip() == "bee:W-0001" and not filed.stderr, (filed.stdout, filed.stderr)
    item = show(other, "W-0001")
    assert (item["blocked_on"], item["status"], item["ask"]) == ("xj", "blocked", "sign the form（rent）"), item
    assert item["links"] == ["https://example.com/f"] and item["deadline"] == day(2) and "next" not in item
    filed = run("add", "x" * 100, "--no-float")
    assert filed.stdout.strip() == "me:W-0001" and "最晚哪天动手" in filed.stderr, "outside a store it goes to the hub"
    assert len(show(hub, "W-0001")["title"]) == 80 and show(hub, "W-0001")["ask"].startswith("x" * 100)

    # The list: due within a week or overdue in full, the rest as one line. Case of the name does not matter.
    work(hub, "new", "late", "blocked_on=Xj", "ask=pay the bill", "next=agent note", "deadline=" + day(-3))
    work(hub, "new", "far", "blocked_on=xj", "ask=renew the card", "deadline=" + day(30))
    work(hub, "new", "agent work", "blocked_on=someone", "ask=not yours")
    listed = run("list").stdout
    assert "pay the bill" in listed and "过期 3 天" in listed and "agent note" not in listed, listed
    assert listed.index("pay the bill") < listed.index("sign the form") and "等你处理 2 项" in listed
    assert "另有 2 条，其中 1 条没写期限" in listed and "renew the card" not in listed and "not yours" not in listed
    everything = run("list", "--all").stdout
    assert "renew the card" in everything and "x" * 100 in everything and "另有" not in everything

    # --id: the old question is shown before it is replaced, the agent's own note stays.
    asked = run("add", "pay it by phone", "--id", "me:W-0002", "--deadline", day(1), "--no-float")
    assert asked.stdout.strip() == "me:W-0002" and "pay the bill" in asked.stderr, asked.stderr
    item = show(hub, "W-0002")
    assert item["ask"] == "pay it by phone" and item["next"] == "agent note" and item["deadline"] == day(1)
    assert len([c for c in cards() if c["work"]["id"] == "W-0002"]) == 1
    assert run("add", "pay it by phone", "--id", "me:W-0002", "--no-float").returncode == 0
    assert len([c for c in cards() if c["work"]["id"] == "W-0002"]) == 1, "asking again replaces the card"
    assert show(hub, "W-0002")["deadline"] == day(1), "without --deadline the item keeps its own"
    work(hub, "new", "over", "status=done")
    assert run("add", "again", "--id", "me:W-0005").returncode, "a finished work item is not listed"
    assert run("add", "again", "--id", "me:W-0999").returncode, "an unknown work item is not listed"

    # done answers the item and never closes it; of two cards on one item the first leaves it waiting.
    closed = run("done", "bee:W-0001", "signed", "today")
    assert closed.returncode == 0 and "work ask" in closed.stderr, closed.stderr
    item = show(other, "W-0001")
    assert item["status"] == "active" and "blocked_on" not in item and item["answers"][0]["answer"] == "signed today"
    assert run("done", "bee:W-0001").returncode, "it no longer waits"
    old = lambda name, **extra: (home / f"pending/{name}.json").write_text(json.dumps(
        {"id": name, "todo": "step " + name, "why": "", "url": "", "where": "", "session": None, "window": None,
         "block": "", "done_file": "", "created": 1, "expires": 2, **extra}))
    link = lambda store, identifier: {"id": identifier, "store": str(store.resolve())}
    old("aaaaaaaa", work=link(hub, "W-0003"))
    old("bbbbbbbb", work=link(hub, "W-0003"))
    listed = run("list").stdout
    assert "step" not in listed and "另有 2 条" in listed, "a card hides behind its item, and does not expire"
    first = run("done", "aaaaaaaa")
    assert first.returncode == 0 and first.stderr and show(hub, "W-0003")["blocked_on"] == "xj"
    assert run("done", "bbbbbbbb").returncode == 0 and "blocked_on" not in show(hub, "W-0003")

    # Handoffs and reminders that expire stay on this machine.
    before = len(work(hub, "ls", "-a")["items"])
    run("add", "press enter", "--done-file", str(home / "never"), "--no-float")
    run("add", "three people wait", "--ttl-hours", "24", "--no-float")
    assert len(work(hub, "ls", "-a")["items"]) == before
    assert "press enter" in run("list").stdout and "three people wait" in run("list").stdout
    for card in cards():
        if not card.get("work"):
            run("done", card["id"])

    # check: a card goes once its item stopped waiting; a sent draft answers its item.
    work(hub, "ask", "W-0004", "call them")
    old("cccccccc", work=link(hub, "W-0004"))
    assert run("check").returncode == 0 and "cccccccc" in ids(), "still waiting"
    work(hub, "answer", "W-0004", "called")
    assert run("check").returncode == 0 and "cccccccc" not in ids() and history()[-1] == "work answered"
    left = ids()
    mail(drafts=draft)
    sent = run("add", "send the reply", "--gmail-draft", "d1", "--deadline", day(0), "--no-float").stdout.strip()
    assert run("check").returncode == 0 and "今天" in run("list").stdout and len(ids() - left) == 1
    mail(drafts=gone, threads={"messages": [{"labelIds": ["SENT"], "internalDate": "9999999999000"}]})
    assert run("check").returncode == 0 and ids() == left and history()[-1] == "sent"
    assert "blocked_on" not in show(hub, sent.split(":")[1])

    # A store that cannot be read is named with its numbers, and stays in the count.
    for title in ("one", "two"):
        work(other, "new", title, "blocked_on=xj", "ask=do " + title, "deadline=" + day(1))
    old("dddddddd", work=link(other, "W-0003"))
    assert run("check").returncode == 0
    counted = run("count").stdout.strip()
    assert re.fullmatch(r"3 [(]..:..[)]", counted), counted
    file = other / "items/W-0003.yaml"
    kept = file.read_text()
    file.write_text("title: [broken")
    listed = run("list").stdout
    assert "bee 读不到 W-0003" in listed and "do one" in listed and "step dddddddd" in listed, listed
    assert run("check").returncode and run("count").stdout.strip()[0] == "3" and "dddddddd" in ids()
    other.rename(home / "away")
    listed = run("list").stdout
    assert "bee 读不到 W-0002、W-0003" in listed or "bee 读不到 W-0003、W-0002" in listed, listed
    assert "pay it by phone" in listed and run("count").stdout.strip()[0] == "3"
    (home / "away").rename(other)
    file.write_text(kept)
    config = (hub / "config.yaml").read_text()
    (hub / "config.yaml").write_text("stores: [")
    assert "登记表读不到" in run("list").stdout and run("check").returncode
    assert run("add", "nowhere to file it").returncode, "an unreadable registry is an error, not a local card"
    (hub / "config.yaml").write_text(config)
    assert run("check").returncode == 0 and "读不到" not in run("list").stdout
    run("done", "dddddddd")

    # The layer itself: unfold the rest, strike one item (Enter confirms), and it closes when nothing is left.
    work(other, "answer", "W-0002", "ok")
    ui = [sys.executable, "-I", str(script), "ui"]
    small = {**env, "LINES": "8", "COLUMNS": "60"}
    assert drive(ui, small, [("[1] pay it by phone", " "), ("第 2/", "b"), ("[1] pay it by phone", "q")]) == 0
    assert drive(ui, env, [("另有 1 条", "a"), ("只看快到期的", "2"), ("没有记下窗口", "d1"), ("划掉 [1] pay it by phone", "\r"),
                           ("等你处理 1 项", "o1"), ("没有链接", "d1\r")]) == 0
    assert not cards() and "blocked_on" not in show(hub, "W-0002") and "blocked_on" not in show(hub, "W-0001")
    assert show(hub, "W-0002")["answers"][-1]["by"] == "xj", "a strike in the layer is the owner's"

    # What the layer lists for one pane: everything it asked for, whenever it is due.
    todo = {"id": "me:W-1", "work": {"id": "W-1", "store": "s"}, "todo": "t", "deadline": None, "url": "", "where": ""}
    card = {"id": "c", "work": todo["work"], "url": "u", "where": "here", "raised_by": "block:a"}
    shown, rest = pending.board([card], [todo], raised_by="block:a")
    assert [i["id"] for i in shown] == ["me:W-1"] and shown[0]["where"] == "here" and shown[0]["url"] == "u" and not rest
    assert pending.board([card], [todo], raised_by="block:b") == ([], [])
    assert pending.board([card], [todo])[1][0]["id"] == "me:W-1" and pending.board([card], [])[0] == [card]
    # A store this machine never had is a note, not a failure; one that was read here before is.
    config = (hub / "config.yaml").read_text()
    (hub / "config.yaml").write_text(config + "  elsewhere: ../elsewhere/.work\n")
    listed = run("list").stdout
    assert "这台没有 elsewhere，" in listed and "读不到" not in listed and run("check").returncode == 0, listed
    other.rename(home / "away")
    listed = run("list").stdout
    assert "bee 读不到" in listed and "这台没有 elsewhere，" in listed and run("check").returncode, listed
    (home / "away").rename(other)
    (hub / "config.yaml").write_text(config)
    assert run("check").returncode == 0
    assert sorted(json.loads((home / "pending/tally").read_text())["read"].values()) == ["bee", "me"]

    # One stuck file times out the registry and its own store; the others are still listed, nothing claims zero.
    work(other, "new", "stuck", "blocked_on=xj", "ask=do stuck", "deadline=" + day(1))
    work(hub, "new", "fine", "blocked_on=xj", "ask=do fine", "deadline=" + day(1))
    assert run("check").returncode == 0
    os.environ.update({name: env[name] for name in ("AGENT_PENDING_DIR", "AGENT_PENDING_STORE")})
    quick, late = pending.work, lambda *a, **k: (None, "work TimeoutExpired")
    pending.work = lambda *a, **k: (late if "stores" in a or str(other.resolve()) in a else quick)(*a, **k)
    listed, unread, _ = pending.waiting()
    assert [i["todo"] for i in listed] == ["do fine"], listed
    assert "登记表读不到，只读了以前读到过的 2 个库" in unread[0] and "bee 读不到 W-" in unread[1], unread
    assert pending.count().startswith("2 ("), pending.count()
    os.environ["AGENT_PENDING_DIR"] = str(home / "fresh")
    assert pending.waiting()[1][0].startswith("待办登记表读不到，也从没读到过，不知道有几条") and not pending.tally()["at"]
    pending.work = lambda *a, **k: (late if str(other.resolve()) in a else quick)(*a, **k)
    assert pending.waiting()[1] == ["bee 读不到，也从没读到过，不知道有几条: work TimeoutExpired"]
    pending.work = quick
    del os.environ["AGENT_PENDING_DIR"], os.environ["AGENT_PENDING_STORE"]
    work(other, "answer", show(other, "W-0004")["id"], "ok")
    for item in work(hub, "ls", "-w", "blocked_on=xj")["items"]:
        work(hub, "answer", item["id"], "ok")

    # A lost switch file is reported and the count stays; without a tally it is off, and only this machine counts.
    work(hub, "new", "three", "blocked_on=xj", "ask=do three", "deadline=" + day(1))
    assert run("check").returncode == 0 and run("count").stdout.startswith("1 (")
    del env["AGENT_PENDING_STORE"], env["WORK_ACTOR"]
    listed = run("list").stdout
    assert "work-store 不见了" in listed and "时有 1 条" in listed and "do three" not in listed, listed
    assert run("check").returncode and run("count").stdout.startswith("1 (")
    switch = home / ".config/public-dotfiles/work-store"
    switch.parent.mkdir(parents=True)
    switch.write_text("~/hub/.work\n")
    assert run("check").returncode == 0 and "do three" in run("list").stdout, "the file turns it on"
    switch.unlink()
    (home / "pending/tally").unlink()
    assert "不见了" not in run("list").stdout and run("check").returncode == 0 and run("count").stdout.strip() == "0"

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

