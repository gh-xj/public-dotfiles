#!/usr/bin/env python3
"""Agent guard: push rules and checks to agents instead of hoping they read them.

Subcommands (hooks pass the hook JSON on stdin):
  pre-tool   PreToolUse hook. Blocks (exit 2) a tool call whose input contains a
             literal secret shape (age key, ops_ token, GitHub/Slack/API keys, PEM), a
             `brew bundle` form that bulk-uninstalls, and
             an edit to a file that holds another session's uncommitted edits
             (per the post-edit ledgers), since one commit would sweep up both.
  post-edit  PostToolUse hook. Records every edited path in a per-session
             ledger, then runs <repo>/tools/agent-post-edit <path> when that
             repo provides one. A failing check exits 2 so the agent sees it.
  after-commit  PostToolUse hook on shell tools. After a `git commit` in a repo
             listed in <rules>/after-commit.json ({"repos": [...], "run": [...]}),
             runs `run <repo>` and hands any output to the agent. Only a
             reminder: always exits 0, and logs each checked commit once.
  prompt     UserPromptSubmit hook. Prints the body of every rule file in
             $AGENT_GUARD_RULES (default ~/.config/agent-guard/rules) whose
             first line `match: <regex>` matches the prompt.
  session-start  SessionStart hook. Silent when all is well; otherwise at most one
             short stdout line per check (the agent's context): a TZ that
             differs from the system zone, uncommitted paths older than
             $AGENT_GUARD_DIRTY_DAYS (default 7) in the cwd repo, and scheduled
             jobs whose outcome record is failed, stale or unreadable.
             Never fails the session.
  ship       Commit what this session edited: group ledger paths by repo, run
             the repo gate (`task verify`, else `task check`), then commit only
             those paths. Never pushes. Usage: ship -m MSG [--session ID] [--dry-run]

Private rules and repo checks live in the private repos, not here.
"""
import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "agent-guard"
RULES = Path(os.environ.get("AGENT_GUARD_RULES", Path.home() / ".config/agent-guard/rules"))
PATCH_FILE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+)$", re.M)
# Secret shapes precise enough to block on. Patterns never match their own source.
SECRETS = {
    "age secret key": r"AGE-SECRET-KEY-1[0-9A-Z]{50,}",
    "1Password service-account token": r"ops_eyJ[A-Za-z0-9_\-]{40,}",
    "GitHub token": r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})",
    "Anthropic/OpenAI API key": r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{40,}",
    "AWS access key id": r"\bAKIA[0-9A-Z]{16}\b",
    "Slack token": r"\bxox[abeoprs]-[A-Za-z0-9\-]{20,}",
    "Google API key": r"\bAIza[0-9A-Za-z_\-]{35}",
    "private key block": r"-----BEGIN [A-Z ]*PRIVATE KEY-----\s+[A-Za-z0-9+/=]{40,}",
}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
CLAIM_TTL = 24 * 3600  # another session's uncommitted edit stops blocking after this
JOBS = ".local/state/public-dotfiles/jobs"  # outcome records; same reader contract as `task doctor`
DIRTY_STAT_CAP = 200
SHELL_TOOLS = {"Bash", "exec_command", "shell_command", "functions.exec_command"}
GATE_SUBCOMMANDS = {
    "go": {"test", "vet"}, "cargo": {"test", "clippy"}, "make": {"test", "check", "lint"},
    "npm": {"test", "lint", "typecheck"}, "yarn": {"test", "lint", "typecheck"},
    "pnpm": {"test", "lint", "typecheck"}, "golangci-lint": {"run"},
}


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


