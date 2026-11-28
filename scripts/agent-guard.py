#!/usr/bin/env python3
"""Agent guard: push rules and checks to agents instead of hoping they read them.

Subcommands (hooks pass the hook JSON on stdin):
  post-edit  PostToolUse hook. Records every edited path in a per-session
             ledger, then runs <repo>/tools/agent-post-edit <path> when that
             repo provides one. A failing check exits 2 so the agent sees it.
  prompt     UserPromptSubmit hook. Prints the body of every rule file in
             $AGENT_GUARD_RULES (default ~/.config/agent-guard/rules) whose
             first line `match: <regex>` matches the prompt.
  ship       Commit what this session edited: group ledger paths by repo, run
             the repo gate (`task verify`, else `task check`), then commit only
             those paths. Never pushes. Usage: ship -m MSG [--session ID] [--dry-run]

Private rules and repo checks live in the private repos, not here.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "agent-guard"
RULES = Path(os.environ.get("AGENT_GUARD_RULES", Path.home() / ".config/agent-guard/rules"))
PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", re.M)


def read_hook():
    raw = sys.stdin.read()
    try:
        return json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        return {}


def edited_paths(hook):
    ti = hook.get("tool_input") or {}
    cwd = hook.get("cwd") or os.getcwd()
    paths: list[str] = [v for k in ("file_path", "notebook_path", "path") if isinstance(v := ti.get(k), str)]
    # Codex apply_patch: file names live inside the patch text.
    for key in ("input", "patch", "command"):
        val = ti.get(key)
        if isinstance(val, list):
            val = " ".join(map(str, val))
        if isinstance(val, str):
            paths += PATCH_FILE.findall(val)
    return [str(Path(cwd, p).resolve()) if not os.path.isabs(p) else p for p in paths]


def repo_root(path):
    d = Path(path).parent
    while not d.exists() and d != d.parent:
        d = d.parent
    r = subprocess.run(["git", "-C", str(d), "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def post_edit():
    hook = read_hook()
    paths = edited_paths(hook)
    if not paths:
        return 0
    session = hook.get("session_id") or "unknown"
    (STATE / "touched").mkdir(parents=True, exist_ok=True)
    with open(STATE / "touched" / f"{session}.jsonl", "a") as f:
        for p in paths:
            f.write(json.dumps({"ts": int(time.time()), "path": p}) + "\n")
    failures = []
    for p in paths:
        root = repo_root(p)
        if not root:
            continue
        check = Path(root, "tools/agent-post-edit")
        if os.access(check, os.X_OK):
            r = subprocess.run([str(check), p], cwd=root, capture_output=True, text=True, timeout=30)
            if r.returncode != 0:
                failures.append(f"{check} {p}:\n{(r.stdout + r.stderr).strip()}")
    if failures:
        print("agent-guard: repo check failed; fix before continuing.\n" + "\n\n".join(failures), file=sys.stderr)
        return 2
    return 0


def prompt():
    text = read_hook().get("prompt", "")
    if not text or not RULES.is_dir():
        return 0
    out = []
    for rule in sorted(RULES.glob("*.md")):
        head, _, body = rule.read_text().partition("\n")
        m = re.match(r"match:\s*(.+)", head)
        if m and re.search(m.group(1).strip(), text, re.I):
            out.append(body.strip())
    if out:
        print("\n\n".join(out))
    return 0


def latest_ledger(session):
    d = STATE / "touched"
    if session:
        return d / f"{session}.jsonl"
    files = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime) if d.is_dir() else []
    return files[-1] if files else None


def gate(root):
    tasks = subprocess.run(["task", "--list-all", "--json"], cwd=root, capture_output=True, text=True)
    names = {t["name"] for t in json.loads(tasks.stdout or "{}").get("tasks", [])} if tasks.returncode == 0 else set()
    for name in ("verify", "check"):
        if name in names:
            return ["task", name]
    return None


def ship(args):
    ledger = latest_ledger(args.session)
    if not ledger or not ledger.exists():
        print("agent-guard ship: no ledger for this session", file=sys.stderr)
        return 1
    by_repo = {}
    for line in ledger.read_text().splitlines():
        p = json.loads(line)["path"]
        root = repo_root(p)
        if root:
            by_repo.setdefault(root, set()).add(os.path.relpath(p, root))
    status = 0
    for root, rels in sorted(by_repo.items()):
        dirty = subprocess.run(["git", "status", "--porcelain", "--", *sorted(rels)], cwd=root,
                               capture_output=True, text=True).stdout.rstrip()
        if not dirty:
            continue
        changed = sorted({l[3:].split(" -> ")[-1].strip('"') for l in dirty.splitlines()})
        cmd = gate(root)
        if args.dry_run:
            print(f"[dry-run] {root}: gate={' '.join(cmd) if cmd else 'none'} paths={changed}")
            continue
        if cmd and subprocess.run(cmd, cwd=root, capture_output=True).returncode != 0:
            print(f"BLOCKED {root}: `{' '.join(cmd)}` failed; nothing committed")
            status = 1
            continue
        subprocess.run(["git", "add", "-A", "--", *changed], cwd=root, check=True)
        r = subprocess.run(["git", "commit", "-q", "-m", args.message, "--", *changed], cwd=root,
                           capture_output=True, text=True)
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture_output=True, text=True).stdout.strip()
        print(f"{'COMMITTED' if r.returncode == 0 else 'FAILED'} {root} {sha if r.returncode == 0 else r.stderr.strip()}")
        status |= r.returncode != 0
    return status


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("post-edit")
    sub.add_parser("prompt")
    s = sub.add_parser("ship")
    s.add_argument("-m", "--message", required=True)
    s.add_argument("--session")
    s.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    return {"post-edit": post_edit, "prompt": prompt}.get(args.cmd, lambda: ship(args))()


if __name__ == "__main__":
    sys.exit(main())
