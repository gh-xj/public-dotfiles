#!/usr/bin/env python3
"""claude-shape: wrap decision, input scanning, escape tracking, binary resolution and mode parsing."""
import importlib.util
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location("claude_shape", Path(__file__).with_name("claude-shape.py"))
shape = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(shape)

REX = {"REX_BLOCK": "b1"}


class ShouldWrap(unittest.TestCase):
    def test_interactive_in_rex_wraps(self):
        self.assertTrue(shape.should_wrap([], REX, True))
        self.assertTrue(shape.should_wrap(["--model", "x"], REX, True))

    def test_passthrough(self):
        self.assertFalse(shape.should_wrap([], REX, False))
        self.assertFalse(shape.should_wrap([], {}, True))
        self.assertFalse(shape.should_wrap([], dict(REX, CLAUDE_CURSOR_SHAPE="0"), True))
        for args in (["-p", "hi"], ["--print"], ["--version"], ["--help"], ["--bg"], ["mcp", "list"], ["update"]):
            self.assertFalse(shape.should_wrap(args, REX, True), args)

    def test_prompt_text_is_not_a_subcommand(self):
        self.assertTrue(shape.should_wrap(["--resume", "mcp"], REX, True))


class Environment(unittest.TestCase):
    PROFILE = "/h/.local/state/nix/profiles/home-manager/home-path/bin"

    def path(self, current, declared):
        with mock.patch.dict(os.environ, {"PATH": current}), mock.patch.object(shape, "declared_path", return_value=declared):
            return shape.claude_environment()["PATH"]

    def test_bare_path_gets_the_declared_one_first(self):
        self.assertEqual(self.path("/rex:/usr/bin", f"{self.PROFILE}:/usr/bin"), f"{self.PROFILE}:/usr/bin:/rex")

    def test_a_full_path_is_left_alone(self):
        full = f"/project/bin:{self.PROFILE}:/usr/bin"
        self.assertEqual(self.path(full, "/other"), full)

    def test_a_silent_zsh_changes_nothing(self):
        self.assertEqual(self.path("/usr/bin", ""), "/usr/bin")


class Downloads(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "macOS policy")
    def test_children_inherit_the_download_policy(self):
        # In a child process, so the test runner keeps its own policy.
        probe = 'import ctypes; print(ctypes.CDLL(None).getiopolicy_np(3, 0))'
        code = ("import importlib.util, subprocess, sys\n"
                "s = importlib.util.spec_from_file_location('c', sys.argv[1]); m = importlib.util.module_from_spec(s)\n"
                "s.loader.exec_module(m); m.allow_downloads()\n"
                "subprocess.run([sys.executable, '-c', sys.argv[2]], check=True)\n")
        done = subprocess.run([sys.executable, "-B", "-c", code, str(Path(__file__).with_name("claude-shape.py")), probe],
                              capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.strip(), "2")


class RetiredModels(unittest.TestCase):
    SID = "0c74642e-622f-4949-86bd-2f2febee820d"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mapping = self.root / "retired.json"
        self.mapping.write_text('{"old": "new", "big-max[1m]": "new[1m]"}')
        env = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.root),
                                           "CLAUDE_SHAPE_RETIRED_MODELS": str(self.mapping)})
        env.start()
        self.addCleanup(env.stop)

    def transcript(self, *models):
        project = self.root / "projects" / "p"
        project.mkdir(parents=True, exist_ok=True)
        lines = ['{"type":"assistant","message":{"model":"%s"}}' % model for model in models]
        lines += ['{"type":"user","message":{"content":"\\"assistant\\""}}', "not json \"assistant\""]
        (project / f"{self.SID}.jsonl").write_text("\n".join(lines) + "\n")

    def test_mapping_parse(self):
        self.assertEqual(shape.retired_models()["old"], "new")
        for text in ("{", '["old"]', '{"old": 1}'):
            self.mapping.write_text(text)
            self.assertEqual(shape.retired_models(), {}, text)
        self.mapping.unlink()
        self.assertEqual(shape.retired_models(), {})

    def test_transcript_lookup(self):
        self.assertIsNone(shape.transcript_model(self.SID))
        self.transcript("first", "old", "<synthetic>")
        self.assertEqual(shape.transcript_model(self.SID), "old")
        self.transcript("big-max")
        self.assertEqual(shape.transcript_model(self.SID), "big-max[1m]")

    def test_retired_model_is_remapped(self):
        self.transcript("old")
        for resume in (["--resume", self.SID], ["-r", self.SID], [f"--resume={self.SID}"]):
            self.assertEqual(shape.resume_model_args(resume), [*resume, "--model", "new"])
        self.assertEqual(shape.resume_model_args(["--resume", self.SID, "--", "--model"]),
                         ["--resume", self.SID, "--model", "new", "--", "--model"])

    def test_untouched(self):
        self.transcript("current")
        self.assertEqual(shape.resume_model_args(["--resume", self.SID]), ["--resume", self.SID])
        for args in ([], ["--resume"], ["--resume", "*"], ["--", "--resume", self.SID],
                     ["--resume", self.SID, "--model", "old"], ["--resume", self.SID, "--model=old"]):
            with mock.patch.object(shape, "transcript_model", side_effect=AssertionError):
                self.assertEqual(shape.resume_model_args(args), args)