def after_commit():
    try:
        hook = read_hook()
        command = str((hook.get("tool_input") or {}).get("command") or "")
        if "commit" not in command:
            return 0
        conf = json.loads((RULES / "after-commit.json").read_text())
        repos = {os.path.realpath(os.path.expanduser(r)) for r in conf["repos"]}
        cwd = hook.get("cwd") or os.getcwd()
        # The commit may have happened elsewhere than cwd: `cd repo && ...`, `git -C repo ...`.
        named = [a or b or c for a, b, c in re.findall(r"""(?:\bcd|\s-C)\s+(?:"([^"]+)"|'([^']+)'|([^\s;&|)]+))""", command)]
        log = STATE / "after-commit.log"
        seen = log.read_text() if log.exists() else ""
        notes = []
        for d in [cwd, *(os.path.join(cwd, os.path.expandvars(os.path.expanduser(n))) for n in named)]:
            root = repo_root(os.path.join(d, "any"))  # repo_root takes a file path
            if not root or os.path.realpath(root) not in repos:
                continue
            head = git_out(root, "log", "-1", "--format=%H %ct").split()
            # A head older than this is not what this call committed.
            if len(head) != 2 or head[0] in seen or time.time() - int(head[1]) > 300:
                continue
            r = subprocess.run([*(os.path.expanduser(a) for a in conf["run"]), root],
                               capture_output=True, text=True, timeout=20)
            out = r.stdout.strip()
            row = f"{int(time.time())}\t{root}\t{head[0]}\t{'error' if r.returncode else 'reminded' if out else 'quiet'}\n"
            STATE.mkdir(parents=True, exist_ok=True)
            with open(log, "a") as f:
                f.write(row)
            seen += row
            if out:
                notes.append(out)
        if notes:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                     "additionalContext": "\n".join(notes)}}))
    except Exception:
        pass  # a reminder must never get in the way of a commit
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


def tz_line(env=None, link="/etc/localtime"):
    """An inherited TZ that disagrees with the system zone makes every date in the shell wrong."""
    tz = (os.environ if env is None else env).get("TZ", "").lstrip(":").rpartition("zoneinfo/")[2]
    system = os.readlink(link).partition("zoneinfo/")[2]
    if tz and system and tz != system:
        return f"TZ={tz} but system zone is {system}; dates in this shell are wrong. Prefix commands with env -u TZ."
    return None


def dirty_line(cwd, now=None, days=None):
    """Uncommitted paths in the cwd repo whose oldest mtime is past the threshold."""
    days = float(os.environ.get("AGENT_GUARD_DIRTY_DAYS") or 7) if days is None else days
    def git(*args):
        return subprocess.run(["git", "--no-optional-locks", "-C", cwd, *args], capture_output=True, text=True, timeout=2)
    top = git("rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return None
    root, paths, skip = top.stdout.strip(), [], False
    for entry in git("status", "--porcelain", "-z").stdout.split("\0"):
        if skip or len(entry) < 4:
            skip = False  # the second field of a rename/copy is its source path
            continue
        skip = "R" in entry[:2] or "C" in entry[:2]
        paths.append(entry[3:])
    mtimes = []
    for rel in paths[:DIRTY_STAT_CAP]:
        try:
            mtimes.append(os.lstat(os.path.join(root, rel)).st_mtime)
        except OSError:
            pass  # deleted paths have no age
    age = ((time.time() if now is None else now) - min(mtimes)) / 86400 if mtimes else 0
    if age <= days:
        return None
    return f"{Path(root).name}: {len(paths)} uncommitted paths, oldest {int(age)} days. Commit or ask xj."


def jobs_line(home=None, now=None, limit=6):
    """Scheduled jobs whose last outcome is failed, stale or unreadable (see public-control job_outcomes)."""
    now = time.time() if now is None else now
    bad = []
    for path in sorted(Path(home or Path.home(), JOBS).glob("*.json")):
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            record = None
        if not isinstance(record, dict) or not isinstance(record.get("at"), int) or not isinstance(record.get("expires"), int):
            bad.append(f"{path.stem} unreadable")
        elif record.get("ok") is not True:
            detail = " ".join(str(record.get("detail") or "").split())[:40]
            bad.append(f"{path.stem} failed" + (f" ({detail})" if detail else ""))
        elif now > record["expires"]:
            bad.append(f"{path.stem} stale ({int((now - record['at']) / 86400)}d since last run)")
    if not bad:
        return None
    more = f", +{len(bad) - limit} more" if len(bad) > limit else ""
    return f"scheduled jobs need attention: {', '.join(bad[:limit])}{more}. Records: ~/{JOBS}/"


def session_start():
    """Every check fails open and alone: a broken check must not cost the session or the others."""
    try:
        hook = {} if sys.stdin.isatty() else read_hook()
        cwd = hook.get("cwd") or os.getcwd()
    except Exception:
        cwd = os.getcwd()
    for check in (tz_line, lambda: dirty_line(cwd), jobs_line):
        try:
            line = check()
        except Exception:
            line = None
        if line:
            # Codex rejects hook output that starts like JSON, so no leading bracket.
            print("agent-guard: session: " + line)
    return 0


def strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from strings(x)


def git_out(root, *args):
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True).stdout.strip()


