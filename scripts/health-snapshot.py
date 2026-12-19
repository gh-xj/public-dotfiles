#!/usr/bin/env python3
"""Diffable workstation health snapshot with triage and an opt-in, kill-free watch.

Collected: schema version, uptime days, load average, free percent of the home
volume, and the workstation-pressure verdict. Excluded: argv, environment
values, process names, listening ports, socket paths, addresses. Every probe has
a timeout and stdin from /dev/null. Nothing here ever terminates a process.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCHEMA = 1
STATE = Path.home() / ".local/state/public-dotfiles/health-watch.json"


def probe_pressure():
    out = subprocess.run(["workstation-pressure", "--sample", "0"], stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, timeout=8).stdout
    return json.loads(out)["verdict"]


def probe_uptime_days():
    out = subprocess.run(["/usr/sbin/sysctl", "-n", "kern.boottime"], stdin=subprocess.DEVNULL,
                         capture_output=True, text=True, timeout=4, check=True).stdout
    return round((time.time() - int(out.split("sec =")[1].split(",")[0])) / 86400, 1)


def probe_disk_free_percent():
    usage = shutil.disk_usage(Path.home())
    return round(100 * usage.free / usage.total, 1)


PROBES = {"disk_free_percent": probe_disk_free_percent, "load_1m": lambda: round(os.getloadavg()[0], 2),
          "pressure": probe_pressure, "uptime_days": probe_uptime_days}


def snapshot(probes=None):
    """Sorted sections; a probe that fails or times out becomes null instead of aborting."""
    sections = {}
    for name, probe in sorted((probes or PROBES).items()):
        try:
            sections[name] = probe()
        except Exception:
            sections[name] = None
    return {"schema": SCHEMA, "sections": sections}


def triage(snap, disk_floor=10, uptime_days=14):
    """Classify findings as attention or failing; verdict is the worst of them."""
    s = snap["sections"]
    findings = {}
    for name, value in s.items():
        if value is None:
            findings[name] = "failing"
    if s.get("pressure") in ("high", "paging"):
        findings["pressure"] = "attention"
    if s.get("pressure") == "unreadable":
        findings["pressure"] = "failing"
    if isinstance(s.get("disk_free_percent"), (int, float)) and s["disk_free_percent"] < disk_floor:
        findings["disk_free_percent"] = "attention"
    if isinstance(s.get("uptime_days"), (int, float)) and s["uptime_days"] >= uptime_days:
        findings["uptime_days"] = "attention"
    verdict = "failing" if "failing" in findings.values() else "attention" if findings else "ok"
    return {"verdict": verdict, "findings": dict(sorted(findings.items()))}


def diff(old, new):
    keys = sorted(set(old["sections"]) | set(new["sections"]))
    return {k: [old["sections"].get(k), new["sections"].get(k)] for k in keys if old["sections"].get(k) != new["sections"].get(k)}


def watch(result, state_path, now, cooldown_hours=24, threshold=3, notify=None):
    """Notify after `threshold` consecutive non-ok runs, then at most once per cooldown."""
    try:
        state = json.loads(state_path.read_text())
    except (OSError, ValueError):
        state = {}
    streak = state.get("streak", 0) + 1 if result["verdict"] != "ok" else 0
    notified = state.get("notified_at", -float("inf"))
    if streak >= threshold and not now - notified < cooldown_hours * 3600 and notify:
        notify(f"workstation health: {result['verdict']}")
        notified = now
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=state_path.parent, delete=False) as handle:
        json.dump({"streak": streak, "notified_at": notified}, handle)
    os.replace(handle.name, state_path)
    return streak


def osascript(message):
    subprocess.run(["/usr/bin/osascript", "-e", f'display notification "{message}" with title "workstation health"'],
                   stdin=subprocess.DEVNULL, capture_output=True, timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--diff", metavar="OLD_SNAPSHOT", help="compare with a saved --json snapshot")
    parser.add_argument("--watch", action="store_true", help="opt in: count consecutive non-ok runs and notify")
    parser.add_argument("--cooldown-hours", type=float, default=24)
    args = parser.parse_args()
    snap = snapshot()
    result = {**snap, "triage": triage(snap)}
    if args.diff:
        result["changed"] = diff(json.loads(Path(args.diff).read_text()), snap)
    if args.watch:
        watch(result["triage"], STATE, time.time(), args.cooldown_hours, notify=osascript)
    print(json.dumps(result, sort_keys=True) if args.json else f"{result['triage']['verdict']}: "
          + (", ".join(f"{k} {v}" for k, v in result["triage"]["findings"].items()) or "no findings"))
    return int(result["triage"]["verdict"] != "ok")


if __name__ == "__main__":
    sys.exit(main())
