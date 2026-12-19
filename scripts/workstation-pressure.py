#!/usr/bin/env python3
"""Read macOS memory pressure and distinguish sustained swap use from paging."""
import argparse
import json
import math
import os
import re
import subprocess
import tempfile
import time
from pathlib import Path

PAGE_COUNTERS = ("Swapins", "Swapouts", "Compressions", "Decompressions")
GIB = 1024 ** 3
SYSCTL = "/usr/sbin/sysctl"
VM_STAT = "/usr/bin/vm_stat"


def read(*args):
    return subprocess.check_output(args, text=True, timeout=4)


def parse_snapshot(output, now):
    memory, swap, boot, load = output.splitlines()
    ram = int(memory)
    boot_seconds = int(re.search(r"\bsec\s*=\s*(\d+)", boot)[1])
    load_averages = [float(value) for value in load.strip("{} ").split()]
    if ram <= 0 or len(load_averages) != 3:
        raise ValueError("invalid memory or load value")

    def gib(field):
        value, unit = re.search(rf"\b{field}\s*=\s*(\d+(?:\.\d+)?)\s*([KMG])\b", swap).groups()
        return float(value) / {"K": 1024 ** 2, "M": 1024, "G": 1}[unit]

    return {"ram_gib": ram / GIB, "swap_used_gib": gib("used"), "swap_total_gib": gib("total"),
            "uptime_days": max(0, now - boot_seconds) / 86400, "load": load_averages}


def counters(output):
    return {label: int(value) for label, value in re.findall(r"^([A-Za-z]+):\s*(\d+)\.?$", output, re.M)}


def sample_paging(seconds):
    first = counters(read(VM_STAT))
    start = time.monotonic()
    time.sleep(seconds)
    second = counters(read(VM_STAT))
    elapsed = time.monotonic() - start
    deltas = {label.lower(): second[label] - first[label] for label in PAGE_COUNTERS}
    if elapsed <= 0 or any(value < 0 for value in deltas.values()):
        raise ValueError("paging counters reset during the sample")
    return {"seconds": elapsed, **deltas}


def classify(report, sample, swap_percent, swapin_threshold, uptime_days):
    ratio = 100 * report["swap_used_gib"] / report["ram_gib"]
    reasons = ["swap-threshold"] if ratio >= swap_percent else []
    if sample and (sample["swapouts"] > 0 or sample["swapins"] * 10 >= swapin_threshold * sample["seconds"]):
        return "paging", [*reasons, "paging-rate"]
    if reasons:
        if report["uptime_days"] >= uptime_days:
            reasons.append("review-planned-reboot")
        return "high", reasons
    return "ok", []


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as handle:
        json.dump(value, handle)
    os.replace(handle.name, path)


def notify(report, cooldown_hours, interval, state_dir, now):
    """Post at most one notification per cooldown and write the job record doctor reads."""
    state = state_dir / "pressure.json"
    try:
        last = json.loads(state.read_text()).get("notified_at", -math.inf)
    except (OSError, ValueError, AttributeError):
        last = -math.inf
    detail = "ok"
    if report["verdict"] != "ok" and not now - last < cooldown_hours * 3600:
        message = f"{report['verdict']}: {report['swap_used_gib']:.1f} GiB swap on {report['ram_gib']:.0f} GiB RAM"
        try:
            subprocess.run(["/usr/bin/osascript", "-e", f'display notification "{message}" with title "workstation pressure"'],
                           check=True, capture_output=True, timeout=10)
            write_json(state, {"notified_at": now})
        except (OSError, subprocess.SubprocessError):
            detail = "notification-failed"
    # ok means the probe ran; silence past three intervals is what doctor reports.
    write_json(state_dir / "jobs" / "workstation-pressure.json",
               {"ok": True, "at": int(now), "expires": int(now + 3 * interval), "detail": detail})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=float, default=10, metavar="SECONDS", help="zero skips paging-rate sampling")
    parser.add_argument("--swap-ram-percent", type=float, default=25)
    parser.add_argument("--swapin-threshold", type=float, default=1000, help="pages per ten seconds")
    parser.add_argument("--uptime-days", type=float, default=14)
    parser.add_argument("--notify", action="store_true", help="notify when not ok and record the job outcome")
    parser.add_argument("--cooldown-hours", type=float, default=24)
    parser.add_argument("--interval", type=float, default=3600, help="seconds between scheduled runs")
    parser.add_argument("--text", action="store_true")
    args = parser.parse_args()
    values = (args.sample, args.swap_ram_percent, args.swapin_threshold, args.uptime_days, args.cooldown_hours, args.interval)
    if any(not math.isfinite(value) or value < 0 for value in values) or not args.swap_ram_percent or not args.swapin_threshold or not args.interval:
        parser.error("sample and uptime must be nonnegative, and thresholds must be positive")

    try:
        report = parse_snapshot(read(SYSCTL, "-n", "hw.memsize", "vm.swapusage", "kern.boottime", "vm.loadavg"), time.time())
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError, TypeError):
        print("unreadable memory snapshot" if args.text else json.dumps({"verdict": "unreadable"}))
        return 2
    sample, sample_error = None, None
    if args.sample:
        try:
            sample = sample_paging(args.sample)
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            sample_error = "paging-sample-unavailable"
    verdict, reasons = classify(report, sample, args.swap_ram_percent, args.swapin_threshold, args.uptime_days)
    report.update(verdict=verdict, reasons=reasons, sample=sample, sample_error=sample_error)
    if args.text:
        print(f"{verdict}: {report['swap_used_gib']:.2f} GiB swap on {report['ram_gib']:.0f} GiB RAM"
              + (f", {sample['swapins']} swap-ins and {sample['swapouts']} swap-outs over {sample['seconds']:.1f}s" if sample
                 else ", paging rate unavailable" if sample_error else ""))
    else:
        print(json.dumps(report))
    if args.notify:
        notify(report, args.cooldown_hours, args.interval, Path.home() / ".local/state/public-dotfiles", time.time())
    return int(verdict != "ok")


if __name__ == "__main__":
    raise SystemExit(main())
