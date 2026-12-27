#!/usr/bin/env python3
"""What waits for a human, in one floating Rex layer: `work` items, and panes stuck right now.

The `work` stores are the only ledger. Every open item whose blocked_on is the owner is read live from
all registered stores; those due within a week or overdue are listed, the rest is one line. The registry
is the config.yaml of the store named in ~/.config/public-dotfiles/work-store (or AGENT_PENDING_STORE);
without that file the list is only what is on this machine. To turn it off on purpose, also delete the
tally in the state directory: a tally without that file is reported as a lost file.

`add` makes a work item wait for the owner (--id), or files a new one in the store it runs from, and
pops an unfocused layer over that window (--no-float to skip). `done` answers the item, so it goes back
to its agent; it never closes it. The small JSON cards here hold what a store cannot: the pane that
asked, and what `check` watches. A card stands on its own when it is a handoff (--done-file; it goes when
the file appears or its pane is gone) or a reminder that expires (--ttl-hours). Otherwise it hides behind
its work item, and only while that item was really read, so nothing leaves the list silently. Every
removed card is appended to history.jsonl.

`check`, run by a launchd job, answers an item once its Gmail draft was sent or deleted (read through
gws) or the awaited mail reached an AgentMail inbox, drops cards whose item no longer waits, and writes
the tally that `count` prints.

The AgentMail key comes from AGENTMAIL_API_KEY or the login Keychain service
`agent-pending-agentmail`; scope it to that one inbox with only message_read.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import tempfile
import termios
import time
import tty
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid

DEFAULT_TTL_HOURS = 14 * 24
FINISHED = ("done", "cancelled")
OWNER = "xj"
TURN = (OWNER, "owner")  # matched inside blocked_on, case ignored; `work ask` writes "owner" by default
SOON_DAYS = 7
SWITCH = Path("~/.config/public-dotfiles/work-store")
REREAD_SECONDS = 60


def root():
    path = Path(os.getenv("AGENT_PENDING_DIR") or Path.home() / ".local/state/public-dotfiles/pending")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def tool(name):
    # A GUI-launched Rex server has a narrow PATH that may not include the CLI.
    home = Path.home()
    fallbacks = (home / ".local/bin", home / ".local/state/nix/profiles/home-manager/home-path/bin",
                 "/opt/homebrew/bin", "/usr/local/bin")
    return shutil.which(name) or next((f"{d}/{name}" for d in fallbacks if os.access(f"{d}/{name}", os.X_OK)), name)


def rex(*args):
    try:
        return subprocess.run([os.getenv("REX_CLI") or tool("rex"), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(args, 1, "", str(error))


def rex_json(*args):
    done = rex(*args)
    try:
        return json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        return None


def inspect(block, *args):
    # A bare block ID resolves only inside the caller's own session; naming it as the session finds it anywhere.
    return ("block", "inspect", "-s", block, block, *args)


def locate(block):
    """session, window and a readable position for a block; empty when Rex cannot say."""
    info = rex_json(*inspect(block, "--json"))
    if not info:
        return {}
    session, window = info["session_id"], info["block"].get("window_id")
    listed = rex_json("window", "list", "-s", session, "--json") or {}
    where = listed.get("label", "")
    for number, item in enumerate(listed.get("windows", []), 1):
        if item.get("window_id") == window:
            where += f" › {number}:{item.get('label', '')}"
    title = info["block"].get("label")
    return {"session": session, "window": window, "where": where + (f"「{title}」" if title else "")}


def block_gone(block):
    done = rex(*inspect(block, "--json"))
    # Only a definite "not found" removes an item; a server that does not answer keeps it.
    return done.returncode != 0 and "not found" in done.stderr


def remove(path, item, outcome):
    try:
        path.unlink()
    except FileNotFoundError:
        return
    with (root() / "history.jsonl").open("a") as history:
        history.write(json.dumps({**item, "outcome": outcome, "closed": time.time()}, ensure_ascii=False) + "\n")


def items():
    """The cards on this machine, oldest first."""
    live = []
    for path in root().glob("*.json"):
        try:
            item = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if item.get("done_file") and Path(item["done_file"]).exists():
            remove(path, item, "done")
        elif not (item.get("url") or item.get("work")) and time.time() >= item["expires"]:
            remove(path, item, "expired")
        # Only a handoff (it has a done file) dies with its pane; other items still wait for the human.
        elif item.get("done_file") and item.get("block") and block_gone(item["block"]):
            remove(path, item, "block closed")
        else:
            live.append(item)
    return sorted(live, key=lambda item: item["created"])


def gws(config, resource, params):
    """One read-only Gmail call: (result, None), or (None, error dict)."""
    env = dict(os.environ, GOOGLE_WORKSPACE_CLI_CONFIG_DIR=config)
    command = ["gws", "gmail", "users", resource, "get", "--params", json.dumps({"userId": "me", **params})]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=60, env=env)
        answer = json.loads(done.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        return None, {"code": None, "message": type(error).__name__}
    if "error" in answer:
        return None, answer["error"]
    return (answer, None) if done.returncode == 0 else (None, {"code": None, "message": "gws failed"})


def gmail_outcome(item):
    """"sent" or "draft deleted" once the draft is gone, None while it waits. Raises if unknown."""
    mail = item["gmail"]
    _, error = gws(mail["config"], "drafts", {"id": mail["draft"], "format": "minimal"})
    if not error:
        return None
    if error.get("code") != 404:
        raise RuntimeError(f"{error.get('code')} {error.get('message')}")
    # A wrong account also answers 404, so the draft only counts as gone if its thread is readable.
    thread, error = gws(mail["config"], "threads", {"id": mail["thread"], "format": "minimal"})
    if error:
        if error.get("code") == 404 and mail.get("alone"):
            return "draft deleted"  # a thread that held only the draft disappears with it
        raise RuntimeError(f"{error.get('code')} {error.get('message')}")
    sent = any("SENT" in m.get("labelIds", []) and int(m.get("internalDate", 0)) / 1000 >= item["created"] - 60
               for m in thread.get("messages", []))
    return "sent" if sent else "draft deleted"


def agentmail_key():
    if os.getenv("AGENTMAIL_API_KEY"):
        return os.environ["AGENTMAIL_API_KEY"]
    try:
        done = subprocess.run(["security", "find-generic-password", "-s", "agent-pending-agentmail", "-w"],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def replies(wait, since):
    """Mail from the awaited sender that arrived after `since`. Raises if unknown."""
    key = agentmail_key()
    if not key:
        raise RuntimeError("no AgentMail key in the Keychain")
    base = os.getenv("AGENTMAIL_API_URL") or "https://api.agentmail.to/v0"
    query = {"from": wait["from"], "limit": 1,
             "after": datetime.fromtimestamp(since, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if wait.get("subject"):
        query["subject"] = wait["subject"]
    url = f"{base}/inboxes/{urllib.parse.quote(wait['inbox'], safe='')}/messages?{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(url, headers={"User-Agent": "agent-pending"})
    request.add_unredirected_header("Authorization", "Bearer " + key)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)["messages"]
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"AgentMail {error.code} {error.reason}") from None
    except (OSError, ValueError, KeyError) as error:
        raise RuntimeError(f"AgentMail {type(error).__name__}") from None


def work(*args, actor=""):
    """(answer, error) of one `work` call. A store with a broken item file gives both."""
    actor = actor or os.getenv("WORK_ACTOR") or "agent-pending"
    try:
        done = subprocess.run([tool("work"), "--json", "--actor", actor, *args], capture_output=True, text=True, timeout=15)
        answer = json.loads(done.stdout) if done.stdout.strip() else None
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        return None, "work " + type(error).__name__
    return answer, "" if done.returncode == 0 else " ".join(done.stderr.split()) or "work failed"


def hub():
    """The store that registers the others; "" when this machine has none."""
    path = os.getenv("AGENT_PENDING_STORE")
    if path is None:
        try:
            path = SWITCH.expanduser().read_text().strip()
        except OSError:
            path = ""
    return os.path.expanduser(path)


def stores():
    """{store path: name}. A store registered twice goes by the name written first. Raises if unknown."""
    answer, error = work("--store", hub(), "stores")
    if error or not answer:
        raise RuntimeError(error or "work stores failed")
    try:
        text = (Path(hub()) / "config.yaml").read_text()  # `work stores` sorts by name
    except OSError:
        text = ""

    def written(store):
        line = re.search(rf"^\s+{re.escape(store['name'])}:", text, re.M)
        return line.start() if line else len(text)

    named = {}
    for store in sorted(answer["stores"], key=written):
        named.setdefault(str(Path(store["path"]).resolve()), store["name"])
    named.setdefault(str(Path(hub()).resolve()), "")
    return named


def key(card):
    return (card["work"]["store"], card["work"]["id"]) if card.get("work") else None


def waits(item):
    return item["status"] not in FINISHED and any(name in str(item.get("blocked_on") or "").lower() for name in TURN)


def find(ref, store=""):
    """(item, store path) for `W-0001` (in `store`, else the one `work` finds from here) or `name:W-0001`."""
    where = store or (hub() if ":" in ref else "")
    answer, error = work(*(["--store", where] if where else []), "show", ref)
    if error or not answer:
        raise RuntimeError(f"{ref}: {error[:200]}")
    return answer["item"], str(Path(answer["store"]).resolve())


def tally():
    """What the last full read saw: {"at": time, "stores": {path: [[id, deadline], ...]}, "read": {path: name}}.

    "read" holds every store this machine has ever read.
    """
    try:
        return json.loads((root() / "tally").read_text())
    except (OSError, ValueError):
        return {"at": 0, "stores": {}}


def clock(at):
    then = datetime.fromtimestamp(at)
    return then.strftime("%H:%M" if then.date() == date.today() else "%m-%d %H:%M")


def waiting():
    """(work items that wait for the owner, as cards; a line per store that could not be read; stores not kept here)."""
    before = tally()
    read = dict(before.get("read") or {})
    if not hub():
        known = sum(map(len, before["stores"].values()))
        return [], [f"开关文件 {SWITCH} 不见了，各库的单都没列出，{clock(before['at'])} 时有 {known} 条"] if before["at"] else [], []
    unread = []
    try:
        named = stores()
        read = {path: name for path, name in named.items() if path in read}
    except RuntimeError as error:  # it opens every store, so one stuck file is enough
        what = f"只读了以前读到过的 {len(read)} 个库" if read else "也从没读到过，不知道有几条"
        named, unread = dict(read), [f"待办登记表读不到，{what}: {str(error)[:120]}"]
        if not read:
            return [], unread, []
    away = [path for path in named if path not in read and not (Path(path) / "config.yaml").exists()]
    away = [named.pop(path) for path in away]
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda path: work("--store", path, "ls", "--where", "blocked_on!="), named))
    found, seen = [], {}
    for (path, name), (answer, error) in zip(named.items(), answers):
        listed = [item for item in answer["items"] if waits(item)] if answer else []
        if answer:
            read[path] = name
        seen[path] = [[item["id"], item.get("deadline")] for item in listed]
        for item in listed:
            links = [link for link in item.get("links") or [] if link.startswith(("http://", "https://"))]
            found.append({"id": f"{name}:{item['id']}".lstrip(":"), "work": {"id": item["id"], "store": path},
                          "todo": item.get("ask") or item["title"], "title": item["title"], "why": "",
                          "deadline": item.get("deadline"), "url": links[0] if links else "",
                          "where": "", "session": None, "window": None})
        if error:  # name what is missing, and keep counting it
            broken = re.findall(r"(W-\d+)\.yaml", error)
            lost = [old for old in before["stores"].get(path, []) if answer is None or old[0] in broken]
            seen[path] += lost
            numbers = "、".join(broken or [old[0] for old in lost])
            what = f"读不到 {numbers}" if path in read else "读不到，也从没读到过，不知道有几条"
            unread.append(f"{name or path} {what}: {error[:120]}")
    write("tally", {"at": time.time(), "stores": seen, "read": read})
    return found, unread, away


def answer(card, note, actor=""):
    """The owner's step is over: unblock the work item. Fine if it already was. Raises if unknown."""
    store, identifier = key(card)
    if waits(find(identifier, store)[0]):
        error = work("--store", store, "answer", identifier, note, actor=actor)[1]
        if error:
            raise RuntimeError(f"{identifier}: {error[:200]}")


