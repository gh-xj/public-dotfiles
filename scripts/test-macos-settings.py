#!/usr/bin/env python3
"""Full-ledger convergence and failure paths, without live defaults or reloads."""
import copy
import importlib.util
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("settings", Path(__file__).with_name("macos-settings.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.data = m.load(m.DEFAULT_DATA)
        self.live = {d: {k: m.desired_value(v) for k, v in keys.items()}
                     for d, keys in self.data["domains"].items()}
        self.calls = []
        self.fail_write = None
        self.fail_reload = None
        self.mock = patch.object(m, "run", side_effect=self.run_command)
        self.mock.start()
        self.addCleanup(self.mock.stop)
        running = patch.object(m, "app_running", return_value=False)
        running.start()
        self.addCleanup(running.stop)
        real = patch.object(m.subprocess, "run", side_effect=AssertionError("real tool call"))
        real.start()
        self.addCleanup(real.stop)

    def run_command(self, *args, **kwargs):
        self.calls.append(args)
        if args[0] == m.DEFAULTS:
            if args[1] == "export":
                return subprocess.CompletedProcess(args, 0, plistlib.dumps(self.live[args[2]]), b"")
            if args[1] == "write":
                if args[2] == self.fail_write:
                    raise subprocess.CalledProcessError(1, args)
                target = self.live[args[2]]
                if args[4] == "-dict-add":
                    target.setdefault(args[3], {})[args[5]] = plistlib.loads(args[6].encode())
                else:
                    target[args[3]] = plistlib.loads(args[4].encode())
        if args[0] == self.fail_reload:
            return subprocess.CompletedProcess(args, 2, b"", b"permission denied")
        return subprocess.CompletedProcess(args, 0, b"", b"")

    def test_partial_write_reloads_and_retry(self):
        self.live["com.apple.WindowManager"].pop("HideDesktop")
        self.live["com.apple.finder"].clear()
        self.fail_write = "com.apple.finder"
        with self.assertRaises(SystemExit):
            m.command_apply(self.data, False)
        self.assertIn(("/usr/bin/killall", "SystemUIServer"), self.calls)
        self.fail_write = None
        m.command_apply(self.data, False)
        self.assertEqual(m.differences(self.data), [])

    def test_no_drift_apply_skips_reload(self):
        m.command_apply(self.data, False)
        self.assertFalse(any(c[0] in (m.ACTIVATE_SETTINGS, "/usr/bin/killall") for c in self.calls))

    def test_home_relative_values_converge_and_capture_preserves_declaration(self):
        domain, key = "example.settings", "command"
        relative = "~/bin/tool"
        data = {"version": 1, "domains": {domain: {key: relative}}}
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, HOME=temp):
            path = Path(temp) / "settings.json"
            path.write_text(json.dumps(data))
            expanded = temp + "/bin/tool"
            for current in (relative, expanded):
                with self.subTest(current=current):
                    self.live[domain] = {key: current}
                    self.assertEqual(m.differences(data), [])
                    m.command_capture(data, path)
                    self.assertEqual(m.load(path), data)

            different = temp + "/bin/other"
            self.live[domain][key] = different
            self.assertEqual(m.differences(data), [(domain, key, relative, different)])
            m.command_apply(data, True)
            self.assertEqual(self.live[domain][key], expanded)
            self.assertEqual(m.differences(data), [])

    def test_json_data_ignores_key_order_but_preserves_array_order(self):
        domain, key = "example.settings", "modes"
        original = b'[{"name":"first","enabled":true}, {"name":"second"}]'
        reordered_keys = b'[{"enabled":true,"name":"first"},{"name":"second"}]'
        reordered_modes = b'[{"name":"second"},{"enabled":true,"name":"first"}]'
        declared = m.encode_data(original)
        data = {"version": 1, "domains": {domain: {key: declared}}}
        self.live[domain] = {key: reordered_keys}

        self.assertEqual(m.differences(data), [])
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            path.write_text(json.dumps(data))
            m.command_capture(data, path)
            self.assertEqual(m.load(path), data)
            self.live[domain][key] = reordered_modes
            self.assertEqual(m.differences(data), [(domain, key, declared, m.encode_data(reordered_modes))])
            m.command_capture(data, path)
            self.assertEqual(m.load(path)["domains"][domain][key], m.encode_data(reordered_modes))

    def test_non_json_data_is_compared_byte_for_byte(self):
        domain, key = "example.settings", "opaque"
        original = m.encode_data(b"\xff\x00")
        data = {"version": 1, "domains": {domain: {key: original}}}
        self.live[domain] = {key: b"\xff\x00"}
        self.assertEqual(m.differences(data), [])
        self.live[domain][key] = b"\xff\x01"
        self.assertEqual(m.differences(data), [(domain, key, original, m.encode_data(b"\xff\x01"))])

    def test_killall_absent_is_success_other_errors_fail(self):
        def absent(*args, **kwargs):
            return subprocess.CompletedProcess(args, 1 if args[0].endswith("killall") else 0,
                                               b"", b"No matching processes belonging to you were found")
        with patch.object(m, "run", side_effect=absent):
            self.assertEqual(m.reload_domains({"com.apple.finder"}), [])
        self.fail_reload = "/usr/bin/killall"
        self.assertTrue(m.reload_domains({"com.apple.finder"}))

    def test_capture_atomic_conflict_and_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            original = json.dumps(self.data).encode()
            path.write_bytes(original)
            with patch.object(m.os, "replace", side_effect=OSError("fault")):
                with self.assertRaises(OSError):
                    m.command_capture(self.data, path)
            self.assertEqual(path.read_bytes(), original)
            original_run = self.run_command
            def concurrent(*args, **kwargs):
                path.write_bytes(original + b"\n")
                return original_run(*args, **kwargs)
            with patch.object(m, "run", side_effect=concurrent):
                with self.assertRaisesRegex(SystemExit, "changed during"):
                    m.command_capture(self.data, path)
            self.assertEqual(path.read_bytes(), original + b"\n")
            self.assertEqual(list(Path(temp).iterdir()), [path])
            m.command_capture(self.data, path)
            self.assertEqual(json.loads(path.read_text()), self.data)

    def test_undeclared_values_and_hotkeys_survive(self):
        domain = "com.apple.symbolichotkeys"
        self.live[domain]["unowned"] = "preserved"
        self.live[domain]["AppleSymbolicHotKeys"]["9999"] = {"enabled": True}
        owned = next(iter(self.data["domains"][domain]["AppleSymbolicHotKeys"]))
        del self.live[domain]["AppleSymbolicHotKeys"][owned]
        m.command_apply(self.data, True)
        self.assertEqual(self.live[domain]["unowned"], "preserved")
        self.assertEqual(self.live[domain]["AppleSymbolicHotKeys"]["9999"], {"enabled": True})
        self.assertEqual(m.differences(self.data), [])

    def test_export_failure_does_not_write(self):
        with patch.object(m, "run", return_value=subprocess.CompletedProcess([], 1, b"", b"permission denied")) as run:
            with self.assertRaises(SystemExit):
                m.command_apply(self.data, False)
            self.assertEqual(run.call_count, 1)
        with patch.object(m, "run", return_value=subprocess.CompletedProcess([], 1, b"", b"Domain does not exist")):
            self.assertEqual(m.domain_values("missing"), {})

    def test_capture_fsync_failure_preserves_source(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            original = json.dumps(self.data).encode()
            path.write_bytes(original)
            with patch.object(m.os, "fsync", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    m.command_capture(self.data, path)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(Path(temp).iterdir()), [path])

    def test_invalid_domain_schema(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            for value in ([], None, {"version": 1, "domains": {"domain": []}}):
                path.write_text(json.dumps(value))
                with self.assertRaises(SystemExit):
                    m.load(path)


if __name__ == "__main__":
    unittest.main()
