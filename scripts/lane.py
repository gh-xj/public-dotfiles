#!/usr/bin/env python3
"""Hub/lane helper for Rex + Claude Code.

Layout: Rex session = the hub's department, window = topic, block = a lane. A block's Claude session is found by
walking the session record's parent processes up to the block's own processes (`rex block call process`); Claude
Code's session records (sessions/*.json) and transcripts (projects/*/<id>.jsonl) are internals, read in this one
place, and anything missing or half-written is "unknown". Keep/done/service marks live in one small JSON file.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))  # nix wrappers use PYTHONPATH instead
from rex_cli import find_rex  # noqa: E402

CONFIG = Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
STATE = Path(os.getenv("LANE_STATE") or Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state") / "lane/state.json")
MODES = ["plan", "default", "acceptEdits", "auto", "bypassPermissions"]  # least to most permissive
SHELLS = {"zsh", "bash", "fish", "sh", "dash"}


def die(msg):
    sys.exit("lane: " + msg)


def rex_bin():
    """Interactive lane commands need a real Rex CLI; see lib/rex_cli.py for the lookup order."""
    return find_rex() or die("rex not found: put it on PATH or set REX_BIN_DIR")


def rex(*args, check=True):
    env = dict(os.environ)
    if env.get("LANE_SESSION"):  # a named session wins over the caller's own block
        env.pop("REX_BLOCK", None)
        env["REX_SESSION"] = env["LANE_SESSION"]
    r = subprocess.run([rex_bin(), *args], capture_output=True, text=True, env=env)
    if check and r.returncode:
        die("rex %s failed: %s" % (args[0], r.stderr.strip()))
    return r.stdout


def rex_json(*args, check=True):
    out = rex(*args, check=check)
    try:
        return json.loads(out)
    except ValueError:
        return {}


def own_block():
    block = os.getenv("REX_BLOCK")
    if not block:
        die("run inside the hub's Rex pane (REX_BLOCK is not set)")
    return block


def own_session():
    # LANE_SESSION lets one hub open a hub in another Rex session; everything else stays in one's own.
    return os.getenv("LANE_SESSION") or rex_json("whoami", "--json").get("session_id") or die("cannot tell which Rex session this is")


# ---- state: one small file, pruned to live blocks --------------------------------

def load_state():
    try:
        s = json.loads(STATE.read_text())
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(s):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=STATE.parent)
    with os.fdopen(fd, "w") as f:
        json.dump(s, f)
    os.replace(tmp, STATE)


def mark(block, **kv):
    s = load_state()
    cur = s.setdefault("blocks", {}).setdefault(block, {})
    for k, v in kv.items():
        if v in (None, "", []):
            cur.pop(k, None)
        else:
            cur[k] = v
    if not cur:
        s["blocks"].pop(block, None)
    save_state(s)


def marks(block):
    return load_state().get("blocks", {}).get(block, {})


# ---- Claude Code internals -------------------------------------------------------

def parents():
    out = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True).stdout.split()
    return {int(p): int(pp) for p, pp in zip(out[::2], out[1::2])}


def chain(pid, ppid):
    seen = []
    while pid and pid not in seen and len(seen) < 64:
        seen.append(pid)
        pid = ppid.get(pid, 0)
    return seen


def records():
    out = []
    for f in (CONFIG / "sessions").glob("*.json"):
        try:
            r = json.loads(f.read_text())
            r = dict(r, pid=int(r["pid"]), sessionId=str(r["sessionId"]))
            os.kill(r["pid"], 0)
        except (OSError, ValueError, KeyError, TypeError):
            continue  # missing, half-written or dead: unknown
        if r.get("kind", "interactive") == "interactive":
            out.append(r)
    return out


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
    """ps prints argv space-joined (not shell-quoted) and model ids contain no spaces, so split on whitespace and
    ignore everything after the first `--` (the prompt)."""
    args = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(pid)], capture_output=True, text=True).stdout.split()
    if "--" in args:
        args = args[:args.index("--")]
    for i, a in enumerate(args):
        if a == "--model" and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--model="):
            return a[8:]


# ---- Rex model ---------------------------------------------------------------------

def blocks_of(session):
    """Every tiled block of a session with its window, layout direction, shell-ness and Claude record."""
    ins = rex_json("session", "inspect", session, "--json")
    ppid, recs, rows = parents(), records(), []
    for w in ins.get("windows", []):
        for layer in w.get("layers", []):
            top = (layer.get("layout") or {}).get("split") or {}
            direction = "below" if top.get("direction") == "vertical" else "right"
            for b in layer.get("blocks", []):
                p = rex_json("block", "call", "-s", session, "-b", b["block_id"], "process", check=False)
                pids = {x["pid"] for x in [p.get("foreground"), p.get("child"), *p.get("ancestors", [])] if x}
                fg = (p.get("foreground") or p.get("child") or {}).get("name", "")
                hit = [r for r in recs if pids & set(chain(r["pid"], ppid))]
                rows.append(dict(block=b["block_id"], label=b.get("label", ""), win=w["window_id"],
                                 wname=w.get("label", ""), dir=direction, cmd=fg,
                                 rec=hit[0] if len(hit) == 1 else None, session=session))
    return rows


def all_rows(everything=False):
    if everything:
        sessions = [s["session_id"] for s in rex_json("ls", "--json").get("sessions", [])]
    else:
        sessions = [own_session()]
    return [r for s in sessions for r in blocks_of(s)]


def me(rows):
    mine = [r for r in rows if r["block"] == own_block()]
    return mine[0] if mine else None


def hub_facts(rows):
    row = me(rows)
    return transcript(row["rec"]["sessionId"]) if row and row["rec"] else {}


def lane_name(row):
    return (row["rec"] or {}).get("name") or row["label"]


def resolve(who, rows):
    """One block of the hub's own Rex session, named by block id (or hex suffix), label or session name."""
    hit = [r for r in rows if who in (r["block"],) or (len(who) >= 4 and re.fullmatch(r"[0-9a-f]+", who)
                                                       and r["block"].endswith(who))]
    hit = hit or [r for r in rows if who in (r["label"], (r["rec"] or {}).get("name"))]
    if len(hit) != 1:
        die("%d lanes match %r in this Rex session" % (len(hit), who))
    return hit[0]