def foreign_edit(hook):
    """(path, session) when a file about to be edited already holds another session's
    uncommitted edits. Shared checkouts stage whole files, so either commit would
    carry the other session's hunk."""
    if hook.get("tool_name") not in EDIT_TOOLS:
        return None
    me, now = hook.get("session_id") or "", time.time()
    others = [l for l in (STATE / "touched").glob("*.jsonl")
              if l.stem != me and now - l.stat().st_mtime < CLAIM_TTL]
    for p in edited_paths(hook) if others else []:
        real = os.path.realpath(p)
        root = repo_root(real)
        if not root:
            continue
        rel = os.path.relpath(real, root)
        if not git_out(root, "status", "--porcelain", "--", rel):
            continue
        since = max(int(git_out(root, "log", "-1", "--format=%ct", "--", rel) or 0), now - CLAIM_TTL)
        for ledger in others:
            for line in ledger.read_text().splitlines():
                e = json.loads(line)
                if e["ts"] > since and os.path.realpath(e["path"]) == real:
                    return rel, ledger.stem[:8]
    return None


def is_verification(argv):
    if not argv:
        return False
    executable, *args = argv
    name = Path(executable).name
    if name in {"pytest", "check.sh"}:
        return True
    if name == "task":
        return any(re.search(r"(^|[-_:])(test|check|verify|lint)([-_:]|$)", arg)
                   for arg in args if not arg.startswith("-"))
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", name):
        return args[:2] == ["-m", "pytest"]
    if name == "nix":
        return args[:2] == ["flake", "check"]
    if name in {"npm", "pnpm", "yarn"} and args[:1] == ["run"]:
        args = args[1:]
    return bool(args and args[0] in GATE_SUBCOMMANDS.get(name, ()))


