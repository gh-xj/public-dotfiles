#!/usr/bin/env python3
"""Exercise scripts/skill-sync.py on a fake package skill tree."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent.parent
tool = root / "scripts/skill-sync.py"


def run(*args):
    return subprocess.run([sys.executable, "-I", str(tool), *args], capture_output=True, text=True)


with tempfile.TemporaryDirectory(prefix="skill-sync-test-") as tmp:
    base = Path(tmp)
    pkg, local, shadow, state = base / "pkg", base / "local", base / "shadow", base / "state"
    (pkg / "alpha").mkdir(parents=True)
    (pkg / "alpha/SKILL.md").write_text("name: vendor-alpha\nbody v2\n")
    (pkg / "beta").mkdir()
    (pkg / "beta/SKILL.md").write_text("name: beta\n")
    (local / "alpha").mkdir(parents=True)
    (local / "alpha/SKILL.md").write_text("name: alpha\nbody v1\n")
    (local / "mine").mkdir()
    (local / "mine/SKILL.md").write_text("local-only\n")
    (shadow / "alpha").mkdir(parents=True)
    cli = {"name": "fake", "source_dir": str(pkg), "local_dir": str(local), "shadow_dirs": [str(shadow)],
           "tag": "v2", "skills": ["alpha", "beta", "mine"],
           "edits": [{"skill": "alpha", "file": "SKILL.md", "pattern": "^name: .*$", "replace": "name: alpha", "why": "stable id"}]}
    config = base / "config.json"

    def write(value):
        config.write_text(json.dumps({"clis": [value]}))

    write(cli)
    args = ["--config", str(config), "--state-dir", str(state)]
    result = run("status", *args)
    assert "alpha: no baseline" in result.stdout and "beta: not installed locally" in result.stdout, result.stdout
    assert "duplicate shadow copy" in result.stdout
    dry = run("sync", *args)
    assert dry.returncode == 0 and "dry run" in dry.stdout and "alpha: 1 file(s) differ" in dry.stdout, dry.stderr + dry.stdout
    assert "body v1" in (local / "alpha/SKILL.md").read_text() and not state.exists()
    applied = run("sync", "--apply", *args)
    assert applied.returncode == 0, applied.stderr
    assert (local / "alpha/SKILL.md").read_text() == "name: alpha\nbody v2\n"  # edit applied
    assert not (local / "beta").exists()  # only already-installed skills sync
    assert (local / "mine/SKILL.md").read_text() == "local-only\n"  # local-only skill survives
    assert json.loads((state / "fake.json").read_text())["tag"] == "v2"
    assert "alpha: clean" in run("status", *args).stdout
    (local / "alpha/SKILL.md").write_text("hand edit\n")
    assert "modified since baseline" in run("status", *args).stdout
    refused = run("sync", "--apply", *args)
    assert refused.returncode != 0 and "--force" in refused.stderr
    assert run("sync", "--apply", "--force", *args).returncode == 0
    # An edit without a why is rejected, and so is an edit that matches nothing.
    write({**cli, "edits": [{**cli["edits"][0], "why": " "}]})
    bad = run("status", *args)
    assert bad.returncode != 0 and "why" in bad.stderr
    write({**cli, "edits": [{**cli["edits"][0], "pattern": "^nomatch$"}]})
    bad = run("sync", *args)
    assert bad.returncode != 0 and "matched nothing" in bad.stderr
print("skill-sync: dry run, apply baseline, local-only survival, why and no-match rejection passed")
