#!/usr/bin/env python3
"""Name the Rex block after the agent session from documented hook input; never inspect agent runtime databases."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def belongs_to_block(block, parent):
    """Detached hooks from a replaced process must not clear its successor."""
    try:
        called = subprocess.check_output(["rex", "block", "call", "-b", block, "process"], text=True)
        root = json.loads(called)["child"]["pid"]
        rows = subprocess.check_output(["ps", "-axo", "pid=,ppid="], text=True)
        parents = {int(pid): int(ppid) for pid, ppid in (row.split() for row in rows.splitlines())}
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError):
        return False  # Unknown ancestry is not permission to clear identity.
    seen = set()
    while parent > 1 and parent not in seen:
        if parent == root:
            return True
        seen.add(parent)
        parent = parents.get(parent, 0)
    return False


def main():
    provider, event = sys.argv[1:]
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,31}", provider) or event not in ("start", "end"):
        raise SystemExit("usage: agent-session <provider> start|end")
    block = os.getenv("REX_BLOCK", "")
    if not block:
        return
    data = json.load(sys.stdin)
    if event == "end":
        if belongs_to_block(block, os.getppid()):
            subprocess.run(["agent-pane-title", "clear"], check=True)
        return
    # Only a fresh startup takes the repo name: compact, resume, clear and fork keep the pane's label.
    if data.get("source") not in (None, "", "startup"):
        return
    # Presentation only: never return Claude sessionTitle, which would replace
    # its native first-prompt title. Official statusLine names supersede this.
    cwd = data.get("cwd") or os.getcwd()
    names = subprocess.check_output(["git", "rev-parse", "--local-env-vars"], text=True).split()
    git_env = {key: value for key, value in os.environ.items() if key not in names}
    result = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"], capture_output=True, text=True, env=git_env)
    repo = Path(result.stdout.strip() if result.returncode == 0 else cwd).name or "session"
    prefix = "" if provider == "claude" else provider.capitalize() + " · "  # the default provider carries no prefix
    subprocess.run(["agent-pane-title", "set", prefix + repo], check=True)


if __name__ == "__main__":
    main()