def strike(card, note, actor="", outcome="marked done"):
    """Take one step off the list; true if its work item still waits for another card's step."""
    cards = items()
    own = [c for c in cards if c["id"] == card["id"]]
    same = [c for c in cards if key(c) and key(c) == key(card)]
    more = bool(own) and len(same) > 1
    if key(card) and not more:
        answer(card, note, actor)
    for c in own or same:
        remove(root() / f"{c['id']}.json", c, outcome)
    return more


def check():
    cards = items()  # before the stores, so an item filed meanwhile is not taken for one that stopped waiting
    found, unread, _ = waiting()
    open_keys = {key(item) for item in found}
    failed = len(unread)
    for card in cards:
        before, outcome = card.pop("check_error", None), None
        try:
            if card.get("gmail"):
                outcome = gmail_outcome(card)
            elif card.get("reply"):
                outcome = "replied" if replies(card["reply"], card["created"]) else None
            if outcome:
                strike(card, f"自动检查: {outcome}", outcome=outcome)
            elif key(card) and key(card) not in open_keys:
                item = find(card["work"]["id"], card["work"]["store"])[0]
                if not waits(item):
                    outcome = "work " + (item["status"] if item["status"] in FINISHED else "answered")
                    remove(root() / f"{card['id']}.json", card, outcome)
        except RuntimeError as error:
            failed += 1
            outcome, card["check_error"] = None, str(error)[:120]
        # do not resurrect a card marked done during the call
        if not outcome and card.get("check_error") != before and (root() / f"{card['id']}.json").exists():
            save(card)
    return failed


