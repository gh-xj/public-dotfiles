#!/usr/bin/env python3
"""Report whether resident tasks are still writing their heartbeat.

Usage: heartbeat-monitor.py [--dir DIR] [--stale SECS] [--json] [TASK...]
       heartbeat-monitor.py --self-test

Contract: a resident daemon that cannot run under `agent-job` writes
DIR/<task>/heartbeat.json atomically, DIR defaulting to ~/.local/state:
  {"at": <epoch>, "ok": true, "interval_secs": 60, "note": "free text"}
Verdicts: FRESH (ok and age <= threshold), STALE (age > threshold), BAD (ok is
not true). The threshold is 3 x interval_secs, 7200 s without a usable
interval, or --stale. A missing or invalid file is reported as MISSING or
INVALID. Scheduled jobs should use `agent-job` records instead.
Exit codes: 0 all healthy, 1 any STALE or BAD, 2 any MISSING or INVALID (or no
task found). The monitor only reads files; it notifies nobody.
"""
import json
from pathlib import Path
import sys
import tempfile
import time

FALLBACK = 7200


def verdict(path, now, stale=None):
    try:
        record = json.loads(path.read_text())
        at, interval = record["at"], record.get("interval_secs")
        if isinstance(at, bool) or not isinstance(at, (int, float)) or not isinstance(record, dict):
            raise ValueError
    except FileNotFoundError:
        return "MISSING", None
    except (OSError, ValueError, KeyError, TypeError):
        return "INVALID", None
    usable = isinstance(interval, int) and not isinstance(interval, bool) and interval > 0
    limit = stale if stale is not None else 3 * interval if usable else FALLBACK
    age = int(now - at)
    state = "BAD" if record.get("ok") is not True else "STALE" if age > limit else "FRESH"
    return state, {"age_secs": age, "threshold_secs": limit, "note": str(record.get("note", ""))[:200]}


def run(directory, tasks, now, stale=None):
    names = tasks or sorted(p.parent.name for p in directory.glob("*/heartbeat.json"))
    return {name: dict(zip(("state", "detail"), verdict(directory / name / "heartbeat.json", now, stale))) for name in names}


def exit_code(results):
    states = {item["state"] for item in results.values()}
    return 2 if not states or states & {"MISSING", "INVALID"} else 1 if states & {"STALE", "BAD"} else 0


def self_test():
    with tempfile.TemporaryDirectory(prefix="heartbeat-") as tmp:
        root = Path(tmp)
        bodies = {"fresh": {"at": 900, "ok": True, "interval_secs": 100}, "edge": {"at": 700, "ok": True, "interval_secs": 100},
                  "late": {"at": 699, "ok": True, "interval_secs": 100}, "bad": {"at": 1000, "ok": False},
                  "nointerval": {"at": 1000 - FALLBACK, "ok": True}, "nointerval-late": {"at": 999 - FALLBACK, "ok": True}}
        for name, body in bodies.items():
            (root / name).mkdir()
            (root / name / "heartbeat.json").write_text(json.dumps(body))
        (root / "junk").mkdir()
        (root / "junk" / "heartbeat.json").write_text("{")
        expected = {"fresh": "FRESH", "edge": "FRESH", "late": "STALE", "bad": "BAD", "nointerval": "FRESH",
                    "nointerval-late": "STALE", "junk": "INVALID", "absent": "MISSING"}
        got = {name: item["state"] for name, item in run(root, [*expected], 1000).items()}
        assert got == expected, got
        assert run(root, ["late"], 1000, stale=400)["late"]["state"] == "FRESH"
        for names, code in ((["fresh", "edge"], 0), (["fresh", "late"], 1), (["bad"], 1), (["fresh", "junk"], 2),
                            (["late", "absent"], 2), ([], 2)):
            assert exit_code(run(root, names, 1000)) == code, names
        assert exit_code(run(root / "none", [], 1000)) == 2
    print("heartbeat-monitor self-test passed")


def main(argv):
    directory, stale, as_json, tasks = Path.home() / ".local/state", None, False, []
    try:
        while argv:
            word = argv.pop(0)
            if word == "--self-test":
                return self_test() or 0
            if word == "--dir":
                directory = Path(argv.pop(0))
            elif word == "--stale":
                stale = int(argv.pop(0))
            elif word == "--json":
                as_json = True
            elif word.startswith("-"):
                raise ValueError(word)
            else:
                tasks.append(word)
        if stale is not None and stale <= 0 or any("/" in task for task in tasks):
            raise ValueError("argument")
    except (IndexError, ValueError):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    results = run(directory, tasks, time.time(), stale)
    if as_json:
        print(json.dumps(results, sort_keys=True))
    for name, item in results.items():
        if not as_json:
            extra = item.get("detail") or {}
            print(f"{item['state']:<7} {name}" + (f" age={extra['age_secs']}s limit={extra['threshold_secs']}s" if extra else ""))
    if not results:
        print("no heartbeat files found", file=sys.stderr)
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