def masks_gate_status(command):
    """Detect simple shell pipelines that can hide a gate's exit code."""
    if not isinstance(command, str) or "|" not in command or "<<" in command or len(command) > 16384:
        return False
    lexer = shlex.shlex(command, posix=False, punctuation_chars="|;\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return False
    start = 0
    for index, token in enumerate(tokens):
        if token not in (";", "\n", "&&", "||", "|"):
            continue
        segment = tokens[start:index]
        if segment[:3] == ["set", "-o", "pipefail"] or segment[:2] == ["setopt", "pipefail"]:
            return False
        if token == "|" and is_verification(segment):
            target = index + (2 if tokens[index + 1:index + 2] == ["&"] else 1)
            if target < len(tokens) and Path(tokens[target]).name in {"head", "tail", "grep", "rg", "wc", "tee"}:
                return True
        start = index + 1
    return False


def brew_args(tokens):
    """The arguments after `brew` in one simple command, or None when it runs something else."""
    wrappers = {"env": {"-u", "-C", "-S"}, "sudo": {"-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T"},
                "command": set(), "exec": {"-a"}, "nohup": set(), "time": {"-o", "-f"}}
    values, skip = set(), False
    for index, token in enumerate(tokens):
        name = Path(token).name
        if skip:
            skip = False
        elif re.match(r"[A-Za-z_]\w*=", token):
            continue
        elif name in wrappers:
            values = wrappers[name]
        elif token.startswith("-"):
            skip = token in values
        else:
            return tokens[index + 1:] if name == "brew" else None
    return None


def destructive_brew(command):
    """The `brew bundle` form that bulk-uninstalls, or None."""
    if not isinstance(command, str) or "brew" not in command or len(command) > 16384:
        return None
    lexer = shlex.shlex(command.replace("\\\n", " "), posix=True, punctuation_chars=";&|\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    segment = []
    for token in [*tokens, ";"]:
        if token.strip(";&|\n"):
            segment.append(token)
            continue
        args, segment = brew_args(segment), []
        while args and args[0].startswith("-"):
            args = args[1:]
        if not args or args[0] != "bundle" or {"-h", "--help"} & set(args):
            continue
        verbs = [a for a in args[1:] if a in ("cleanup", "install", "upgrade")]
        if "cleanup" in verbs and "--dry-run" not in args:
            return "brew bundle cleanup"
        if "--force-cleanup" in args:  # with no subcommand, `brew bundle` installs
            return "brew bundle --force-cleanup"
    return None


def pre_tool():
    """Block a tool call whose input carries a literal secret (argv, file text, MCP args),
    a bulk `brew bundle` uninstall, or an edit that would mix with another session's uncommitted edits.
    Fail open on any error; never echo the match."""
    hook = read_hook()
    if not isinstance(hook, dict):
        return 0
    try:
        blob = "\n".join(strings(hook.get("tool_input") or {}))
        hits = [name for name, rx in SECRETS.items() if re.search(rx, blob)]
    except Exception:
        hits = []
    if hits:
        print(f"agent-guard: blocked, tool input contains a literal {', '.join(hits)}. "
              "Pass secrets by file, stdin or a resolver (op read, sops -d, agent-secret), "
              "never inline.", file=sys.stderr)
        return 2
    tool_input = hook.get("tool_input")
    if hook.get("tool_name") in SHELL_TOOLS and isinstance(tool_input, dict):
        command = tool_input.get("command") or tool_input.get("cmd")
        if masks_gate_status(command):
            print("agent-guard: a pipe can hide the verification exit code. Set pipefail or save the output and record the exit code.",
                  file=sys.stderr)
            return 2
        destructive = destructive_brew(command)
        if destructive:
            print(f"agent-guard: blocked, `{destructive}` uninstalls every formula and cask absent from the "
                  "Brewfile and resets Homebrew's trust store. Ask the owner to run it.", file=sys.stderr)
            return 2
    try:
        clash = foreign_edit(hook)
    except Exception:
        clash = None
    if clash:
        print(f"agent-guard: blocked, {clash[0]} has uncommitted edits from session {clash[1]}; "
              "a commit would sweep up both. Ask that session to commit first (ListAgents, "
              "SendMessage), or work in an agent/* worktree (EnterWorktree). If it is gone, ask xj. "
              "Do not route around this with shell edits.", file=sys.stderr)
        return 2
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
    sub.add_parser("pre-tool")
    sub.add_parser("after-commit")
    sub.add_parser("prompt")
    sub.add_parser("session-start")
    s = sub.add_parser("ship")
    s.add_argument("-m", "--message", required=True)
    s.add_argument("--session")
    s.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    return {"post-edit": post_edit, "pre-tool": pre_tool, "prompt": prompt,
            "after-commit": after_commit,
            "session-start": session_start}.get(args.cmd, lambda: ship(args))()


if __name__ == "__main__":
    sys.exit(main())