def write(name, data):
    fd, temporary = tempfile.mkstemp(dir=root(), suffix=".tmp")
    with os.fdopen(fd, "w") as handle:
        json.dump(data, handle, ensure_ascii=False)
    os.replace(temporary, root() / name)


def save(item):
    write(f"{item['id']}.json", item)


def add(todo, why="", url="", where="", block="", done_file="", ttl_hours=DEFAULT_TTL_HOURS, gmail=None, reply=None, work=None):
    now = time.time()
    place = locate(block) if block else {}
    item = {"id": uuid.uuid4().hex[:8], "todo": todo, "why": why, "url": url,
            "where": where or place.get("where", ""), "session": place.get("session"),
            "window": place.get("window"), "block": block, "done_file": done_file,
            "created": now, "expires": now + ttl_hours * 3600}
    if gmail:
        item["gmail"] = gmail
    if reply:
        item["reply"] = reply
    replaced = []
    if work:  # its earlier question was just overwritten, so the cards that asked it are over
        item["work"] = work
        replaced = [card for card in items() if key(card) == key(item)]
        for card in replaced:
            item.update({field: card[field] for field in ("raised_by", "float") if card.get(field)})
    save(item)
    for card in replaced:
        remove(root() / f"{card['id']}.json", card, "asked again")
    return item["id"]


