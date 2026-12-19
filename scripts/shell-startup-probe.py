#!/usr/bin/env python3
"""Manual zsh startup profiler: per-segment timings, a per-machine baseline and a verdict.

capture   run N isolated login+interactive shells and append the timings to samples.jsonl
summary   median/min/max per segment over the stored samples
baseline  `save` stores the current medians; `check` classifies the stored samples against them

Each sample starts zsh with a temporary HOME, ZDOTDIR and XDG_* directories. Probe
files in that ZDOTDIR timestamp the start and end of .zshenv, .zprofile and .zshrc
(sourcing the configuration under --source) and the first prompt. Only timings and
load averages are stored, never environment values. State lives in
$SHELL_STARTUP_PROBE_STATE or $XDG_STATE_HOME/shell-startup-probe and is the only
thing written outside the temporary directory.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

SEGMENTS = ("env", "profile", "rc", "prompt")
MARKERS = {"env": ("zshenv_start", "zshenv_end"), "profile": ("zprofile_start", "zprofile_end"),
           "rc": ("zshrc_start", "zshrc_end"), "prompt": ("zshrc_end", "prompt")}
SAMPLE_CAP = 720
PROBE = '''zmodload zsh/datetime
print -r -- "{name}_start $EPOCHREALTIME" >> "$PROBE_LOG"
[[ -r "$PROBE_SOURCE/.{name}" ]] && source "$PROBE_SOURCE/.{name}"
print -r -- "{name}_end $EPOCHREALTIME" >> "$PROBE_LOG"
'''
PROMPT_HOOK = '''__probe_prompt() { print -r -- "prompt $EPOCHREALTIME" >> "$PROBE_LOG"; exit 0 }
precmd_functions+=(__probe_prompt)
'''


def state_dir():
    explicit = os.environ.get("SHELL_STARTUP_PROBE_STATE")
    if explicit:
        return Path(explicit)
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return Path(base) / "shell-startup-probe"


def load_average():
    fake = os.environ.get("PROBE_FAKE_LOAD")  # test hook: pretend the machine is this busy
    return float(fake) if fake else os.getloadavg()[0]


def read_markers(path):
    marks = {}
    try:
        for line in Path(path).read_text().splitlines():
            name, _, value = line.partition(" ")
            marks.setdefault(name, float(value))
    except (OSError, ValueError):
        pass
    return marks


def segments_from(marks):
    out = {}
    for name, (start, end) in MARKERS.items():
        out[name] = round((marks[end] - marks[start]) * 1000, 2) if start in marks and end in marks else None
    return out


def run_sample(shell, source, keep_home, timeout):
    with tempfile.TemporaryDirectory(prefix="startup-probe-") as tmp:
        root = Path(tmp)
        zdot = root / "zdotdir"
        zdot.mkdir()
        for name in ("zshenv", "zprofile", "zshrc"):
            body = PROBE.format(name=name) + (PROMPT_HOOK if name == "zshrc" else "")
            (zdot / f".{name}").write_text(body)
        log = root / "markers"
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "TERM": "xterm-256color", "ZDOTDIR": str(zdot),
               "PROBE_LOG": str(log), "PROBE_SOURCE": str(source)}
        env["HOME"] = os.path.expanduser("~") if keep_home else str(root / "home")
        for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                         ("XDG_STATE_HOME", "state"), ("XDG_CACHE_HOME", "cache")):
            env[var] = str(root / sub)
        Path(env["HOME"]).mkdir(parents=True, exist_ok=True)
        before = load_average()
        try:
            subprocess.run([shell, "-l", "-i"], env=env, cwd=root, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
        except subprocess.TimeoutExpired:
            pass
        after = load_average()
        marks = read_markers(log)
    parts = segments_from(marks)
    complete = all(value is not None for value in parts.values())
    total = round(sum(parts.values()), 2) if complete else None
    return {"time": int(time.time()), "load_before": round(before, 2), "load_after": round(after, 2),
            "segments": parts, "total_ms": total, "complete": complete}


def update_samples(directory, new):
    """Append under a lock and keep the newest SAMPLE_CAP records, replacing the file atomically."""
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory / "lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = load_samples(directory) + new
        records = records[-SAMPLE_CAP:]
        tmp = directory / "samples.jsonl.tmp"
        tmp.write_text("".join(json.dumps(record) + "\n" for record in records))
        os.replace(tmp, directory / "samples.jsonl")


def load_samples(directory):
    records = []
    try:
        for line in (directory / "samples.jsonl").read_text().splitlines():
            try:
                records.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return records


def medians(records):
    done = [r for r in records if r.get("complete")]
    out = {}
    for name in SEGMENTS:
        values = [r["segments"][name] for r in done]
        out[name] = {"median": statistics.median(values), "min": min(values), "max": max(values)} if values else None
    totals = [r["total_ms"] for r in done]
    out["total"] = {"median": statistics.median(totals), "min": min(totals), "max": max(totals)} if totals else None
    return out


def classify(records, baseline, max_load, threshold_pct):
    """incomplete > load-confounded > baseline-unset > regression > within-baseline."""
    if not records or not all(r.get("complete") for r in records):
        return "incomplete"
    if any(max(r["load_before"], r["load_after"]) > max_load for r in records):
        return "load-confounded"
    if not baseline:
        return "baseline-unset"
    current = medians(records)["total"]["median"]
    return "regression" if current > baseline["total"]["median"] * (1 + threshold_pct / 100) else "within-baseline"


def load_baseline(directory):
    try:
        return json.loads((directory / "baseline.json").read_text())
    except (OSError, ValueError):
        return None


def print_summary(records):
    stats = medians(records)
    print(f"samples: {len(records)} ({sum(1 for r in records if r.get('complete'))} complete)")
    for name in (*SEGMENTS, "total"):
        entry = stats[name]
        if entry:
            print(f"{name:8} median {entry['median']:8.1f} ms  min {entry['min']:8.1f}  max {entry['max']:8.1f}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-load", type=float, default=4.0, help="1-minute load above which a run is confounded")
    parser.add_argument("--threshold", type=float, default=25.0, help="percent over baseline that counts as a regression")
    sub = parser.add_subparsers(dest="command", required=True)
    cap = sub.add_parser("capture")
    cap.add_argument("-n", "--samples", type=int, default=5)
    cap.add_argument("--shell", default=shutil.which("zsh") or "zsh")
    cap.add_argument("--source", type=Path, default=Path(os.environ.get("ZDOTDIR") or os.path.expanduser("~")),
                     help="directory holding the .zshenv/.zprofile/.zshrc to measure")
    cap.add_argument("--keep-home", action="store_true", help="give the shell the real HOME (XDG_* stay temporary)")
    cap.add_argument("--timeout", type=float, default=30.0)
    summ = sub.add_parser("summary")
    summ.add_argument("--last", type=int, default=20)
    base = sub.add_parser("baseline")
    base.add_argument("action", choices=("save", "check"))
    base.add_argument("--last", type=int, default=5)
    args = parser.parse_args(argv)
    directory = state_dir()

    if args.command == "capture":
        new = [run_sample(args.shell, args.source, args.keep_home, args.timeout) for _ in range(max(1, args.samples))]
        update_samples(directory, new)
        print_summary(new)
        print("verdict:", classify(new, load_baseline(directory), args.max_load, args.threshold))
    elif args.command == "summary":
        print_summary(load_samples(directory)[-args.last:])
    else:
        recent = load_samples(directory)[-args.last:]
        if args.action == "save":
            if not recent or not all(r.get("complete") for r in recent):
                print("refusing to save a baseline from incomplete samples", file=sys.stderr)
                return 1
            tmp = directory / "baseline.json.tmp"
            tmp.write_text(json.dumps(medians(recent), indent=2) + "\n")
            os.replace(tmp, directory / "baseline.json")
            print("baseline saved")
        else:
            print("verdict:", classify(recent, load_baseline(directory), args.max_load, args.threshold))
    return 0


if __name__ == "__main__":
    sys.exit(main())
