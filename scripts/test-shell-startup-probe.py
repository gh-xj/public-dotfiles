#!/usr/bin/env python3
"""shell-startup-probe on a synthetic zsh fixture in a temporary HOME/state; never touches the real shell config."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location("probe", Path(__file__).with_name("shell-startup-probe.py"))
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)
ZSH = shutil.which("zsh")


@unittest.skipUnless(ZSH, "zsh required")
class Probe(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="probe-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.source = self.tmp / "src"
        self.source.mkdir()
        self.set_fixture(env=0.03, rc=0.06)
        self.patch = mock.patch.dict(os.environ, {"SHELL_STARTUP_PROBE_STATE": str(self.tmp / "state"),
                                                  "HOME": str(self.tmp / "realhome"), "PROBE_FAKE_LOAD": "0.5"})
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def set_fixture(self, env, rc, early_exit=False):
        (self.source / ".zshenv").write_text(f"sleep {env}\n")
        (self.source / ".zprofile").write_text("")
        (self.source / ".zshrc").write_text(("exit 0\n" if early_exit else "") + f"sleep {rc}\n")

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = probe.main(list(argv))
        return code, out.getvalue()

    def capture(self, n=2):
        return self.run_cli("capture", "-n", str(n), "--shell", ZSH, "--source", str(self.source), "--timeout", "10")

    def test_capture_records_segments_and_unset_baseline(self):
        _, out = self.capture()
        self.assertIn("verdict: baseline-unset", out)
        records = probe.load_samples(self.tmp / "state")
        self.assertEqual(len(records), 2)
        self.assertGreaterEqual(records[0]["segments"]["env"], 25)
        self.assertGreaterEqual(records[0]["segments"]["rc"], 50)
        self.assertTrue(records[0]["complete"])
        self.assertNotIn(str(self.tmp), json.dumps(records))  # no paths or environment values stored

    def test_baseline_within_then_regression(self):
        self.capture()
        self.assertEqual(self.run_cli("baseline", "save")[0], 0)
        self.assertIn("verdict: within-baseline", self.capture()[1])
        self.set_fixture(env=0.03, rc=0.6)
        self.assertIn("verdict: regression", self.capture()[1])

    def test_missing_marker_is_incomplete(self):
        self.set_fixture(env=0.0, rc=0.0, early_exit=True)
        self.assertIn("verdict: incomplete", self.capture(1)[1])
        code, _ = self.run_cli("baseline", "save")
        self.assertEqual(code, 1)

    def test_high_load_is_confounded(self):
        self.capture()
        self.run_cli("baseline", "save")
        os.environ["PROBE_FAKE_LOAD"] = "99"
        self.assertIn("verdict: load-confounded", self.capture(1)[1])

    def test_sample_cap(self):
        directory = self.tmp / "state"
        record = {"complete": True, "segments": dict.fromkeys(probe.SEGMENTS, 1.0), "total_ms": 4.0,
                  "load_before": 0, "load_after": 0}
        probe.update_samples(directory, [record] * (probe.SAMPLE_CAP - 1))
        probe.update_samples(directory, [dict(record, total_ms=float(i)) for i in range(5)])
        records = probe.load_samples(directory)
        self.assertEqual(len(records), probe.SAMPLE_CAP)
        self.assertEqual(records[-1]["total_ms"], 4.0)

    def test_summary_prints_segments(self):
        self.capture()
        _, out = self.run_cli("summary")
        for name in (*probe.SEGMENTS, "total"):
            self.assertIn(name, out)


if __name__ == "__main__":
    unittest.main()
