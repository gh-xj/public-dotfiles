#!/usr/bin/env python3
"""Things waiting for a human, listed in one floating Rex layer.

Items are small JSON files; adding one is silent. An item leaves the list when it is marked done,
when its done file appears or its Rex block is gone, or when it expires. Every removal is appended
to history.jsonl, so an expired item can still be found.
"""
import argparse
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
import uuid

DEFAULT_TTL_HOURS = 72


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


def locate(block):
    """session, window and a readable position for a block; empty when Rex cannot say."""
    info = rex_json("block", "inspect", block, "--json")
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
    done = rex("block", "inspect", block, "--json")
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
        elif time.time() >= item["expires"]:
            remove(path, item, "expired")
        elif item.get("block") and block_gone(item["block"]):
            remove(path, item, "block closed")
        else:
            live.append(item)
    return sorted(live, key=lambda item: item["created"])


def add(todo, why="", url="", where="", block="", done_file="", ttl_hours=DEFAULT_TTL_HOURS):
    now = time.time()
    place = locate(block) if block else {}
    item = {"id": uuid.uuid4().hex[:8], "todo": todo, "why": why, "url": url,
            "where": where or place.get("where", ""), "session": place.get("session"),
            "window": place.get("window"), "block": block, "done_file": done_file,
            "created": now, "expires": now + ttl_hours * 3600}
    fd, name = tempfile.mkstemp(dir=root(), suffix=".tmp")
    with os.fdopen(fd, "w") as handle:
        json.dump(item, handle, ensure_ascii=False)
    os.replace(name, root() / f"{item['id']}.json")
    return item["id"]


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
        hours = max(0, item["expires"] - time.time()) / 3600
        lines.append(f"[{number}] {clean(item['todo'])}")
        if item["where"]:
            lines.append(f"    卡在: {clean(item['where'])}")
        if item["why"]:
            lines.append(f"    原因: {clean(item['why'])}")
        if item["url"]:
            lines.append(f"    链接: {clean(item['url'])}")
        lines.append(f"    剩余: {hours:.0f} 小时  id={item['id']}")
        lines.append("")
    return "\n".join(lines)


def read_key(timeout):
    if select.select([sys.stdin], [], [], timeout)[0]:
        return os.read(sys.stdin.fileno(), 1).decode(errors="ignore")
    return ""


def ui(client):
    saved = termios.tcgetattr(sys.stdin)
    tty.setcbreak(sys.stdin)
    shown, verb, had_items = None, "", False
    try:
        while True:
            listed = items()
            if had_items and not listed:
                return  # everything got done: the layer closes with this program
            had_items = bool(listed)
            screen = render(listed) + ("\n数字=跳过去  o 数字=打开链接  d 数字=划掉  q=关闭" if listed else "\n按任意键关闭")
            if verb:
                screen += f"\n{verb} → 哪一项?"
            if screen != shown:
                print("\033[H\033[2J" + screen, flush=True)
                shown = screen
            key = read_key(2)
            if not key:
                continue
            if not listed or key in ("q", "\033"):
                return
            if key in ("d", "o"):
                verb = key
                continue
            if key.isdigit() and 0 < int(key) <= len(listed):
                item = listed[int(key) - 1]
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
            verb = ""
    finally:
        termios.tcsetattr(sys.stdin, termios.TCSADRAIN, saved)


def open_float(anchor, client):
    place = locate(anchor)
    if not place:
        raise SystemExit("cannot find the block to float over: " + anchor)
    command = [sys.executable, str(Path(__file__).resolve()), "ui", "--client", client]
    request = {"session_id": place["session"], "window_id": place["window"], "focus": True,
               "bounds": [0.12, 0.12, 0.76, 0.76],
               "layout": {"block": {"flavor": "com.superlogical.terminal.shell", "label": "待办",
                                    "options": {"shell": "none", "command": command}}}}
    made = rex("api", "call", "-s", place["session"], "session.new_layer", json.dumps(request))
    if made.returncode:
        raise SystemExit("rex refused the floating layer: " + made.stderr.strip())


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
    a.add_argument("--ttl-hours", type=float, default=DEFAULT_TTL_HOURS)
    sub.add_parser("done", help="remove an item").add_argument("id")
    sub.add_parser("list", help="print the open items")
    sub.add_parser("count", help="number of open items")
    f = sub.add_parser("float", help="open the list in a floating layer")
    f.add_argument("--block", default=os.getenv("REX_BLOCK", ""))
    f.add_argument("--client", default="")
    sub.add_parser("ui").add_argument("--client", default="")
    args = p.parse_args()
    if args.verb == "add":
        print(add(args.todo, args.why, args.url, args.where, args.block, args.done_file, args.ttl_hours))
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
        ui(args.client)


if __name__ == "__main__":
    main()
