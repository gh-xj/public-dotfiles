#!/usr/bin/env python3
"""Fixtures for agent-queue, in a throwaway HOME."""
import json, os, subprocess, sys, tempfile, time

Q = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent-queue.py")
with tempfile.TemporaryDirectory() as home:
    env = {k: v for k, v in os.environ.items() if k != "AGENT_QUEUE_HELD"} | {"HOME": home}

    def q(*args):
        return subprocess.run([sys.executable, Q, *args], env=env, capture_output=True, text=True, timeout=30)

    assert q("--", "sh", "-c", "exit 7").returncode == 7, "exit code must pass through"
    nested = q("--", sys.executable, Q, "--timeout", "0", "--", "echo", "inner")
    assert nested.returncode == 0 and nested.stdout == "inner\n", nested
    first = subprocess.Popen([sys.executable, Q, "--", "sh", "-c", "touch started; sleep 3"], env=env, cwd=home)
    while not os.path.exists(f"{home}/started"):
        time.sleep(0.05)
    late = q("--timeout", "0", "--", "touch", f"{home}/ran")
    assert late.returncode == 1 and "gave up" in late.stderr and not os.path.exists(f"{home}/ran"), late
    timed = q("--timeout", "0.3", "--", "touch", f"{home}/ran")
    assert "gave up" in timed.stderr and not os.path.exists(f"{home}/ran"), timed
    waited = q("--", "echo", "after")
    assert waited.stdout == "after\n" and f"queued behind pid {first.pid} in " in waited.stderr, waited
    assert first.wait() == 0 and "queued" not in q("--", "true").stderr
    with open(f"{home}/.local/state/agent-verify.log") as f:
        rows = [json.loads(line) for line in f]
    assert rows[0]["rc"] == 7 and [r["rc"] for r in rows].count(None) == 2, rows  # None: gave up
    assert max(r["waited_s"] for r in rows) >= 1, rows
print("agent-queue fixtures passed")