def gmail_draft(config, draft):
    """What `check` needs later; refuse to list a draft that cannot be watched."""
    config = str(Path(config).expanduser())
    found, error = gws(config, "drafts", {"id": draft, "format": "minimal"})
    if error:
        raise SystemExit(f"cannot read draft {draft}: {error.get('code')} {error.get('message')}")
    thread = found["message"]["threadId"]
    return {"config": config, "draft": draft, "thread": thread, "alone": thread == found["message"]["id"]}


def reply_wait(inbox, sender, subject):
    """Refuse to list a reply that cannot be watched."""
    if not (inbox and sender):
        raise SystemExit("--reply-from and --reply-inbox go together")
    wait = {"inbox": inbox, "from": sender, "subject": subject}
    try:
        replies(wait, time.time())
    except RuntimeError as error:
        raise SystemExit(f"cannot watch {inbox}: {error}")
    return wait


def file_in_work(todo, why, url, deadline, ref, store):
    """Make a work item wait for the owner, a new one without `ref`: (its name for `done`, card field)."""
    ask = clean(todo) + (f"（{clean(why)}）" if why else "")
    fields = ([f"deadline={deadline}"] if deadline else []) + ([f"links+={url}"] if url else [])

    def write_item(*args):
        written, error = work("--store", path, *args)
        if error or not written:
            raise RuntimeError(error or "work failed")
        return written["item"]

    try:
        named = stores() if hub() else {}
        store = next((path for path, name in named.items() if name and name == store), os.path.expanduser(store))
        if ref:
            item, path = find(ref, store)
            if item["status"] in FINISHED:
                raise RuntimeError(f"{ref} is already {item['status']}")
            if item.get("ask") and item["ask"] != ask:
                print(f"{ref} 原来等的是下面这句，现在换掉了；它写得更细就用 work ask 写回去: {clean(item['ask'])}",
                      file=sys.stderr)
            item = write_item("ask", item["id"], ask, "--to", OWNER)
            if fields:
                item = write_item("set", item["id"], *fields)
        else:
            path = str(Path(store).resolve()) if store else ""
            if not path:  # the store of the repo this runs in, if it is one the list reads
                here = work("ls", "--limit", "1")[0]
                path = str(Path(here["store"]).resolve()) if here else ""
                path = path if path in named else str(Path(hub()).resolve())
            title = clean(todo)
            item = write_item("new", title if len(title) <= 80 else title[:79] + "…", f"blocked_on={OWNER}",
                              "status=blocked", "ask=" + ask, *fields)
    except RuntimeError as error:
        raise SystemExit(f"cannot file it in work: {error}")
    if not deadline:
        kept = f"沿用单上的 {item['deadline']}" if item.get("deadline") else "没写，只算进「另有」那一行"
        print(f"期限{kept}。期限写他最晚哪天动手: --deadline YYYY-MM-DD", file=sys.stderr)
    name = named.get(path)
    return f"{name}:{item['id']}" if name else "", {"id": item["id"], "store": path}