def window_of(where, rows):
    hit = {r["win"] for r in rows if where in (r["win"], r["wname"])}
    if not hit:
        hit = {r["win"] for r in rows if where == r["block"] or r["block"].endswith(where)}
    if len(hit) != 1:
        die("no unique window or lane %r in this Rex session" % where)
    return hit.pop()


def anchor(win, rows):
    mine = [r for r in rows if r["win"] == win]
    return next((r for r in mine if r["rec"]), mine[0])


def tail(block, n=8):
    return "\n".join(rex("capture", "-b", block, "--trim", check=False).rstrip().splitlines()[-n:])


SGR = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
DIM = re.compile(r"\x1b\[2m.*?(?=\x1b\[(?:0?m|22m)|$)")  # an SGR-2 run: Claude's dim input suggestion


def box_text(capture):
    """Lines of the input box from a VT capture, or None when no box is found. A rule is a line starting with a
    run of dashes (a wide pane's top rule may end with the block title); dim suggestions are not typed text."""
    raw = [l.replace("\u00a0", " ") for l in capture.splitlines()]
    rules = [i for i, l in enumerate(raw) if re.match(r"^[─-]{5,}", SGR.sub("", l))]
    if len(rules) < 2:
        return None
    return [SGR.sub("", DIM.sub("", l)) for l in raw[rules[-2] + 1:rules[-1]]]


def has_draft(block, session=None):
    """Typed text in the block's input box. `session` is for blocks of another Rex session (-s)."""
    target = ["-s", session] if session else []
    out = rex("capture", *target, "-b", block, "--format=vt", check=False)
    box = box_text(out)
    if box is not None:  # only the box counts: an echoed earlier prompt above it is not a draft
        return any(l.strip(" >❯") and not re.match(r"^\W*\d+\.\s", l) for l in box)  # "> 1. x" is a menu pick
    lines = [SGR.sub("", DIM.sub("", l)) for l in out.rstrip().splitlines()][-8:]
    return any(re.match(r"^\W*[>❯]\s+\S", l) for l in lines)


def registered(row, old):
    ppid, recs = parents(), records()
    p = rex_json("block", "call", "-b", row, "process", check=False)
    pids = {x["pid"] for x in [p.get("foreground"), p.get("child"), *p.get("ancestors", [])] if x}
    return any(r["pid"] not in old and pids & set(chain(r["pid"], ppid)) for r in recs)


def wait_registered(block, old):
    end = time.time() + float(os.getenv("LANE_TIMEOUT", "30"))
    while time.time() < end:
        if registered(block, old):
            return
        time.sleep(0.3)
    die("session did not register within the timeout (untrusted folder prompt?). Last lines of %s:\n%s"
        % (block, tail(block)))


def command(argv):
    """A login shell gives the pane the user's PATH (hooks and tools need it); the Rex server's is bare."""
    exe = shutil.which(argv[0]) or die("%s not found on PATH" % argv[0])
    return ["/bin/zsh", "-lc", 'exec "$@"', "zsh", exe, *argv[1:]]


