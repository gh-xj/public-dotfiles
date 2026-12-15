#!/usr/bin/env python3
"""Read macOS memory pressure and distinguish sustained swap use from paging."""
import argparse
import json
import math
import re
import subprocess
import time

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", type=float, default=10, metavar="SECONDS", help="zero skips paging-rate sampling")
    parser.add_argument("--swap-ram-percent", type=float, default=25)
    parser.add_argument("--swapin-threshold", type=float, default=1000, help="pages per ten seconds")
    parser.add_argument("--uptime-days", type=float, default=14)
    parser.add_argument("--text", action="store_true")
    args = parser.parse_args()
    values = (args.sample, args.swap_ram_percent, args.swapin_threshold, args.uptime_days)
    if any(not math.isfinite(value) or value < 0 for value in values) or not args.swap_ram_percent or not args.swapin_threshold:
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
    return int(verdict != "ok")


if __name__ == "__main__":
    raise SystemExit(main())
