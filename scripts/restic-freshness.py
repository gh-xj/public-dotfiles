#!/usr/bin/env python3
"""Check-only restic backup freshness and repository health verifier.

Safety contract: this tool never runs backup, forget, prune, unlock, rebuild,
repair or any other mutating restic command. restic is only invoked through
run_restic(), which refuses every subcommand except ALLOWED. `tick` is active
(it runs `restic check` and a remote `df`) but read-only. Raw stderr is
redacted unless --show-stderr is given.

Commands: status (local state only), verify (validate config), tick (probe).
"""
import argparse
import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ALLOWED = ("snapshots", "check")
BASE_ENV = ("PATH", "HOME", "LANG", "TMPDIR")
DEFAULT_CONFIG = Path.home() / ".config/public-dotfiles/restic-freshness.json"
DEFAULT_STATE = Path.home() / ".local/state/public-dotfiles/restic-freshness.json"


def load_config(path):
    """Return (config, problems). Config keys: repository, env, max_age_hours,
    check_subset, remote_df {host, path, min_free_percent}, preflight [argv]."""
    try:
        cfg = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None, [{"type": "config", "detail": "config unreadable or not JSON"}]
    problems = []
    if not isinstance(cfg.get("repository"), str) or not cfg["repository"]:
        problems.append({"type": "config", "detail": "repository missing"})
    env = cfg.get("env", {})
    if not isinstance(env, dict) or not all(isinstance(v, str) for v in env.values()):
        problems.append({"type": "config", "detail": "env must map names to strings"})
    elif env.get("RESTIC_REPOSITORY", cfg.get("repository")) != cfg.get("repository"):
        problems.append({"type": "config", "detail": "RESTIC_REPOSITORY differs from repository"})
    if not isinstance(cfg.get("max_age_hours"), (int, float)) or cfg["max_age_hours"] <= 0:
        problems.append({"type": "config", "detail": "max_age_hours must be positive"})
    df = cfg.get("remote_df")
    if df is not None and not (isinstance(df, dict) and df.get("host") and df.get("path")
                               and 0 < df.get("min_free_percent", 0) < 100):
        problems.append({"type": "config", "detail": "remote_df needs host, path, min_free_percent"})
    pre = cfg.get("preflight")
    if pre is not None and not (isinstance(pre, list) and pre and all(isinstance(a, str) for a in pre)):
        problems.append({"type": "config", "detail": "preflight must be a non-empty argv list"})
    return cfg, problems


def clean_env(cfg):
    env = {k: os.environ[k] for k in BASE_ENV if k in os.environ}
    env.update(cfg.get("env", {}))
    env["RESTIC_REPOSITORY"] = cfg["repository"]
    return env


def run(argv, env, timeout):
    try:
        done = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return 127, "", ""
    return done.returncode, done.stdout, done.stderr


def run_restic(sub, args, cfg, timeout=3600):
    if sub not in ALLOWED:
        raise ValueError(f"refusing non-read-only restic subcommand: {sub}")
    return run(["restic", sub, *args], clean_env(cfg), timeout)


def freshness(stdout, now, max_age_hours):
    snaps = json.loads(stdout)
    if not snaps:
        return None, [{"type": "staleness", "detail": "no snapshots"}]
    newest = max(datetime.fromisoformat(s["time"].replace("Z", "+00:00")) for s in snaps)
    age = (now - newest).total_seconds() / 3600
    if age > max_age_hours:
        return age, [{"type": "staleness", "detail": f"newest snapshot {age:.1f}h old, limit {max_age_hours}h"}]
    return age, []


def capacity(stdout, min_free):
    fields = stdout.strip().splitlines()[-1].split()
    free = 100 - int(fields[4].rstrip("%"))
    if free < min_free:
        return free, [{"type": "capacity", "detail": f"{free}% free, minimum {min_free}%"}]
    return free, []


def tick(cfg, now, show_stderr=False):
    problems, info = [], {}

    def fail(kind, detail, stderr):
        problems.append({"type": kind, "detail": detail + (f": {stderr.strip()}" if show_stderr and stderr else "")})

    if cfg.get("preflight"):
        code, _, err = run(cfg["preflight"], clean_env(cfg), 60)
        if code:
            fail("credential", f"preflight exited {code}", err)
            return info, problems
    code, out, err = run_restic("snapshots", ["--json", "--no-lock"], cfg, 300)
    if code:
        fail("repository", f"restic snapshots exited {code}", err)
    else:
        try:
            info["newest_age_hours"], found = freshness(out, now, cfg["max_age_hours"])
            problems += found
        except (ValueError, KeyError, TypeError):
            fail("repository", "snapshots output unparsable", "")
    if cfg.get("check_subset"):
        code, _, err = run_restic("check", [f"--read-data-subset={cfg['check_subset']}"], cfg)
        info["data_check"] = "ok" if code == 0 else "failed"
        if code:
            fail("data-check", f"restic check exited {code}", err)
    df = cfg.get("remote_df")
    if df:
        code, out, err = run(["ssh", "-o", "BatchMode=yes", df["host"], "df", "-Pk", df["path"]],
                             clean_env(cfg), 60)
        try:
            if code:
                raise ValueError
            info["free_percent"], found = capacity(out, df["min_free_percent"])
            problems += found
        except (ValueError, IndexError):
            fail("capacity", f"remote df failed ({code})", err)
    return info, problems


def save_state(path, state):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    with open(path.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        tmp = path.with_suffix(".tmp")
        with open(tmp, "w") as handle:
            json.dump(state, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("status", "verify", "tick"))
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--show-stderr", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "status":
        try:
            report = json.loads(args.state.read_text())
        except (OSError, ValueError):
            report = {"verdict": "unknown", "problems": [{"type": "state", "detail": "no state recorded"}]}
    else:
        cfg, problems = load_config(args.config)
        info = {}
        if cfg and not problems and args.command == "tick":
            if not shutil.which("restic", path=clean_env(cfg).get("PATH")):
                problems = [{"type": "config", "detail": "restic not found"}]
            else:
                info, problems = tick(cfg, datetime.now(timezone.utc), args.show_stderr)
        report = {"verdict": "ok" if not problems else "attention", "problems": problems, **info}
        if args.command == "tick":
            report["checked_at"] = int(time.time())
            save_state(args.state, report)
    if args.json:
        print(json.dumps(report, sort_keys=True))
    else:
        print(report["verdict"], *(f"\n- {p['type']}: {p['detail']}" for p in report["problems"]), sep="")
    return 0 if report["verdict"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