def done(identifier, note):
    if re.fullmatch(r"([\w.-]+:)?W-\d+", identifier):
        item, store = find(identifier)
        card = {"id": identifier, "work": {"id": item["id"], "store": store}}
        if not waits(item) and key(card) not in map(key, items()):
            raise RuntimeError(f"{identifier} does not wait for {OWNER}")
    else:
        card = next((card for card in items() if card["id"] == identifier), None)
        if not card:
            raise RuntimeError("no open item " + identifier)
    item = find(card["work"]["id"], card["work"]["store"])[0] if key(card) else None
    closing = item.get("ask") if item and waits(item) else ""
    if strike(card, note):
        print(f"{card['work']['id']} 还有另一步在等 {OWNER}，单没解开", file=sys.stderr)
    elif closing:
        print(f"{card['work']['id']} 整条问题标成已回答了；里面还有没做完的，用 work ask 写回去: {clean(closing)}", file=sys.stderr)


def days_left(deadline):
    try:
        return (date.fromisoformat(str(deadline)[:10]) - date.today()).days
    except ValueError:
        return None


def soon(deadline):
    left = days_left(deadline)
    return left is not None and left <= SOON_DAYS


def board(cards, found, everything=False, raised_by=""):
    """(what to list, the work items left out). A card gives way only to its own work item in `found`."""
    by_key = {key(item): dict(item) for item in found}
    alone, asked = [], set()
    for card in cards:
        if raised_by and card.get("raised_by") != raised_by:
            continue
        item = by_key.get(key(card))
        if not item:
            alone.append(card)
            continue
        asked.add(key(card))
        item.update({field: card[field] for field in ("where", "session", "window", "check_error") if card.get(field)})
        item["url"] = item["url"] or card["url"]
    if raised_by:
        return alone + [by_key[k] for k in by_key if k in asked], []
    listed = [item for item in by_key.values() if everything or soon(item["deadline"])]
    listed.sort(key=lambda item: str(item["deadline"] or "9"))
    return alone + listed, [] if everything else [i for i in by_key.values() if not soon(i["deadline"])]


def count():
    """How many the layer would list, by the last full read; cards are read now."""
    last = tally()
    known = {(path, identifier): deadline for path, listed in last["stores"].items() for identifier, deadline in listed}
    total = sum(map(soon, known.values())) + sum(key(card) not in known for card in items())
    return f"{total} ({clock(last['at'])})" if last["at"] else str(total)


def clean(text):
    """Item text comes from agents and, later, from mail subjects: never let it drive the terminal."""
    return "".join(c if c.isprintable() else " " for c in str(text))


def due(deadline):
    left = days_left(deadline)
    if left is None:
        return "没写期限"
    return f"期限: {deadline} " + (f"过期 {-left} 天" if left < 0 else f"还有 {left} 天" if left else "今天")