def place(a, name, cwd, argv, rows, replacing=None):
    """Start argv in a new window or beside a lane; wait for its session record."""
    old = {r["pid"] for r in records()}
    argv = command(argv)
    if replacing:  # wait for the old process to go, then become the new one: never two on one session
        argv = ["/bin/sh", "-c", 'while kill -0 "$0" 2>/dev/null; do sleep 0.2; done; exec "$@"', str(replacing["rec"]["pid"]), *argv]
    actor = ["--env", "WORK_ACTOR=%s" % name]  # so the lane's `work` writes are attributed
    if a.new:
        out = rex_json("window", "new", *(["-s", os.environ["LANE_SESSION"]] if os.getenv("LANE_SESSION") else []), name, "-c", cwd, *actor, "--shell=none", "--focus=false", "--json", "--", *argv)
        where = "new window"
    else:
        win = window_of(a.in_, rows)
        anc = anchor(win, rows)
        n = sum(1 for r in rows if r["win"] == win and r["rec"])
        if n >= 4:
            print("lane: warning: that window already has %d agent panes" % n, file=sys.stderr)
        out = rex_json("split", "-b", anc["block"], "--split=" + anc["dir"], "-c", cwd, *actor, "--shell=none",
                       "--focus=false", "--json", "--", *argv)
        where = "pane in window %s" % anc["wname"]
    new = (out.get("block_ids") or [None])[0] or die("rex did not report the new block")
    rex("block", "rename", new, name, check=False)
    if replacing:
        mark(new, **marks(replacing["block"]))
        s = load_state()
        s.get("blocks", {}).pop(replacing["block"], None)
        save_state(s)
        rex("block", "close", replacing["block"])  # frees the session; the waiting wrapper then execs the new one
    wait_registered(new, old)
    print("%s: started in %s (%s)" % (name, where, new))
    return new


def where_args(p):
    g = p.add_mutually_exclusive_group()
    g.add_argument("--in", dest="in_", metavar="WINDOW|BLOCK")
    g.add_argument("--new", action="store_true")


# ---- verbs ---------------------------------------------------------------------------

def spawn(a):
    if not (a.new or a.in_):
        die("spawn needs --in <window|block> or --new")
    if not Path(a.cwd).is_dir() or not Path(a.brief).is_file():
        die("cwd or brief does not exist")
    rows = all_rows()
    cmd = ["claude", "-n", a.name] + (["--model", a.model] if a.model else [])
    if a.permission_mode:
        hub = hub_facts(rows).get("mode")
        if hub not in MODES or a.permission_mode not in MODES:
            die("cannot verify the hub's permission mode; refusing --permission-mode")
        if MODES.index(a.permission_mode) > MODES.index(hub):
            die("%s is more permissive than the hub's %s" % (a.permission_mode, hub))
        cmd += ["--permission-mode", a.permission_mode]
    prompt = "Read the brief at %s and do the work it describes." % Path(a.brief).resolve()
    if os.getenv("CLAUDE_CODE_MESSAGING_SOCKET"):
        prompt += " Report to the hub through the messaging socket %s." % os.environ["CLAUDE_CODE_MESSAGING_SOCKET"]
    place(a, a.name, str(Path(a.cwd).resolve()), cmd + [prompt], rows)


def lane_launch(rec, rows, in_place=False):
    t = transcript(rec["sessionId"])
    cmd = ["claude", "--resume", rec["sessionId"]]
    if t.get("mode"):
        cmd += ["--permission-mode", t["mode"]]  # the lane's own last mode, never the hub's
    model = argv_model(rec["pid"]) if rec["pid"] and in_place else None
    model = model or t.get("model") or hub_facts(rows).get("model")
    if in_place and not model:
        die("no model known for this session (argv, transcript, hub): refusing")
    if model:
        cmd += ["--model", model]
    cwd = t.get("cwd")
    if not cwd or not Path(cwd).is_dir():
        print("lane: original cwd %r is missing; using %s" % (cwd, os.getcwd()), file=sys.stderr)
        cwd = os.getcwd()
    return cmd, cwd


def adopt(a):
    rows = all_rows()
    row = resolve(a.who, rows)
    rec = row["rec"]
    if not rec or rec.get("status") != "idle":
        die("%s is not a known idle Claude session" % a.who)
    cmd, cwd = lane_launch(rec, rows, in_place=True)
    a.new, a.in_ = False, row["block"]
    place(a, lane_name(row), cwd, cmd, rows, replacing=row)
    print("%s: restarted beside the old pane, which is closed" % a.who)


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
    rows = all_rows()
    cmd, cwd = lane_launch({"sessionId": sid, "pid": 0}, rows)
    if not (a.new or a.in_):
        back = load_state().get("from", {}).get(own_session() + a.name)
        if back and any(r["wname"] == back for r in rows):
            a.in_ = back
        else:
            a.new = True
    place(a, a.name, cwd, cmd + ["-n", a.name], rows)


