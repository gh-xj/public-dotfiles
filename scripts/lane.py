#!/usr/bin/env python3
"""Hub/lane helper for tmux + Claude Code. State lives in tmux pane options only.

Claude Code's session records (sessions/*.json) and transcripts (projects/*/<id>.jsonl)
are internals, read in this one place; anything missing or half-written is "unknown".
"""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import time

CONFIG = Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
MODES = ["plan", "default", "acceptEdits", "auto", "bypassPermissions"]  # least to most permissive
SHELLS = {"zsh", "bash", "fish", "sh", "dash"}
F = "#{pane_id}\t#{window_id}\t#{window_name}\t#{pane_current_command}\t#{session_id}"


def die(msg):
    sys.exit("lane: " + msg)


def tmux(*args, check=True):
    r = subprocess.run(["tmux", *args], capture_output=True, text=True)
    if check and r.returncode:
        die("tmux %s failed: %s" % (args[0], r.stderr.strip()))
    return r.stdout.rstrip("\n")


def panes(*select):
    rows = (line.split("\t") for line in tmux("list-panes", *select, "-F", F).splitlines())
    return [dict(zip(("pane", "win", "wname", "cmd", "sess"), r)) for r in rows]


def own_pane():
    pane = os.getenv("TMUX_PANE")
    if not pane or not os.getenv("TMUX"):
        die("run inside the hub's tmux pane")
    return pane


def own_session():
    return tmux("display", "-p", "-t", own_pane(), "#{session_id}")


def opt(pane, name):
    return tmux("show-options", "-pqv", "-t", pane, name, check=False)


# ---- Claude Code internals -------------------------------------------------

def records():
    out = []
    for f in (CONFIG / "sessions").glob("*.json"):
        try:
            r = json.loads(f.read_text())
            r = dict(r, pid=int(r["pid"]), sessionId=str(r["sessionId"]), tmux=str(r["tmux"]))
            os.kill(r["pid"], 0)
        except (OSError, ValueError, KeyError, TypeError):
            continue  # missing, half-written or dead: unknown
        out.append(r)
    return out


def record_for(pane):
    found = [r for r in records() if r["tmux"].endswith(pane)]
    return found[0] if len(found) == 1 else None


def idle_age(r):
    try:
        t = float(r["statusUpdatedAt"])
    except (KeyError, TypeError, ValueError):
        return None
    return time.time() - (t / 1000 if t > 1e11 else t)


def facts(path):
    """First cwd, last permission mode, last real model and last title of a transcript."""
    d = {}
    for line in Path(path).read_text(errors="replace").splitlines():
        try:
            o = json.loads(line)
        except ValueError:
            continue  # half-written tail
        if not isinstance(o, dict):
            continue
        if isinstance(o.get("cwd"), str):
            d.setdefault("cwd", o["cwd"])
        if o.get("permissionMode") in MODES:
            d["mode"] = o["permissionMode"]
        if o.get("customTitle"):
            d["title"] = o["customTitle"]
        m = o.get("message")
        if isinstance(m, dict) and m.get("role") == "assistant" and m.get("model") not in (None, "<synthetic>"):
            d["model"] = m["model"]
    return d


def transcript(sid):
    hits = list((CONFIG / "projects").glob("*/%s.jsonl" % sid))
    return facts(hits[0]) if hits else {}