class ClaudeEnvironment(unittest.TestCase):
    def test_rex_defaults_leave_parent_environment_unchanged(self):
        with mock.patch.dict(os.environ, {"TERM_PROGRAM": "Rex"}, clear=True):
            self.assertEqual(shape.claude_environment(), {
                "TERM_PROGRAM": "Rex",
                "CLAUDE_CODE_FORCE_TERMINAL_IMAGES": "1",
                "CLAUDE_CODE_NO_FLICKER": "1",
            })
            self.assertEqual(dict(os.environ), {"TERM_PROGRAM": "Rex"})

    def test_explicit_opt_out_and_other_terminals(self):
        for env in ({}, {"TERM_PROGRAM": "ghostty"}, {"TERM_PROGRAM": "tmux"},
                    {"TERM_PROGRAM": "rex", "CLAUDE_CODE_FORCE_TERMINAL_IMAGES": "0",
                     "CLAUDE_CODE_NO_FLICKER": "0"}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(shape.claude_environment(), env)

    def test_passthrough_exec_gets_rex_defaults(self):
        env = dict(REX, TERM_PROGRAM="rex", CLAUDE_CURSOR_SHAPE="0")
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(shape.sys, "argv", ["claude", "--version"]), \
                mock.patch.object(shape, "real_binary", return_value="/bin/claude"), \
                mock.patch.object(shape.os, "execve", side_effect=SystemExit(0)) as execute:
            with self.assertRaises(SystemExit):
                shape.main()
        execute.assert_called_once_with("/bin/claude", ["claude", "--version"], dict(
            env, CLAUDE_CODE_FORCE_TERMINAL_IMAGES="1", CLAUDE_CODE_NO_FLICKER="1"))


class ScanInput(unittest.TestCase):
    def test_kitty_keys(self):
        self.assertEqual(shape.scan_input(b"\x1b[27u"), (True, False))
        self.assertEqual(shape.scan_input(b"\x1b[27;1u"), (True, False))
        self.assertEqual(shape.scan_input(b"\x1b[99;5u"), (False, True))
        self.assertEqual(shape.scan_input(b"\x1b[91;5u"), (True, False))  # Ctrl+[

    def test_plain_keys(self):
        self.assertEqual(shape.scan_input(b"\x03"), (False, True))
        self.assertEqual(shape.scan_input(b"hello"), (False, False))

    def test_arrows_are_not_escape(self):
        self.assertEqual(shape.scan_input(b"\x1b[A\x1b[B\x1b[1;5C"), (False, False))
        self.assertEqual(shape.scan_input(b"\x1bOA"), (False, False))

    def test_lone_and_alt_escape(self):
        self.assertEqual(shape.scan_input(b"\x1b"), (True, False))
        self.assertEqual(shape.scan_input(b"ab\x1b"), (True, False))
        self.assertEqual(shape.scan_input(b"\x1bx"), (True, False))

    def test_split_sequence_is_not_escape(self):
        self.assertEqual(shape.scan_input(b"\x1b[27"), (False, False))
        self.assertEqual(shape.scan_input(b"\x1b[1;"), (False, False))

    def test_string_sequences_are_skipped(self):
        self.assertEqual(shape.scan_input(b"\x1b]11;rgb:00/00/00\x07"), (False, False))
        self.assertEqual(shape.scan_input(b"\x1b]11;x\x1b\\"), (False, False))


class OutputState(unittest.TestCase):
    def test_tracks_open_sequences(self):
        state = shape.OutputState()
        self.assertTrue(state.feed(b"plain"))
        self.assertFalse(state.feed(b"\x1b[3"))
        self.assertTrue(state.feed(b"1m"))
        self.assertFalse(state.feed(b"\x1b]0;title"))
        self.assertTrue(state.feed(b"\x07"))
        self.assertFalse(state.feed(b"\x1b]0;t\x1b"))
        self.assertTrue(state.feed(b"\\"))

    def test_tracks_split_characters(self):
        for char in ("\u00e9", "\u2500", "\U0001f600"):
            data = char.encode()
            for cut in range(1, len(data)):
                state = shape.OutputState()
                self.assertFalse(state.feed(data[:cut]), (char, cut))
                self.assertTrue(state.feed(data[cut:]), (char, cut))
        state = shape.OutputState()
        state.feed(b"\xe2")
        self.assertFalse(state.feed(b"\x1b["))  # a cut-off character does not hide the escape
        self.assertTrue(state.feed(b"0m"))


class RealBinary(unittest.TestCase):
    def test_skips_self_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp, "real")
            real.write_text("#!/bin/sh\n")
            real.chmod(0o755)
            link = Path(tmp, "self")
            link.symlink_to(os.path.realpath(shape.__file__))
            with mock.patch.dict(os.environ, {"CLAUDE_CURSOR_SHAPE_REAL_BIN": str(link)}):
                self.assertNotEqual(shape.real_binary(), os.path.realpath(shape.__file__))
            with mock.patch.dict(os.environ, {"CLAUDE_CURSOR_SHAPE_REAL_BIN": str(real)}):
                self.assertEqual(shape.real_binary(), os.path.realpath(real))


