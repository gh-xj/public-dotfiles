#!/usr/bin/env python3
"""Run a scheduled job and record its outcome for `task doctor` and agent-guard.

Usage: agent-job <name> [--expires 8d] [--timeout 45m] -- <cmd> [args...]

Runs <cmd> without TZ in its environment (an inherited TZ makes a job's dates
wrong), in its own process group, with stdout and stderr passed through. When it
ends, writes ~/.local/state/public-dotfiles/jobs/<name>.json atomically:
  {"ok":true,"at":<epoch>,"expires":<epoch>,"detail":"exit 0 in 312s"}
`--expires` (default 2d) is how long after this run silence becomes a finding;
set it a little above the schedule interval. `--timeout` ends the whole process
group (TERM, then KILL) and exits 124. Otherwise exits with the command's code.
Durations: a number with s, m, h or d; a bare number is seconds.
"""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

UNITS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}
GRACE = 10  # seconds between TERM and KILL


def seconds(text):
    m = re.fullmatch(r"(\d+)([smhd]?)", text)
    if not m or int(m.group(1)) == 0:
        raise ValueError(text)
    return int(m.group(1)) * UNITS[m.group(2)]


def parse(argv):
    if "--" not in argv:
        raise ValueError("missing --")
    cut = argv.index("--")
    head, cmd = argv[:cut], argv[cut + 1:]
    opts = {"--expires": 2 * 86400, "--timeout": None}
    if not head or not cmd or len(head) % 2 != 1 or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", head[0]):
        raise ValueError("name or command")
    for flag, value in zip(head[1::2], head[2::2]):
        if flag not in opts:
            raise ValueError(flag)
        opts[flag] = seconds(value)
    return head[0], opts["--expires"], opts["--timeout"], cmd


def record(name, ok, expires, detail, home=None, now=None):
    """Same shape as the shell writers: compact JSON, integer epochs, one line."""
    now = int(time.time() if now is None else now)
    directory = Path(home or Path.home(), ".local/state/public-dotfiles/jobs")
    directory.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"ok": bool(ok), "at": now, "expires": now + expires, "detail": detail}, separators=(",", ":"))
    tmp = directory / f".{name}.{os.getpid()}.tmp"  # not *.json: readers glob that
    tmp.write_text(body + "\n")
    os.replace(tmp, directory / f"{name}.json")


def stop(proc, sig):
    try:
        os.killpg(proc.pid, sig)
    except OSError:
        pass


def run(cmd, timeout):
    """(exit code, detail). The child leads its own process group so a timeout takes its children too."""
    env = {k: v for k, v in os.environ.items() if k != "TZ"}
    start = time.monotonic()
    try:
        proc = subprocess.Popen(cmd, env=env, start_new_session=True)
    except OSError as error:
        print(f"agent-job: cannot run {cmd[0]}: {error.strerror}", file=sys.stderr)
        return 127, "exit 127 in 0s"
    # launchd stops a job by signalling this wrapper; pass it on to the group.
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda number, _frame: stop(proc, number))
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop(proc, signal.SIGTERM)
        try:
            proc.wait(timeout=GRACE)
        except subprocess.TimeoutExpired:
            pass
        stop(proc, signal.SIGKILL)  # also reaps group members that outlived their leader
        proc.wait()
        return 124, f"timeout after {timeout}s"
    code = 128 - code if code < 0 else code
    return code, f"exit {code} in {int(time.monotonic() - start)}s"


def main(argv=None):
    try:
        name, expires, timeout, cmd = parse(sys.argv[1:] if argv is None else argv)
    except ValueError:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    code, detail = run(cmd, timeout)
    try:
        record(name, code == 0, expires, detail)
    except OSError as error:
        print(f"agent-job: outcome not recorded: {error.strerror}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
