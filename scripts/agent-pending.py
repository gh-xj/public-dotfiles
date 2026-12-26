#!/usr/bin/env python3
"""Things waiting for a human, listed in one floating Rex layer.

Items are small JSON files. Adding one from a Rex pane also pops an unfocused layer over that window with
what the pane listed (--no-float to skip). An item leaves the list when it is marked done,
when its done file appears (or the pane that would write it is gone), or when it expires (an item with a url never expires). Every removal is appended
to history.jsonl, so an expired item can still be found. `check`, run by a launchd job, also drops a
Gmail draft item once the draft has been sent or deleted (read through gws), and an item waiting for a
reply once that mail reaches an AgentMail inbox, and an item tied to a work item once that is done or
cancelled. These checks only read.

The AgentMail key comes from AGENTMAIL_API_KEY or the login Keychain service
`agent-pending-agentmail`; scope it to that one inbox with only message_read.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import termios
import time
import tty
import urllib.error
import urllib.parse
import urllib.request
import uuid

DEFAULT_TTL_HOURS = 14 * 24
FINISHED = ("done", "cancelled")


def root():
    path = Path(os.getenv("AGENT_PENDING_DIR") or Path.home() / ".local/state/public-dotfiles/pending")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def rex(*args):
    # A GUI-launched Rex server has a narrow PATH that may not include the CLI.
    fallbacks = (str(Path.home() / ".local/bin/rex"), "/opt/homebrew/bin/rex", "/usr/local/bin/rex")
    binary = (os.getenv("REX_CLI") or shutil.which("rex")
              or next((path for path in fallbacks if os.access(path, os.X_OK)), "rex"))
    try:
        return subprocess.run([binary, *args], capture_output=True, text=True, timeout=10)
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
    live = []
    for path in root().glob("*.json"):
        try:
            item = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if item.get("done_file") and Path(item["done_file"]).exists():
            remove(path, item, "done")
        elif not item.get("url") and time.time() >= item["expires"]:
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


def work_item(identifier, store):
    """(status, store path) of a `work` item. Raises if unknown."""
    command = ["work", "show", identifier, "--json", *(["--store", store] if store else [])]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=30)
        if done.returncode:
            raise RuntimeError(f"work show {identifier}: {' '.join(done.stderr.split())[:100]}")
        answer = json.loads(done.stdout)
        return answer["item"]["status"], answer["store"]
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as error:
        raise RuntimeError(f"work {type(error).__name__}") from None


def check():
    failed = 0
    for item in items():
        if not (item.get("gmail") or item.get("reply") or item.get("work")):
            continue
        path = root() / f"{item['id']}.json"
        try:
            if item.get("gmail"):
                outcome = gmail_outcome(item)
            elif item.get("work"):
                status = work_item(item["work"]["id"], item["work"]["store"])[0]
                outcome = f"work {status}" if status in FINISHED else None
            else:
                outcome = "replied" if replies(item["reply"], item["created"]) else None
        except RuntimeError as error:
            failed += 1
            outcome, item["check_error"] = None, str(error)[:120]
        else:
            item.pop("check_error", None)
        if outcome:
            remove(path, item, outcome)
        elif path.exists():  # do not resurrect an item marked done during the call
            save(item)
    return failed


def save(item):
    fd, name = tempfile.mkstemp(dir=root(), suffix=".tmp")
    with os.fdopen(fd, "w") as handle:
        json.dump(item, handle, ensure_ascii=False)
    os.replace(name, root() / f"{item['id']}.json")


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
    if work:
        item["work"] = work
    save(item)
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


def work_wait(identifier, store):
    """Refuse to list a work item that cannot be watched or is already over."""
    try:
        status, resolved = work_item(identifier, str(Path(store).expanduser()) if store else "")
    except RuntimeError as error:
        raise SystemExit(f"cannot watch {identifier}: {error}")
    if status in FINISHED:
        raise SystemExit(f"{identifier} is already {status}")
    return {"id": identifier, "store": str(Path(resolved).resolve())}


def done(identifier):
    path = root() / f"{identifier}.json"
    if path.parent != root() or not path.exists():
        return False
    remove(path, json.loads(path.read_text()), "marked done")
    return True


def clean(text):
    """Item text comes from agents and, later, from mail subjects: never let it drive the terminal."""
    return "".join(c if c.isprintable() else " " for c in str(text))


def render(listed):
    if not listed:
        return "没有等你处理的事。"
    lines = [f"等你处理 {len(listed)} 项", ""]
    for number, item in enumerate(listed, 1):
        left = "不过期" if item.get("url") else f"剩余: {max(0, item['expires'] - time.time()) / 3600:.0f} 小时"
        lines.append(f"[{number}] {clean(item['todo'])}")
        if item["where"]:
            lines.append(f"    卡在: {clean(item['where'])}")
        if item["why"]:
            lines.append(f"    原因: {clean(item['why'])}")
        if item["url"]:
            lines.append(f"    链接: {clean(item['url'])}")
        if item.get("check_error"):
            lines.append(f"    自动检查失败: {clean(item['check_error'])}")
        lines.append(f"    {left}  id={item['id']}")
        lines.append("")
    return "\n".join(lines)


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


def prompt(state, listed):
    verb = VERBS[state["verb"]]
    for number, item in enumerate(listed, 1):
        if item["id"] == state["picked"]:
            return f"{verb} [{number}] {clean(item['todo'])}\n回车确认  退格改数字  Esc 取消"
    if state["digits"]:
        return f"{verb}: 没有第 {state['digits']} 项  退格改数字  Esc 取消"
    return f"{verb} → 哪一项?" if state["verb"] else ""


def ui(client, raised_by=""):
    saved = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin)
    shown, state, had_items = None, IDLE, False
    try:
        while True:
            listed = [item for item in items() if not raised_by or item.get("raised_by") == raised_by]
            if had_items and not listed:
                return  # everything got done: the layer closes with this program
            had_items = bool(listed)
            hint = "数字=跳过去  o 数字=打开链接  d 数字=划掉(回车确认)  q=关闭"
            if len(listed) >= 10:
                hint = "数字+回车=跳过去  o 数字+回车=打开链接  d 数字+回车=划掉  q=关闭"
            screen = render(listed) + ("\n" + hint if listed else "\n按任意键关闭")
            asked = prompt(state, listed)
            if asked:
                screen += "\n" + asked
            if screen != shown:
                print("\033[H\033[2J" + screen, flush=True)
                shown = screen
            key = read_key(2)
            if not key:
                continue
            if not listed or key == "q" or (key == "\033" and state == IDLE):
                return
            verb = state["verb"]
            state, chosen = press(state, key, listed)
            item = next((x for x in listed if x["id"] == chosen), None)
            if not item:
                continue
            if verb == "d":
                done(item["id"])
            elif verb == "o":
                if item["url"].startswith(("http://", "https://")):
                    rex("open", item["url"])
            elif item["session"] and item["window"]:
                target = ["-C", client] if client else []
                rex(*target, "do", "session.select", "session_id=" + item["session"],
                    "window_id=" + item["window"])
                return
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
    a.add_argument("--done-file", default="", help="the item is done once this file exists")
    a.add_argument("--ttl-hours", type=float, default=DEFAULT_TTL_HOURS,
                   help="hours until the item is dropped (default 2 weeks; ignored with --url)")
    a.add_argument("--gmail-draft", default="", help="draft id; the item is done once it is sent or deleted")
    a.add_argument("--gws-config", default="~/.config/gws", help="gws config dir of the draft's account")
    a.add_argument("--reply-from", default="", help="sender; the item is done once their mail arrives")
    a.add_argument("--reply-inbox", default="", help="AgentMail inbox the reply lands in")
    a.add_argument("--reply-subject", default="", help="only a mail whose subject contains this")
    a.add_argument("--work", default="", help="work item id; the item is done once that is done or cancelled")
    a.add_argument("--store", default="", help="work store of --work; default: the one `work` finds from here")
    a.add_argument("--no-float", action="store_true", help="list it without popping a layer")
    sub.add_parser("check", help="drop items whose check says they are done")
    sub.add_parser("done", help="remove an item").add_argument("id")
    sub.add_parser("list", help="print the open items")
    sub.add_parser("count", help="number of open items")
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
        work = work_wait(args.work, args.store) if args.work else None
        identifier = add(args.todo, args.why, args.url, args.where, args.block, args.done_file, args.ttl_hours,
                         mail, wait, work)
        print(identifier, flush=True)
        anchor = os.getenv("REX_BLOCK", "")
        if anchor and not args.no_float:
            try:
                pop(identifier, anchor)
            except (SystemExit, OSError, ValueError, KeyError, IndexError) as error:
                print(f"listed, but no layer: {error}", file=sys.stderr)  # the item is what matters
    elif args.verb == "check":
        failed = check()
        if failed:
            raise SystemExit(f"{failed} item(s) could not be checked")
    elif args.verb == "done":
        if not done(args.id):
            raise SystemExit("no open item " + args.id)
    elif args.verb == "list":
        print(render(items()))
    elif args.verb == "count":
        print(len(items()))
    elif args.verb == "float":
        open_float(args.block, args.client)
    else:
        ui(args.client, args.raised_by)


if __name__ == "__main__":
    main()
