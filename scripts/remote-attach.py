#!/usr/bin/env python3
"""Interactive-only remote attach guard.

  remote-attach.py [--check "CMD ARGS"] [--timeout SEC] -- ATTACH_ARGV...

Refuses without a TTY on stdin and stdout. Runs the optional credential check
(`--check`, split with shlex and run without a shell, e.g. `klist -s` or `ssh-add -l`) under --timeout; only
that check is time-limited. On success execs the attach command directly, so the
attach session itself has no timeout and no wrapper. Passwords are never read.
"""
import argparse
import os
import shlex
import subprocess
import sys


def gate(check, timeout, tty=None):
    """Return 0 when attach may proceed, else a nonzero exit code."""
    if tty is None:
        tty = sys.stdin.isatty() and sys.stdout.isatty()
    if not tty:
        print("refused: interactive terminal required", file=sys.stderr)
        return 2
    if check:
        try:
            r = subprocess.run(check, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            print("refused: credential check failed or timed out", file=sys.stderr)
            return 3
        if r.returncode:
            print("refused: no valid credential", file=sys.stderr)
            return 3
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--check", type=shlex.split)
    p.add_argument("--timeout", type=float, default=10)
    p.add_argument("attach", nargs="+")
    args = p.parse_args(argv)
    code = gate(args.check, args.timeout)
    if code:
        return code
    os.execvp(args.attach[0], args.attach)


if __name__ == "__main__":
    sys.exit(main())