def render(listed, rest=(), unread=(), away=()):
    note = [f"这台没有 {clean('、'.join(away))}，它们的单要到有的那台看"] if away else []
    if not (listed or rest or unread):
        return "\n".join(["没有等你处理的事。", *note])
    lines = [f"等你处理 {len(listed)} 项"]
    if rest:
        lines.append(f"另有 {len(rest)} 条，其中 {sum(days_left(i['deadline']) is None for i in rest)} 条没写期限")
    lines += [*(clean(line) for line in unread), *note, ""]
    for number, item in enumerate(listed, 1):
        lines.append(f"[{number}] {clean(item['todo'])}")
        if item["where"]:
            lines.append(f"    卡在: {clean(item['where'])}")
        if item["why"]:
            lines.append(f"    原因: {clean(item['why'])}")
        if item["url"]:
            lines.append(f"    链接: {clean(item['url'])}")
        if item.get("check_error"):
            lines.append(f"    自动检查失败: {clean(item['check_error'])}")
        if "title" in item:
            lines.append(f"    {due(item['deadline'])}  {item['id']} {clean(item['title'])}")
        else:
            kept = item.get("url") or item.get("work")
            left = "不过期" if kept else f"剩余: {max(0, item['expires'] - time.time()) / 3600:.0f} 小时"
            lines.append(f"    {left}  id={item['id']}" + (f"  {item['work']['id']}" if item.get("work") else ""))
        lines.append("")
    return "\n".join(lines)


def fold(text, columns):
    """The rows a terminal of this width shows."""
    rows = []
    for line in text.split("\n"):
        row, width = "", 0
        for c in line:
            wide = 2 if unicodedata.east_asian_width(c) in "WF" else 1
            if width + wide > columns:
                rows.append(row)
                row, width = "", 0
            row, width = row + c, width + wide
        rows.append(row)
    return rows


