#!/usr/bin/env python3
"""Exercise health snapshot ordering, failing probes, triage, diff, and the kill-free watch."""
import importlib.util
from pathlib import Path
import sys
import tempfile
import time

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("health", Path(__file__).with_name("health-snapshot.py"))
health = importlib.util.module_from_spec(spec)
spec.loader.exec_module(health)


def boom():
    raise TimeoutError("slow probe")


snap = health.snapshot({"zeta": lambda: 1, "alpha": boom, "mid": lambda: None})
assert list(snap["sections"]) == ["alpha", "mid", "zeta"] and snap["schema"] == 1
assert snap["sections"]["alpha"] is None

good = {"schema": 1, "sections": {"disk_free_percent": 40.0, "pressure": "ok", "uptime_days": 2.0}}
assert health.triage(good) == {"verdict": "ok", "findings": {}}
bad = {"schema": 1, "sections": {"disk_free_percent": 4.0, "pressure": "paging", "uptime_days": 30.0}}
assert health.triage(bad) == {"verdict": "attention", "findings": {
    "disk_free_percent": "attention", "pressure": "attention", "uptime_days": "attention"}}
assert health.triage(snap)["verdict"] == "failing"
assert health.diff(good, bad) == {"disk_free_percent": [40.0, 4.0], "pressure": ["ok", "paging"], "uptime_days": [2.0, 30.0]}

with tempfile.TemporaryDirectory() as tmp:
    state, posted, now = Path(tmp) / "state" / "watch.json", [], time.time()
    attention = {"verdict": "attention"}
    for step in range(5):
        health.watch(attention, state, now + step, notify=posted.append)
    assert len(posted) == 1, posted  # third run notifies, cooldown holds the rest
    assert health.watch({"verdict": "ok"}, state, now + 9, notify=posted.append) == 0
print("health snapshot, triage, diff, and watch cooldown fixtures passed")
