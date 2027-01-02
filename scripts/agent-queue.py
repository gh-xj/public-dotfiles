#!/usr/bin/env python3
"""Run a heavy command one at a time on this machine: agent-queue [--timeout S] -- cmd...

Waits on ~/.local/state/agent-<name>.lock (flock, so plain lockf users share it),
says who holds it, and gives up after --timeout instead of waiting for ever.
A command already inside the queue runs straight through, so nesting cannot deadlock.
"""
import argparse, fcntl, json, os, signal, subprocess, sys, time

p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
p.add_argument("--name", default="verify")
p.add_argument("--timeout", type=float, default=3600, help="seconds to wait for the lock")
p.add_argument("command", nargs="+")
a = p.parse_args()

held = os.environ.get("AGENT_QUEUE_HELD", "").split()
if a.name in held:
    os.execvp(a.command[0], a.command)

state = os.path.expanduser("~/.local/state")
os.makedirs(state, exist_ok=True)
base = f"{state}/agent-{a.name}"
lock = os.open(f"{base}.lock", os.O_RDWR | os.O_CREAT, 0o600)


def holder():
    try:
        with open(f"{base}.holder") as f:
            h = json.load(f)
        os.kill(h["pid"], 0)  # a stale file names nobody
        return f"pid {h['pid']} in {h['cwd']}, {int(time.time() - h['since'])}s so far"
    except (OSError, ValueError, KeyError):
        return "an unnamed holder"


def record(waited, ran, rc):
    """One line per run, to see where the waiting goes."""
    with open(f"{base}.log", "a") as f:
        f.write(json.dumps({"at": int(time.time()), "cwd": os.getcwd(), "waited_s": round(waited),
                            "ran_s": round(ran), "rc": rc}) + "\n")


def give_up(*_):
    record(time.monotonic() - start, 0, None)
    sys.exit(f"agent-queue: gave up after {a.timeout:g}s behind {holder()}; nothing ran")


start = time.monotonic()
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    if a.timeout <= 0:
        give_up()
    print(f"agent-queue: queued behind {holder()}", file=sys.stderr, flush=True)
    # A blocking wait, woken by the release: a polling waiter loses to lockf users for ever.
    signal.signal(signal.SIGALRM, give_up)
    signal.setitimer(signal.ITIMER_REAL, a.timeout)
    fcntl.flock(lock, fcntl.LOCK_EX)
    signal.setitimer(signal.ITIMER_REAL, 0)

with open(f"{base}.holder", "w") as f:
    json.dump({"pid": os.getpid(), "cwd": os.getcwd(), "since": time.time()}, f)
began = time.monotonic()
os.environ["AGENT_QUEUE_HELD"] = " ".join(held + [a.name])
child = subprocess.Popen(a.command)
for s in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(s, lambda n, _: child.send_signal(n))
signal.signal(signal.SIGINT, signal.SIG_IGN)  # the terminal sends it to the child too
rc = child.wait()
record(began - start, time.monotonic() - began, rc)
sys.exit(rc if rc >= 0 else 128 - rc)
