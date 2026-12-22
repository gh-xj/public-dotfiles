#!/usr/bin/env python3
"""Claude Code and Codex SessionStart hook: tell the terminal how to resume this conversation.

Usage: rex-resume-hook.py [claude|codex]. Codex keeps OSC7577_TOKEN out of hook environments, so
the token is then read from the environment of the process being resumed.

Claude Code runs hooks without a controlling terminal, and Rex's own hook only reports from
Claude's terminal, so no resume record is ever written. Send the Program Resume Protocol
report (OSC 7577, https://www.superlogical.com/rex/docs/build/program-resume) ourselves.
"""
from __future__ import annotations  # macOS system python3 is 3.9

import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time

RESUME = {"claude": ["claude", "--resume"], "codex": ["codex", "resume"]}


def process(pid: int) -> tuple[int, str, str, list[str]] | None:
    """Return (parent pid, tty, name, argv) of a process."""
    out = subprocess.run(["ps", "-o", "ppid=,tty=,ucomm=", "-p", str(pid)], capture_output=True, text=True).stdout.split()
    if len(out) < 3:
        return None
    args = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(pid)], capture_output=True, text=True).stdout.split()
    return int(out[0]), out[1], out[2], args


def agent_process(agent: str) -> tuple[int, str] | None:
    """Return the process to resume: the nearest agent ancestor, or the PTY wrapper that runs Claude.

    A nested agent has no terminal of its own and is skipped, so it cannot replace the pane's record.
    """
    pid = os.getppid()
    while pid > 1 and (found := process(pid)):
        parent, tty, name, args = found
        if name == agent:
            if tty == "??":
                return None
            wrapper = process(parent)
            if wrapper and any(arg.endswith("/claude-shape/claude") for arg in wrapper[3][:2]):
                pid, tty = parent, wrapper[1]
            return pid, "/dev/" + tty
        pid = parent
    return None


def encode(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def process_token(pid: int) -> str | None:
    out = subprocess.run(["ps", "eww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    match = re.search(r" OSC7577_TOKEN=(\S+)", out)
    return match.group(1) if match else None


def main(agent: str = "claude") -> None:
    event = json.load(sys.stdin)
    found = agent_process(agent)
    if not found or not event.get("session_id"):
        return
    pid, tty = found
    token = os.environ.get("OSC7577_TOKEN") or process_token(pid)
    if not token:
        return
    command = [*RESUME[agent], event["session_id"]]  # Rex adds the flags its rule keeps.
    body = f"pid={pid}:time={int(time.time())}:argv={','.join(map(encode, command))}:cwd={encode(event['cwd'])}"
    mac = hashlib.sha256(f"{body}:{token}".encode()).hexdigest()
    with open(tty, "wb", buffering=0) as out:
        out.write(f"\x1b]7577;{body}:mac={mac}\x1b\\".encode())


if __name__ == "__main__":
    try:
        main(*sys.argv[1:2])
    except (OSError, ValueError, KeyError) as error:
        print(f"rex-resume-hook: {error}", file=sys.stderr)
