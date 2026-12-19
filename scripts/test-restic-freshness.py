#!/usr/bin/env python3
"""Exercise the restic verifier with a fake restic and fake ssh; nothing real is touched."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.dont_write_bytecode = True
script = Path(__file__).with_name("restic-freshness.py")
spec = importlib.util.spec_from_file_location("restic_freshness", script)
rf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rf)

assert rf.ALLOWED == ("snapshots", "check")
try:
    rf.run_restic("forget", [], {"repository": "x"})
except ValueError:
    pass
else:
    raise AssertionError("mutating subcommand was not refused")

with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    log = tmp / "calls.log"
    snap_time = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    (bin_dir / "restic").write_text(f"""#!/bin/sh
echo "$1" >> {log}
echo "SECRET-STDERR repo=$RESTIC_REPOSITORY leak=$LEAKED" >&2
[ -n "$FAKE_RESTIC_FAIL" ] && [ "$1" = "$FAKE_RESTIC_FAIL" ] && exit 3
[ "$1" = snapshots ] && echo '[{{"time": "{snap_time}"}}]'
exit 0
""")
    (bin_dir / "ssh").write_text("""#!/bin/sh
echo "Filesystem 1024-blocks Used Available Capacity Mounted"
echo "/dev/x 1000 ${FAKE_USED:-300} 700 ${FAKE_USED:-30}% /srv"
""")
    for name in ("restic", "ssh"):
        (bin_dir / name).chmod(0o755)
    config = {"repository": "sftp:backup.example.test:/repo", "max_age_hours": 26, "check_subset": "1/10",
              "remote_df": {"host": "backup.example.test", "path": "/srv", "min_free_percent": 20},
              "env": {"RESTIC_PASSWORD_FILE": "/nonexistent/pw"}}
    cfg_path, state = tmp / "cfg.json", tmp / "state" / "state.json"

    def invoke(*extra, env=None, cfg=config):
        # Fake-binary knobs go through the config env: the parent env is allowlisted away.
        cfg_path.write_text(json.dumps({**cfg, "env": {**cfg["env"], **(env or {})}}))
        full = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp), "LEAKED": "from-parent"}
        done = subprocess.run([sys.executable, "-B", str(script), *extra, "--config", str(cfg_path),
                               "--state", str(state), "--json"], env=full, capture_output=True, text=True)
        return done.returncode, json.loads(done.stdout), done

    code, report, _ = invoke("verify")
    assert code == 0 and report["verdict"] == "ok" and not log.exists()
    code, report, _ = invoke("verify", cfg={**config, "max_age_hours": 0, "env": {"RESTIC_REPOSITORY": "other"}})
    assert code == 1 and [p["type"] for p in report["problems"]] == ["config", "config"]
    code, report, _ = invoke("status")
    assert report["verdict"] == "unknown"

    code, report, done = invoke("tick")
    assert code == 0 and report["verdict"] == "ok" and report["free_percent"] == 70, report
    assert log.read_text().split() == ["snapshots", "check"]
    assert "SECRET-STDERR" not in done.stdout and "from-parent" not in done.stdout
    assert oct(state.parent.stat().st_mode & 0o777) == "0o700"
    assert invoke("status")[1]["verdict"] == "ok"

    code, report, _ = invoke("tick", env={"FAKE_RESTIC_FAIL": "check"})
    assert code == 1 and report["problems"][0]["type"] == "data-check"
    assert "SECRET-STDERR" not in json.dumps(report)
    code, report, _ = invoke("tick", "--show-stderr", env={"FAKE_RESTIC_FAIL": "check"})
    assert "SECRET-STDERR" in report["problems"][0]["detail"] and "from-parent" not in json.dumps(report)
    code, report, _ = invoke("tick", env={"FAKE_USED": "900"})
    assert report["problems"][0]["type"] == "capacity"
    code, report, _ = invoke("tick", env={"FAKE_RESTIC_FAIL": "snapshots"})
    assert report["problems"][0]["type"] == "repository"
    code, report, _ = invoke("tick", cfg={**config, "max_age_hours": 1})
    assert report["problems"][0]["type"] == "staleness"
    code, report, _ = invoke("tick", cfg={**config, "preflight": ["false"]})
    assert report["problems"] == [{"type": "credential", "detail": "preflight exited 1"}]
    assert set(log.read_text().split()) <= set(rf.ALLOWED)
print("restic-freshness ok")