class ParseMode(unittest.TestCase):
    def test_last_line_decides(self):
        self.assertEqual(shape.parse_mode("hi\n  -- INSERT --  \n\n"), "insert")
        self.assertEqual(shape.parse_mode("x\n-- NORMAL --\n"), "normal")
        self.assertEqual(shape.parse_mode("  ▸▸ accept edits on (shift+tab to cycle)\n"), "normal")
        self.assertEqual(shape.parse_mode("? for shortcuts\n"), "normal")

    def test_unknown_keeps_current(self):
        self.assertIsNone(shape.parse_mode("-- INSERT -- in transcript\nplain text\n"))
        self.assertIsNone(shape.parse_mode("Do you want to proceed? (y/n)\n"))
        self.assertIsNone(shape.parse_mode("ctrl+c again to exit\n"))
        self.assertIsNone(shape.parse_mode(""))

    def test_query_uses_stubbed_rex(self):
        done = subprocess.CompletedProcess([], 0, "-- NORMAL --\n", "")
        with mock.patch.object(shape.subprocess, "run", return_value=done):
            self.assertEqual(shape.query_mode("rex", "b1"), "normal")
        failed = subprocess.CompletedProcess([], 1, "", "boom")
        with mock.patch.object(shape.subprocess, "run", return_value=failed):
            self.assertIsNone(shape.query_mode("rex", "b1"))
        with mock.patch.object(shape.subprocess, "run", side_effect=OSError):
            self.assertIsNone(shape.query_mode("rex", "b1"))


# Runs proxy() in its own process, on pipes, with a slow stub for `rex capture`; reports every select() timeout.
DRIVER = """
import importlib.util, json, sys, time
spec = importlib.util.spec_from_file_location("claude_shape", sys.argv[1])
shape = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shape)
timeouts, real_select = [], shape.select.select
def counting_select(r, w, x, timeout=None):
    timeouts.append(timeout)
    return real_select(r, w, x, timeout)
shape.select.select = counting_select
shape.query_mode = lambda rex, block: time.sleep(0.2) or "normal"
status = shape.proxy(sys.argv[2], [])
sys.stderr.write(json.dumps(timeouts))
sys.exit(status)
"""


class ProxyLoop(unittest.TestCase):
    def start(self, script):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        child = Path(tmp.name, "child")
        child.write_text("#!/bin/sh\n" + script)
        child.chmod(0o755)
        proc = subprocess.Popen([sys.executable, "-c", DRIVER, shape.__file__, str(child)],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(proc.__exit__, None, None, None)  # runs after kill: closes the pipes, reaps
        self.addCleanup(proc.kill)
        return proc

    def test_idle_session_blocks_in_select(self):
        proc = self.start("sleep 1.5\necho tail\nexit 7\n")
        proc.wait(timeout=10)  # stdin stays open: an idle terminal, not EOF
        out, err = proc.communicate()
        self.assertEqual(proc.returncode, 7, err)
        self.assertIn(b"tail", out)
        self.assertIn(shape.BLOCK, out)  # the boot verify result was picked up
        timeouts = json.loads(err)
        self.assertLess(len(timeouts), 15, timeouts)
        self.assertEqual([t for t in timeouts if t is not None and t > shape.SETTLE], [])

    def test_signals_wake_a_blocked_loop(self):
        proc = self.start("trap 'echo winch' WINCH\necho ready\nwhile :; do sleep 0.1; done\n")
        seen = b""
        while b"ready" not in seen:
            seen += os.read(proc.stdout.fileno(), 1024) or self.fail("child exited early")
        time.sleep(0.5)  # past the boot verify, so select() has no timeout
        proc.send_signal(signal.SIGWINCH)
        while b"winch" not in seen:
            seen += os.read(proc.stdout.fileno(), 1024) or self.fail("child exited early")
        time.sleep(0.5)
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(timeout=5), 128 + signal.SIGTERM)


class ShapeState(unittest.TestCase):
    def test_injection_follows_mode(self):
        state = shape.Shape()
        self.assertEqual(state.pending, shape.BAR)
        state.pending = None
        state.set("insert", "same")
        self.assertIsNone(state.pending)
        state.set("normal", "t")
        self.assertEqual(state.pending, shape.BLOCK)

    def test_alternate_screen_resends_current_shape(self):
        state = shape.Shape()
        state.set("normal", "t")
        state.pending = None
        state.watch(b"text\x1b[?10")
        self.assertIsNone(state.pending)
        state.watch(b"49h")
        self.assertEqual(state.pending, shape.BLOCK)
        state.pending = None
        state.watch(b"more")
        self.assertIsNone(state.pending)


if __name__ == "__main__":
    unittest.main()