def paged(body, foot, page, size):
    """(one screenful that keeps `foot` in sight, the page shown): a long list opens at its top."""
    columns, height = size
    rows, below = fold(body, columns), fold(foot, columns)
    if len(rows) + len(below) < height:
        return "\n".join(rows + below), 0
    turn = "空格=下一页  b=上一页  第 {}/{} 页"
    room = max(1, height - 1 - len(below) - len(fold(turn, columns)))
    pages = -(-len(rows) // room)
    page = max(0, min(page, pages - 1))
    shown = rows[page * room:(page + 1) * room]
    return "\n".join(shown + fold(turn.format(page + 1, pages), columns) + below), page


def read_key(timeout):
    if select.select([sys.stdin], [], [], timeout)[0]:
        return os.read(sys.stdin.fileno(), 1).decode(errors="ignore")
    return ""


VERBS = {"": "跳过去", "o": "打开链接", "d": "划掉"}
IDLE = {"verb": "", "digits": "", "picked": ""}


def press(state, key, listed):
    """One key: (next state, chosen item id or None).

    A digit acts at once only while every number is one digit and nothing gets removed; otherwise
    the whole number is read, its item is shown, and Enter confirms. The choice is kept by id so a
    list that changes meanwhile cannot move it onto another item.
    """
    if key in ("d", "o"):
        return {**IDLE, "verb": key}, None
    if key in ("\r", "\n"):
        return (IDLE, state["picked"]) if state["picked"] else (state, None)
    if key in ("\x7f", "\b"):
        digits = state["digits"][:-1]
    elif key in "0123456789" and key:
        digits = (state["digits"] + key).lstrip("0")
    else:
        return IDLE, None
    number = int(digits or 0)
    picked = listed[number - 1]["id"] if 0 < number <= len(listed) else ""
    if picked and len(listed) < 10 and state["verb"] != "d":
        return IDLE, picked
    return {**state, "digits": digits, "picked": picked}, None


def steps(text):
    """How many numbered steps a text spells out: ①② or 1) 2)."""
    return max(len(set(re.findall("[①-⑳]", text))), len(set(re.findall(r"(?<!\d)[1-9](?=[)）])", text))))


def prompt(state, listed):
    verb = VERBS[state["verb"]]
    for number, item in enumerate(listed, 1):
        if item["id"] == state["picked"]:
            several = steps(item["todo"]) if state["verb"] == "d" else 0
            warning = f"\n这条写着 {several} 步，回车算全做完了；还差一步就按 Esc，告诉提它的窗口" if several > 1 else ""
            return f"{verb} [{number}] {clean(item['todo'])}{warning}\n回车确认  退格改数字  Esc 取消"
    if state["digits"]:
        return f"{verb}: 没有第 {state['digits']} 项  退格改数字  Esc 取消"
    return f"{verb} → 哪一项?" if state["verb"] else ""


def ui(client, raised_by=""):
    saved = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin)
    shown, state, had_items, everything, note, page = None, IDLE, False, False, "", 0
    found, unread, away, read_at, read_for = [], [], [], 0, None
    try:
        while True:
            cards = items()
            if time.time() - read_at > REREAD_SECONDS or read_for != [card["id"] for card in cards]:
                (found, unread, away), read_at, read_for = waiting(), time.time(), [card["id"] for card in cards]
            listed, rest = board(cards, found, everything, raised_by)
            problems = [] if raised_by else unread
            if had_items and not (listed or rest or problems):
                return  # everything got done: the layer closes with this program
            had_items = bool(listed or rest)
            hint = "数字=跳过去  o 数字=打开链接  d 数字=划掉(回车确认)  q=关闭"
            if len(listed) >= 10:
                hint = "数字+回车=跳过去  o 数字+回车=打开链接  d 数字+回车=划掉  q=关闭"
            if rest or everything:
                hint += "  a=" + ("只看快到期的" if everything else "全部列出")
            foot = hint if had_items else "按任意键关闭"
            asked = prompt(state, listed) or note
            if asked:
                foot += "\n" + asked
            screen, page = paged(render(listed, rest, problems, [] if raised_by else away), foot, page, shutil.get_terminal_size())
            if screen != shown:
                print("\033[H\033[2J" + screen, flush=True)
                shown = screen
            key_pressed = read_key(2)
            if not key_pressed:
                continue
            note = ""
            if not had_items or key_pressed == "q" or (key_pressed == "\033" and state == IDLE):
                return
            if key_pressed in (" ", "b"):
                page += 1 if key_pressed == " " else -1
                continue
            if key_pressed == "a" and state == IDLE:
                everything, page = not everything, 0
                continue
            verb = state["verb"]
            state, chosen = press(state, key_pressed, listed)
            item = next((x for x in listed if x["id"] == chosen), None)
            if not item:
                continue
            if verb == "d":
                try:
                    strike(item, f"{OWNER} 在待办浮窗划掉: 做完了", OWNER)
                except RuntimeError as error:
                    note = f"没划掉: {clean(error)}"
                read_at = 0
            elif verb == "o":
                if item["url"].startswith(("http://", "https://")):
                    rex("open", item["url"])
                else:
                    note = "这条没有链接"
            elif item["session"] and item["window"]:
                target = ["-C", client] if client else []
                moved = rex(*target, "do", "session.select", "session_id=" + item["session"],
                            "window_id=" + item["window"])
                if moved.returncode == 0:
                    return
                note = "那个窗口已经不在了"
            else:
                note = "这条没有记下窗口"
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, saved)


def open_float(anchor, client, extra=(), bounds=(0.12, 0.12, 0.76, 0.76), focus=True):
    """The block ID of a new floating layer over anchor's window that runs `ui`."""
    place = locate(anchor)
    if not place:
        raise SystemExit("cannot find the block to float over: " + anchor)
    command = [sys.executable, str(Path(__file__).resolve()), "ui", "--client", client, *extra]
    request = {"session_id": place["session"], "window_id": place["window"], "focus": focus,
               "bounds": list(bounds),
               "layout": {"block": {"flavor": "com.superlogical.terminal.shell", "label": "待办",
                                    "options": {"shell": "none", "command": command}}}}
    made = rex("api", "call", "-s", place["session"], "session.new_layer", json.dumps(request))
    if made.returncode:
        raise SystemExit("rex refused the floating layer: " + made.stderr.strip())
    return json.loads(made.stdout)["block_ids"][0]


def pop(identifier, anchor):
    """Show the new item where its agent is, without taking the keyboard. One layer per pane: it re-reads."""
    live = items()
    item = next((x for x in live if x["id"] == identifier), None)
    if not item:
        return
    item["raised_by"] = anchor
    layer = next((x["float"] for x in live if x.get("raised_by") == anchor and x.get("float")
                  and not block_gone(x["float"])), None)
    save(item)  # before the layer starts, so its first read finds the item
    item["float"] = layer or open_float(anchor, "", ("--raised-by", anchor), (0.5, 0.52, 0.48, 0.44), False)
    save(item)