def move(a):
    if not (a.new or a.in_):
        die("move needs --in <window|block> or --new")
    rows = all_rows()
    row = resolve(a.who, rows)
    if row["block"] == own_block():
        die("refusing to move the hub's own pane")
    if a.new:  # Rex only moves next to another block, so hold the new window with a throwaway shell
        out = rex_json("window", "new", a.who, "--focus=false", "--json")
        hold = (out.get("block_ids") or [None])[0] or die("rex did not report the new window")
        rex("move", row["block"], "right", hold)
        rex("block", "close", hold)
        print("%s: moved to a new window" % a.who)
    else:
        anc = anchor(window_of(a.in_, rows), rows)
        rex("move", row["block"], anc["dir"], anc["block"])
        print("%s: moved into window %s" % (a.who, a.in_))


def descendants(pid, ppid):
    kids = {}
    for p, pp in ppid.items():
        kids.setdefault(pp, []).append(p)

    def walk(x):
        return [y for k in kids.get(x, []) for y in walk(k) + [k]]
    return walk(pid)


def started(pid):
    return subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()


def stop_services(block):
    ppid = parents()
    for s in marks(block).get("services", []):
        if started(s["pid"]) != s["start"]:
            print("lane: pid %s no longer matches its registration; skipped" % s["pid"], file=sys.stderr)
            continue
        for pid in descendants(s["pid"], ppid) + [s["pid"]]:  # children first
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass


def close(a):
    rows = all_rows()
    row = resolve(a.who, rows)
    if row["block"] == own_block():
        die("refusing to close the hub's own pane")
    rec = row["rec"]
    if not rec and not a.force:
        die("%s is not a known Claude session; use --force" % a.who)
    if rec and rec.get("status") != "idle" and not a.force:
        die("%s is %s, not idle; use --force only if you mean it" % (a.who, rec.get("status")))
    stop_services(row["block"])
    name = lane_name(row) or a.who
    s = load_state()
    s.setdefault("from", {})[row["session"] + name] = row["wname"]
    s.get("blocks", {}).pop(row["block"], None)
    save_state(s)
    others = [r for r in rows if r["win"] == row["win"] and r["block"] != row["block"]]
    if row["wname"] == name and all(r["cmd"] in SHELLS for r in others):
        rex("window", "close", row["win"])
        print("%s: closed with its window" % a.who)
    else:
        rex("block", "close", row["block"])
        print("%s: closed the pane only" % a.who)


def listing(a):
    rows = []
    for r in all_rows(a.all):
        rec = r["rec"]
        if rec and (not a.idle or rec.get("status") == "idle"):
            rows.append((idle_age(rec) or -1, r))
    for age, r in sorted(rows, key=lambda x: -x[0]):
        print("%s\t%s\t%s\tidle %s\tdraft %s" % (r["block"], lane_name(r) or "-", r["rec"].get("status", "?"),
              "?" if age < 0 else "%dm" % (age // 60), "yes" if has_draft(r["block"], r.get("session")) else "no"))


def done(a):
    row = resolve(a.who, all_rows())
    if marks(row["block"]).get("keep"):
        die("%s is kept (%s); run `lane keep %s clear` first" % (a.who, marks(row["block"])["keep"], a.who))
    mark(row["block"], done=int(time.time()), note=a.note)
    print("%s: queued for closing; nothing was closed" % a.who)


def keep(a):
    row = resolve(a.who, all_rows())
    mark(row["block"], keep=None if a.how == "clear" else a.how)
    if a.how != "clear":
        mark(row["block"], done=None, note=None)


def recall(a):
    allp = all_rows(a.all)
    mine = me(allp)
    rows = []
    for r in allp:
        m = marks(r["block"])
        if m.get("keep") or (mine and r["win"] == mine["win"]):
            continue
        rec, age = r["rec"], idle_age(r["rec"]) if r["rec"] else None
        if m.get("done"):
            why = "done " + m.get("note", "")
        elif rec and rec.get("status") == "idle" and age is not None and age >= a.idle_days * 86400:
            why = "idle %dd" % (age // 86400)
        elif not rec and r["cmd"] in SHELLS and any(q["rec"] for q in allp if q["win"] == r["win"]):
            why = "bare shell beside an agent"
        else:
            continue
        rows.append("%s\t%s\t%s\tresume: %s" % (r["block"], lane_name(r) or "-", why.strip(), (rec or {}).get("sessionId", "-")))
    print("\n".join(rows) if rows else "nothing to close")
    if rows:
        print("Which of these may I close? Nothing has been closed.")


def service(a):
    block = own_block()
    cur = marks(block).get("services", [])
    if a.cmd == "add":
        if not started(a.pid):
            die("pid %d is not running" % a.pid)
        mark(block, services=cur + [{"pid": a.pid, "start": started(a.pid), "port": a.port}])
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

    s = verb("spawn", spawn, "name", "cwd", "brief"); where_args(s); s.add_argument("--permission-mode"); s.add_argument("--model")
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
