#!/usr/bin/env python3
"""Exercise the public scan on a disposable Git checkout."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("public_control", root / "scripts/public-control.py")
control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(control)
with tempfile.TemporaryDirectory(prefix="public-gate-") as tmp:
    base = Path(tmp)
    checkout = base / "checkout"
    checkout.mkdir()
    env = dict(os.environ)
    env.pop("PUBLIC_DENYLIST_FILE", None)

    def run(*argv, **overrides):
        return subprocess.run(argv, cwd=checkout, env=dict(env, **overrides), capture_output=True, text=True)

    assert run("git", "init", "-q").returncode == 0
    (checkout / ".gitignore").write_text("ignored/\n")
    (checkout / "ignored").mkdir()
    secret = "ghp_" + "aZ12bY34cX56dW78eV90fU21gT43hS65iR87"
    (checkout / "ignored/key").write_text(secret)
    external = base / "outside"
    external.write_text(secret)
    (checkout / "external-link").symlink_to(external)
    scanner = root / "scripts/verify-public-tree.py"
    assert run(sys.executable, scanner).returncode == 0
    key = checkout / "untracked-key"
    key.write_text(secret)
    result = run(sys.executable, scanner)
    assert result.returncode == 1 and "leaks found" in result.stderr, result.stderr
    assert secret not in result.stdout + result.stderr
    key.unlink()

    (checkout / "scripts").mkdir()
    deny = checkout / "scripts/verify-denylist.sh"
    shutil.copyfile(root / "scripts/verify-denylist.sh", deny)
    assert run("bash", deny, PUBLIC_DENYLIST_FILE=str(base / "missing")).returncode == 1
    assert "denylist skipped" in run("bash", deny).stderr
    pattern = base / "patterns"
    pattern.write_text("# no active patterns\n")
    assert run("bash", deny, PUBLIC_DENYLIST_FILE=str(pattern)).returncode == 1
    pattern.write_text("forbidden-fixture-identifier\n")
    (checkout / ".bashrc").write_text(pattern.read_text())
    result = run("bash", deny, PUBLIC_DENYLIST_FILE=str(pattern))
    assert result.returncode == 1 and ".bashrc" in result.stderr
    assert pattern.read_text().strip() not in result.stderr

    (checkout / "docs").mkdir()
    (checkout / "docs/new.md").write_text("one untracked line\n")
    shutil.copyfile(root / "Taskfile.yml", checkout / "Taskfile.yml")
    budget = json.loads((root / "harness-budget.json").read_text())
    budget.update(docs_files=0, docs_loc=0)
    (checkout / "harness-budget.json").write_text(json.dumps(budget))
    result = run(sys.executable, root / "scripts/check-harness-budget.py")
    assert result.returncode == 1 and "docs_loc=1 > 0" in result.stdout, result.stdout

    (checkout / ".zshrc").write_text("old\n")
    assert run("git", "add", "--", ".zshrc").returncode == 0
    (checkout / ".zshrc").write_text("new\n")
    drift = control.Control(checkout, base / "home").public_checkout()
    assert drift["state"] == "drift" and drift["changed"] == [".zshrc"] and drift["untracked"] == [".bashrc"]
print("worktree secret scan, untracked budget and installer drift fixtures passed")
