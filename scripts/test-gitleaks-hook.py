#!/usr/bin/env python3
"""Prove the pre-commit hook fails closed without gitleaks, using a fake binary."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
hook = root / ".githooks/pre-commit"
check = root / "scripts/check.sh"
assert "[extend]" in (root / ".gitleaks.toml").read_text()
with tempfile.TemporaryDirectory(prefix="hook-") as tmp:
    base = Path(tmp)
    # Hermetic: no real HOME/XDG state is reachable from the child processes.
    env = {k: str(base / k.lower()) for k in (
        "HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR", "TMPDIR")}
    state = list(env.values())
    for v in state:
        Path(v).mkdir()
    bin_dir = base / "bin"
    bin_dir.mkdir()
    for tool in ("bash", "dirname"):
        found = subprocess.run(["bash", "-c", f"command -v {tool}"], capture_output=True, text=True).stdout.strip()
        (bin_dir / tool).symlink_to(found)

    def run(argv, path):
        return subprocess.run(argv, env=dict(env, PATH=str(path)), capture_output=True, text=True, cwd=root)

    # Missing gitleaks: hook fails closed.
    result = run(["bash", hook], bin_dir)
    assert result.returncode == 1 and "gitleaks is required" in result.stderr, result.stderr
    # Preflight reports the first-class missing tool and exits non-zero.
    result = run(["bash", check], bin_dir)
    assert result.returncode == 1 and "missing required tool: gitleaks" in result.stderr, result.stderr
    # Present gitleaks: hook propagates its exit code and passes expected args.
    fake = bin_dir / "gitleaks"
    log = base / "args"
    fake.write_text(f'#!/bin/sh\necho "$@" > {log}\nexit "${{FAKE_EXIT:-0}}"\n')
    fake.chmod(0o755)
    assert run(["bash", hook], bin_dir).returncode == 0
    assert "protect --staged" in log.read_text()
    assert subprocess.run(["bash", hook], env=dict(env, PATH=str(bin_dir), FAKE_EXIT="1")).returncode == 1
    # Real user state dirs were never touched.
    assert all(not any(Path(v).iterdir()) for v in state)
print("gitleaks hook ok")