def main():
    p = argparse.ArgumentParser(prog="agent-pending", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="verb", required=True)
    a = sub.add_parser("add", help="list something that waits for a human")
    a.add_argument("todo", help="what the human has to do (one line)")
    a.add_argument("--why", default="", help="what is stuck until then")
    a.add_argument("--url", default="", help="where to do it")
    a.add_argument("--where", default="", help="position text; default: where --block is")
    a.add_argument("--block", default=os.getenv("REX_BLOCK", ""), help="pane to jump to (default: this one)")
    a.add_argument("--id", "--work", dest="ref", default="", metavar="STORE:W-0001",
                   help="work item that waits for this; without it a new one is filed in this repo's store")
    a.add_argument("--deadline", default="", metavar="YYYY-MM-DD", help="the last day the human can still do it")
    a.add_argument("--store", default="", help="store name or path for a bare --id or a new item")
    a.add_argument("--done-file", default="", help="a pane waits: listed here only, until this file exists")
    a.add_argument("--ttl-hours", type=float,
                   help="a reminder: listed here only, dropped after this many hours unless it has a --url")
    a.add_argument("--gmail-draft", default="", help="draft id; the item is done once it is sent or deleted")
    a.add_argument("--gws-config", default="~/.config/gws", help="gws config dir of the draft's account")
    a.add_argument("--reply-from", default="", help="sender; the item is done once their mail arrives")
    a.add_argument("--reply-inbox", default="", help="AgentMail inbox the reply lands in")
    a.add_argument("--reply-subject", default="", help="only a mail whose subject contains this")
    a.add_argument("--no-float", action="store_true", help="list it without popping a layer")
    sub.add_parser("check", help="settle what resolved on its own and refresh the tally")
    d = sub.add_parser("done", help="the human did it: answer the work item (never closes it), drop its card")
    d.add_argument("id", help="what `add` printed: STORE:W-0001 or a card id")
    d.add_argument("note", nargs="*", help="what was done, stored as the answer")
    sub.add_parser("list", help="print the list").add_argument("--all", action="store_true",
                                                               help="also what is not due within a week")
    sub.add_parser("count", help="how many are listed, by the last check")
    f = sub.add_parser("float", help="open the list in a floating layer")
    f.add_argument("--block", default=os.getenv("REX_BLOCK", ""))
    f.add_argument("--client", default="")
    u = sub.add_parser("ui")
    u.add_argument("--client", default="")
    u.add_argument("--raised-by", default="")
    args = p.parse_args()
    if args.verb == "add":
        mail = gmail_draft(args.gws_config, args.gmail_draft) if args.gmail_draft else None
        wait = None
        if args.reply_from or args.reply_inbox or args.reply_subject:
            wait = reply_wait(args.reply_inbox, args.reply_from, args.reply_subject)
        name, filed = "", None
        if args.ref or (hub() and not args.done_file and args.ttl_hours is None):
            name, filed = file_in_work(args.todo, args.why, args.url, args.deadline, args.ref, args.store)
        identifier = add(args.todo, args.why, args.url, args.where, args.block, args.done_file,
                         DEFAULT_TTL_HOURS if args.ttl_hours is None else args.ttl_hours, mail, wait, filed)
        print(name or identifier, flush=True)
        anchor = os.getenv("REX_BLOCK", "")
        if anchor and not args.no_float:
            try:
                pop(identifier, anchor)
            except (SystemExit, OSError, ValueError, KeyError, IndexError) as error:
                print(f"listed, but no layer: {error}", file=sys.stderr)  # the item is what matters
    elif args.verb == "check":
        failed = check()
        if failed:
            raise SystemExit(f"{failed} item(s) or store(s) could not be read")
    elif args.verb == "done":
        try:
            done(args.id, " ".join(args.note) or "这一步做完了")
        except RuntimeError as error:
            raise SystemExit(str(error))
        waiting()  # so `count` does not lag until the next check
    elif args.verb == "list":
        cards = items()  # before the stores, as in check
        found, unread, away = waiting()
        print(render(*board(cards, found, args.all), unread, away))
    elif args.verb == "count":
        print(count())
    elif args.verb == "float":
        open_float(args.block, args.client)
    else:
        ui(args.client, args.raised_by)


if __name__ == "__main__":
    main()