def argv_model(pid):
    args = shlex.split(subprocess.run(["ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True).stdout)
    for i, a in enumerate(args):
        if a == "--model" and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--model="):
            return a[8:]


def hub_facts():
    r = record_for(own_pane())
    return transcript(r["sessionId"]) if r else {}


# ---- tmux helpers ------------------------------------------------------------

def resolve(who, allow_unknown=False):
    """Pane id for a %pane or lane name; always inside the hub's own tmux session."""
    sess = own_session()
    rows = panes("-s")
    if re.fullmatch(r"%\d+", who):
        row = next((p for p in rows if p["pane"] == who), None)
        if not row:
            die("%s is not in this tmux session" % who)
    else:
        names = {r["tmux"].rsplit(":", 1)[-1]: r for r in records() if r.get("name") == who}
        hit = [p for p in rows if p["pane"] in names]
        if len(hit) != 1:
            die("%d lanes named %r in this tmux session" % (len(hit), who))
        row = hit[0]
    assert row["sess"] == sess
    return row


def window_target(where):
    if re.fullmatch(r"%\d+", where):
        return resolve(where)["pane"]
    rows = {(p["win"], p["wname"]) for p in panes("-s")}
    hit = [w for w, n in rows if where in (n, w)]
    if len(hit) != 1:
        die("no unique window %r in this tmux session" % where)
    return hit[0]


def split_flag(target):
    """-h when the target window's outermost split is left/right, -v when stacked, -h for one pane."""
    layout = tmux("display", "-p", "-t", target, "#{window_layout}")  # ignores zoom
    try:
        t = json.loads(layout)["L"]["t"]
        return "-v" if t == "v" else "-h"
    except (ValueError, KeyError, TypeError):
        pass
    m = re.match(r"[0-9a-f]{4},\d+x\d+,\d+,\d+([{\[])?", layout)
    return "-v" if m and m.group(1) == "[" else "-h"


def pane_tail(pane, n=8):
    return "\n".join(tmux("capture-pane", "-p", "-t", pane, check=False).rstrip().splitlines()[-n:])


def has_draft(pane):
    lines = tmux("capture-pane", "-p", "-t", pane, check=False).splitlines()[-8:]
    return any(re.match(r"^\W*[>❯]\s+\S", l) for l in lines)


def place(args, name, cwd, argv, keep_in=None):
    """Start argv in a new window or a split; wait for its session record."""
    cmd = shlex.join(argv)
    old = {r["pid"] for r in records()}
    if args.new:
        pane = tmux("new-window", "-d", "-P", "-F", "#{pane_id}", "-n", name, "-c", cwd, cmd)
        where = "new window"
    else:
        target = window_target(args.in_)
        n = sum(1 for p in panes("-t", target) if record_for(p["pane"]))
        if n >= 4:
            print("lane: warning: that window already has %d agent panes" % n, file=sys.stderr)
        pane = tmux("split-window", "-d", "-P", "-F", "#{pane_id}", split_flag(target), "-t", target, "-c", cwd, cmd)
        where = "pane in window %s" % tmux("display", "-p", "-t", pane, "#{window_name}")
    wait_registered(pane, old)
    print("%s: started in %s (%s)" % (name, where, pane))


def wait_registered(pane, old):
    end = time.time() + float(os.getenv("LANE_TIMEOUT", "30"))
    while time.time() < end:
        if any(r["tmux"].endswith(pane) and r["pid"] not in old for r in records()):
            return
        time.sleep(0.2)
    die("session did not register within the timeout (untrusted folder prompt?). Last lines of %s:\n%s"
        % (pane, pane_tail(pane)))


def where_args(p):
    g = p.add_mutually_exclusive_group()
    g.add_argument("--in", dest="in_", metavar="WINDOW|%PANE")
    g.add_argument("--new", action="store_true")


# ---- verbs ---------------------------------------------------------------------

def spawn(a):
    if not (a.new or a.in_):
        die("spawn needs --in <window|%pane> or --new")
    if not Path(a.cwd).is_dir() or not Path(a.brief).is_file():
        die("cwd or brief does not exist")
    cmd = ["claude", "-n", a.name]
    if a.permission_mode:
        hub = hub_facts().get("mode")
        if hub not in MODES or a.permission_mode not in MODES:
            die("cannot verify the hub's permission mode; refusing --permission-mode")
        if MODES.index(a.permission_mode) > MODES.index(hub):
            die("%s is more permissive than the hub's %s" % (a.permission_mode, hub))
        cmd += ["--permission-mode", a.permission_mode]
    prompt = "Read the brief at %s and do the work it describes." % Path(a.brief).resolve()
    if os.getenv("CLAUDE_CODE_MESSAGING_SOCKET"):
        prompt += " Report to the hub through the messaging socket %s." % os.environ["CLAUDE_CODE_MESSAGING_SOCKET"]
    place(a, a.name, str(Path(a.cwd).resolve()), cmd + [prompt])


def lane_launch(a, rec, pane_row=None):
    t = transcript(rec["sessionId"])
    cmd = ["claude", "--resume", rec["sessionId"]]
    if t.get("mode"):
        cmd += ["--permission-mode", t["mode"]]  # the lane's own last mode, never the hub's
    model = argv_model(rec["pid"]) if rec["pid"] and pane_row else None
    model = model or t.get("model") or hub_facts().get("model")
    if pane_row and not model:
        die("no model known for this session (argv, transcript, hub): refusing")
    if model:
        cmd += ["--model", model]
    cwd = t.get("cwd")
    if not cwd or not Path(cwd).is_dir():
        print("lane: original cwd %r is missing; using %s" % (cwd, os.getcwd()), file=sys.stderr)
        cwd = os.getcwd()
    return cmd, cwd


def adopt(a):
    row = resolve(a.who)
    rec = record_for(row["pane"])
    if not rec or rec.get("status") != "idle":
        die("%s is not a known idle Claude session" % a.who)
    cmd, cwd = lane_launch(a, rec, row)
    old = {r["pid"] for r in records()}
    tmux("respawn-pane", "-k", "-t", row["pane"], "-c", cwd, shlex.join(cmd))
    wait_registered(row["pane"], old)
    print("%s: restarted in place (%s)" % (a.who, row["pane"]))


def resume(a):
    best = None
    for f in (CONFIG / "projects").glob("*/*.jsonl"):
        if '"customTitle"' in f.read_text(errors="replace") and facts(f).get("title") == a.name:
            if best is None or f.stat().st_mtime > best.stat().st_mtime:
                best = f
    if not best:
        die("no transcript titled %r" % a.name)
    sid = best.stem
    if any(r["sessionId"] == sid for r in records()):
        die("session %s is already running" % sid)
    cmd, cwd = lane_launch(a, {"sessionId": sid, "pid": 0})
    if not (a.new or a.in_):
        back = tmux("show-options", "-qv", "-t", own_session(), "@lane_from_" + re.sub(r"\W", "_", a.name), check=False)
        if back and any(p["wname"] == back for p in panes("-s")):
            a.in_ = back
        else:
            a.new = True
    place(a, a.name, cwd, cmd + ["-n", a.name])


def move(a):
    if not (a.new or a.in_):
        die("move needs --in <window|%pane> or --new")
    row = resolve(a.who)
    if row["pane"] == own_pane():
        die("refusing to move the hub's own pane")
    if a.new:
        tmux("break-pane", "-d", "-s", row["pane"], "-n", a.who)
        print("%s: moved to a new window" % a.who)
    else:
        target = window_target(a.in_)
        tmux("join-pane", "-d", split_flag(target), "-s", row["pane"], "-t", target)
        print("%s: moved into window %s" % (a.who, a.in_))


def descendants(pid):
    out = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.split()
    kids = {}
    for p, pp in zip(out[::2], out[1::2]):
        kids.setdefault(int(pp), []).append(int(p))
    def walk(x):
        return [y for k in kids.get(x, []) for y in walk(k) + [k]]
    return walk(pid)


def started(pid):
    return subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


def stop_services(pane):
    try:
        services = json.loads(opt(pane, "@lane_services") or "[]")
    except ValueError:
        services = []
    for s in services:
        if started(s["pid"]) != s["start"]:
            print("lane: pid %s no longer matches its registration; skipped" % s["pid"], file=sys.stderr)
            continue
        for pid in descendants(s["pid"]) + [s["pid"]]:  # children first
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass


def close(a):
    row = resolve(a.who)
    if row["pane"] == own_pane():
        die("refusing to close the hub's own pane")
    rec = record_for(row["pane"])
    if not rec and not a.force:
        die("%s is not a known Claude session; use --force" % a.who)
    if rec and rec.get("status") != "idle" and not a.force:
        die("%s is %s, not idle; use --force only if you mean it" % (a.who, rec.get("status")))
    stop_services(row["pane"])
    name = (rec or {}).get("name") or a.who
    tmux("set-option", "-t", own_session(), "@lane_from_" + re.sub(r"\W", "_", name), row["wname"])
    others = [p for p in panes("-t", row["win"]) if p["pane"] != row["pane"]]
    if row["wname"] == name and all(p["cmd"] in SHELLS for p in others):
        tmux("kill-window", "-t", row["win"])
        print("%s: closed with its window" % a.who)
    else:
        tmux("kill-pane", "-t", row["pane"])
        print("%s: closed the pane only" % a.who)


def listing(a):
    rows = []
    for p in panes(*(["-a"] if a.all else ["-s"])):
        r = record_for(p["pane"])
        if r and (not a.idle or r.get("status") == "idle"):
            rows.append((idle_age(r) or -1, p, r))
    for age, p, r in sorted(rows, key=lambda x: -x[0]):
        print("%s\t%s\t%s\tidle %s\tdraft %s" % (p["pane"], r.get("name", "-"), r.get("status", "?"),
              "?" if age < 0 else "%dm" % (age // 60), "yes" if has_draft(p["pane"]) else "no"))


def mark(a, pane, name, value):
    if value:
        tmux("set-option", "-p", "-t", pane, name, value)
    else:
        tmux("set-option", "-pu", "-t", pane, name)


def done(a):
    pane = resolve(a.who)["pane"]
    if opt(pane, "@lane_keep"):
        die("%s is kept (%s); run `lane keep %s clear` first" % (a.who, opt(pane, "@lane_keep"), a.who))
    mark(a, pane, "@lane_done", str(int(time.time())))
    mark(a, pane, "@lane_done_note", a.note)
    print("%s: queued for closing; nothing was closed" % a.who)


def keep(a):
    pane = resolve(a.who)["pane"]
    mark(a, pane, "@lane_keep", None if a.how == "clear" else a.how)
    if a.how != "clear":
        mark(a, pane, "@lane_done", None)
        mark(a, pane, "@lane_done_note", None)


def recall(a):
    hub_win = tmux("display", "-p", "-t", own_pane(), "#{window_id}")
    rows, allp = [], panes(*(["-a"] if a.all else ["-s"]))
    for p in allp:
        if opt(p["pane"], "@lane_keep") or p["win"] == hub_win:
            continue
        r = record_for(p["pane"])
        queued = opt(p["pane"], "@lane_done")
        age = idle_age(r) if r else None
        if queued:
            why = "done " + opt(p["pane"], "@lane_done_note")
        elif r and r.get("status") == "idle" and age is not None and age >= a.idle_days * 86400:
            why = "idle %dd" % (age // 86400)
        elif not r and p["cmd"] in SHELLS and any(record_for(q["pane"]) for q in allp if q["win"] == p["win"]):
            why = "bare shell beside an agent"
        else:
            continue
        rows.append("%s\t%s\t%s\tresume: %s" % (p["pane"], (r or {}).get("name", "-"), why.strip(),
                                               (r or {}).get("sessionId", "-")))
    print("\n".join(rows) if rows else "nothing to close")
    if rows:
        print("Which of these may I close? Nothing has been closed.")


def service(a):
    pane = own_pane()
    cur = json.loads(opt(pane, "@lane_services") or "[]")
    if a.cmd == "add":
        if not started(a.pid):
            die("pid %d is not running" % a.pid)
        cur.append({"pid": a.pid, "start": started(a.pid), "port": a.port})
        tmux("set-option", "-p", "-t", pane, "@lane_services", json.dumps(cur))
    else:
        for s in cur:
            print("%s\tport %s" % (s["pid"], s["port"] or "-"))


def main():
    p = argparse.ArgumentParser(prog="lane")
    sub = p.add_subparsers(dest="verb", required=True)

    def verb(name, fn, *positional):
        s = sub.add_parser(name)
        for x in positional:
            s.add_argument(x)
        s.set_defaults(fn=fn)
        return s

    s = verb("spawn", spawn, "name", "cwd", "brief"); where_args(s); s.add_argument("--permission-mode")
    s = verb("adopt", adopt, "who")
    s = verb("resume", resume, "name"); where_args(s)
    s = verb("move", move, "who"); where_args(s)
    s = verb("close", close, "who"); s.add_argument("--force", action="store_true")
    s = verb("list", listing); s.add_argument("--idle", action="store_true"); s.add_argument("--all", action="store_true")
    s = verb("done", done, "who"); s.add_argument("--note", default="")
    s = verb("keep", keep, "who"); s.add_argument("how", choices=["resident", "parked", "hub", "clear"])
    s = verb("recall", recall); s.add_argument("--all", action="store_true"); s.add_argument("--idle-days", type=float, default=1)
    s = verb("service", service)
    s.add_argument("cmd", choices=["add", "ls"]); s.add_argument("pid", nargs="?", type=int); s.add_argument("--port")
    a = p.parse_args()
    if a.verb == "service" and a.cmd == "add" and not a.pid:
        p.error("service add needs a pid")
    a.fn(a)


if __name__ == "__main__":
    main()
