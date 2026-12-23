#!/usr/bin/env python3
"""lane CLI on an isolated Rex server, synthetic session records (the real format: no tmux field) and a stub `claude`."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys
import time
import unittest

LANE = str(Path(__file__).with_name("lane.py"))
STUB = '''#!/usr/bin/env python3
import json, os, sys, time
a, cfg = sys.argv[1:], os.environ["CLAUDE_CONFIG_DIR"]
def val(flag):
    return a[a.index(flag) + 1] if flag in a else None
mode = open(cfg + "/stub-mode").read().strip()
sid = val("--resume") or val("--session-id") or "sid-%d" % os.getpid()
open("%s/argv-%s" % (cfg, sid), "w").write(json.dumps(dict(argv=a, cwd=os.getcwd(), login=os.environ.get("LANE_LOGIN_MARK"), actor=os.environ.get("WORK_ACTOR"))))
if mode == "trust":
    print("Do you trust the files in this folder?")
elif mode == "never":
    print("STUB-NEVER-REGISTERS")
else:
    time.sleep(0.2)
    json.dump(dict(pid=os.getpid(), sessionId=sid, kind="interactive", name=val("-n") or val("--name"),
                   status="idle", statusUpdatedAt=int(time.time() * 1000)),
              open("%s/sessions/%d.json" % (cfg, os.getpid()), "w"))
    print("> SECRET-DRAFT")
time.sleep(60)  # bounded so a crashed run leaks nothing for long
'''


class Lane(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="lt-", dir="/tmp"))  # short: unix socket paths are length-limited
        cls.cfg = cls.tmp / "claude"
        (cls.cfg / "sessions").mkdir(parents=True)
        (cls.cfg / "projects" / "p").mkdir(parents=True)
        (cls.tmp / "bin").mkdir()
        cls.stub_path = str(cls.tmp / "bin" / "claude")
        Path(cls.stub_path).write_text(STUB)
        os.chmod(cls.stub_path, 0o755)
        (cls.tmp / "work").mkdir()
        (cls.tmp / "brief.md").write_text("brief")
        cls.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cls.cfg), LANE_TIMEOUT="5", LANE_STATE=str(cls.tmp / "state.json"),
                       PATH="%s:%s" % (cls.tmp / "bin", os.environ["PATH"]), REX_SERVER="unix://%s/r.sock" % cls.tmp)
        cls.env.pop("REX_BLOCK", None)
        (cls.tmp / "zdot").mkdir()
        (cls.tmp / "zdot" / ".zprofile").write_text("export LANE_LOGIN_MARK=1\n")  # only a login shell reads it
        cls.env["ZDOTDIR"] = str(cls.tmp / "zdot")
        cls.mode("register")
        (cls.tmp / "state").mkdir()
        cls.server = subprocess.Popen(["rex", "server", "run", "--listen", cls.env["REX_SERVER"], "--state-dir",
                                       str(cls.tmp / "state"), "--restore=false"], env=cls.env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            if cls.rx("ls", check=False).strip():
                break
            time.sleep(0.1)
        new = json.loads(cls.rx("new", "hub", "--json"))
        cls.sess = new["session_id"]
        cls.hub = new["initial_windows"][0]["block_ids"][0]
        cls.rx("window", "rename", new["initial_windows"][0]["window_id"], "hubwin", "-s", cls.sess)
        cls.env["REX_BLOCK"] = cls.hub
        cls.hub_record("bypassPermissions")
        cls.other = json.loads(cls.rx("new", "other", "--json"))["initial_windows"][0]["block_ids"][0]

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        try:
            cls.server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cls.server.kill()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def rx(cls, *args, check=True):
        r = subprocess.run(["rex", *args], capture_output=True, text=True, env=cls.env)
        assert not check or r.returncode == 0, r.stderr
        return r.stdout

    @classmethod
    def mode(cls, m):
        (cls.cfg / "stub-mode").write_text(m)

    @classmethod
    def hub_record(cls, perm, model="hub-model"):
        p = json.loads(cls.rx("block", "call", "-b", cls.hub, "process"))
        pid = (p.get("foreground") or p["child"])["pid"]
        (cls.cfg / "sessions" / "hub.json").write_text(json.dumps(
            dict(pid=pid, sessionId="hubsid", kind="interactive", name="hub", status="busy", statusUpdatedAt=0)))
        cls.transcript("hubsid", [dict(permissionMode=perm), dict(message=dict(role="assistant", model=model))])

    @classmethod
    def transcript(cls, sid, lines, title=None):
        rows = ([dict(customTitle=title)] if title else []) + lines
        (cls.cfg / "projects" / "p" / (sid + ".jsonl")).write_text("\n".join(json.dumps(x) for x in rows) + '\n{"half')

    def lane(self, *args, block=None):
        return subprocess.run(["python3", LANE, *args], capture_output=True, text=True, env=dict(self.env, REX_BLOCK=block or self.hub))

    def ok(self, *args, **kw):
        r = self.lane(*args, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout + r.stderr

    def bad(self, *args, **kw):
        r = self.lane(*args, **kw)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        return r.stderr

    def window(self, name, *argv):
        out = json.loads(self.rx("window", "new", name, "-s", self.sess, "--shell=none", "--focus=false", "--json",
                                 "--", *(argv or ("sleep", "600"))))
        return out["block_ids"][0]

    def stub(self, name, *args):
        block = self.window(name, self.stub_path, "-n", name, *args)
        self.wait(lambda: self.rec(name))
        return block

    def wait(self, fn):
        for _ in range(80):
            if fn():
                return fn()
            time.sleep(0.1)
        self.fail("timeout")

    def rec(self, name):
        for f in (self.cfg / "sessions").glob("*.json"):
            r = json.loads(f.read_text())
            if r.get("name") == name:
                try:
                    os.kill(r["pid"], 0)
                    return r
                except OSError:
                    pass

    def set_rec(self, name, **kw):
        r = self.rec(name)
        (self.cfg / "sessions" / ("%d.json" % r["pid"])).write_text(json.dumps(dict(r, **kw)))

    def argv(self, sid):
        p = self.cfg / ("argv-" + sid)
        return json.loads(self.wait(lambda: p.exists() and p.read_text()))

    def windows(self):
        return [w["label"] for w in json.loads(self.rx("window", "ls", "-s", self.sess, "--json")).get("windows", [])]

    def blocks_in(self, name):
        ins = json.loads(self.rx("session", "inspect", self.sess, "--json"))
        return [b["block_id"] for w in ins["windows"] if w["label"] == name for l in w["layers"] for b in l["blocks"]]

    # 1 + 8: placement, labels, and the permission cap
    def test_spawn_placement_and_permissions(self):
        self.window("topic1")
        self.assertIn("pane in window topic1", self.ok("spawn", "a1", str(self.tmp / "work"), str(self.tmp / "brief.md"), "--in", "topic1"))
        self.assertEqual(len(self.blocks_in("topic1")), 2)
        self.assertIn("new window", self.ok("spawn", "a2", str(self.tmp / "work"), str(self.tmp / "brief.md"), "--new"))
        self.assertIn("a2", self.windows())
        self.assertIn("--in", self.bad("spawn", "a3", str(self.tmp / "work"), str(self.tmp / "brief.md")))
        a = self.argv(self.rec("a2")["sessionId"])
        self.assertNotIn("--permission-mode", a["argv"])  # permissive hub mode is never copied
        self.assertTrue(any("brief.md" in x for x in a["argv"]))
        self.assertEqual(a["login"], "1")  # panes get the login PATH, not the Rex server's
        self.assertEqual(a["actor"], "a2")
        self.assertEqual(self.argv(self.rec("a1")["sessionId"])["actor"], "a1")
        self.hub_record("acceptEdits")
        self.assertIn("more permissive", self.bad("spawn", "a4", str(self.tmp / "work"), str(self.tmp / "brief.md"), "--new", "--permission-mode", "bypassPermissions"))
        self.ok("spawn", "a5", str(self.tmp / "work"), str(self.tmp / "brief.md"), "--new", "--permission-mode", "plan")
        self.hub_record("bypassPermissions")

    # 2
    def test_spawn_registration_failure_shows_pane(self):
        for mode, text in (("never", "STUB-NEVER"), ("trust", "trust the files")):
            self.mode(mode)
            self.addCleanup(self.mode, "register")
            self.assertIn(text, self.bad("spawn", "x" + mode, str(self.tmp / "work"), str(self.tmp / "brief.md"), "--new"))

    # 3: adopt = same window, old pane closed, never two processes on one session
    def test_adopt_model_order_and_idle_guard(self):
        sid = "adopt-sid"
        self.transcript(sid, [dict(cwd=str(self.tmp / "work")), dict(cwd="/elsewhere"),
                              dict(message=dict(role="assistant", model="m-old")),
                              dict(message=dict(role="assistant", model="m-new")),
                              dict(message=dict(role="assistant", model="<synthetic>"))])
        old = self.stub("adopt1", "--session-id", sid)
        self.set_rec("adopt1", status="busy")
        self.assertIn("idle", self.bad("adopt", "adopt1"))
        self.set_rec("adopt1", status="idle")
        self.ok("keep", "adopt1", "resident")
        self.ok("adopt", old)
        a = self.argv(sid)
        self.assertEqual(a["argv"][a["argv"].index("--model") + 1], "m-new")
        self.assertEqual(os.path.realpath(a["cwd"]), os.path.realpath(self.tmp / "work"))
        self.assertNotIn("bypassPermissions", a["argv"])
        self.assertNotIn(old, self.blocks_in("adopt1"))
        self.assertEqual(len(self.blocks_in("adopt1")), 1)
        self.assertIn("resident", json.loads((self.tmp / "state.json").read_text())["blocks"][self.blocks_in("adopt1")[0]]["keep"])
        # argv model wins over transcript; hub model is the last resort; nothing known fails closed
        self.stub("adopt2", "--session-id", "s2", "--model", "m-argv")
        self.transcript("s2", [dict(message=dict(role="assistant", model="m-t"))])
        self.ok("adopt", "adopt2")
        self.assertEqual(self.argv("s2")["argv"][-1], "m-argv")
        self.stub("adopt3", "--session-id", "s3")
        self.transcript("s3", [dict(cwd=str(self.tmp))])
        self.ok("adopt", "adopt3")
        self.assertEqual(self.argv("s3")["argv"][-1], "hub-model")
        self.stub("adopt4", "--session-id", "s4")
        self.transcript("s4", [dict(cwd=str(self.tmp))])
        (self.cfg / "projects" / "p" / "hubsid.jsonl").write_text("{}")
        self.assertIn("no model", self.bad("adopt", "adopt4"))
        self.hub_record("bypassPermissions")

    # 4 + resume + move
    def test_close_resume_move(self):
        shared = self.window("topic2")
        self.transcript("c1", [dict(cwd=str(self.tmp / "work"))], title="lane-c1")
        lane = json.loads(self.rx("split", "-b", shared, "--shell=none", "--json", "--focus=false", "--",
                                  self.stub_path, "-n", "lane-c1", "--session-id", "c1"))["block_ids"][0]
        self.wait(lambda: self.rec("lane-c1"))
        self.set_rec("lane-c1", status="busy")
        self.assertIn("not idle", self.bad("close", "lane-c1"))
        self.assertIn("pane only", self.ok("close", "lane-c1", "--force"))
        self.assertEqual(self.blocks_in("topic2"), [shared])  # shared window survived
        self.assertIn("lanes match", self.bad("close", self.other))
        # resume goes back to the window it was closed from, in the first cwd
        self.assertIn("pane in window topic2", self.ok("resume", "lane-c1"))
        self.assertEqual(os.path.realpath(self.argv("c1")["cwd"]), os.path.realpath(self.tmp / "work"))
        self.assertIn("already running", self.bad("resume", "lane-c1"))
        # move: new window, then back into a topic; the session keeps running
        pid = self.rec("lane-c1")["pid"]
        self.ok("move", "lane-c1", "--new")
        self.assertIn("lane-c1", self.windows())
        self.ok("move", "lane-c1", "--in", "topic2")
        self.assertNotIn("lane-c1", self.windows())
        self.assertEqual(len(self.blocks_in("topic2")), 2)
        self.assertEqual(self.rec("lane-c1")["pid"], pid)
        self.assertIn("--in", self.bad("move", "lane-c1"))
        self.assertIn("hub's own", self.bad("move", self.hub, "--new"))
        # own window with only shells beside it dies with the lane
        own = self.stub("own1", "--session-id", "o1")
        json.loads(self.rx("split", "-b", own, "--shell=none", "--json", "--focus=false", "--", "sh"))
        self.assertIn("with its window", self.ok("close", "own1"))
        self.assertNotIn("own1", self.windows())
        # resume with a vanished cwd says so and falls back
        self.transcript("gone", [dict(cwd="/nonexistent/lane-test")], title="lane-gone")
        self.assertIn("missing", self.ok("resume", "lane-gone", "--new"))

    # 5
    def test_service_stop_and_reused_pid(self):
        block = self.stub("svc", "--session-id", "svcsid")
        tree = subprocess.Popen(["sh", "-c", "sleep 401 & wait"])
        lone = subprocess.Popen(["sleep", "402"])
        self.addCleanup(lone.kill)
        time.sleep(0.3)
        self.ok("service", "add", str(tree.pid), "--port", "3000", block=block)
        self.ok("service", "add", str(lone.pid), block=block)
        state = json.loads((self.tmp / "state.json").read_text())
        state["blocks"][block]["services"][1]["start"] = "bogus"
        (self.tmp / "state.json").write_text(json.dumps(state))
        self.assertIn("3000", self.ok("service", "ls", block=block))
        self.ok("close", "svc")
        self.assertIsNotNone(tree.wait(timeout=5))
        self.assertIsNone(lone.poll())

    # 6 + 7
    def test_done_keep_recall_and_no_draft_leak(self):
        block = self.stub("q1", "--session-id", "qsid")
        self.rx("split", "-b", block, "--shell=none", "--focus=false", "--", "sh")
        out = self.ok("list", "--idle")
        self.assertIn("draft yes", out)
        self.assertNotIn("SECRET-DRAFT", out)
        self.assertNotIn(block, self.ok("recall"))
        self.assertIn("bare shell", self.ok("recall"))
        self.ok("done", "q1", "--note", "delivered")
        out = self.ok("recall")
        self.assertRegex(out, r"q1\s+done delivered\s+resume: qsid")
        self.assertNotIn("SECRET-DRAFT", out)
        self.assertNotIn(self.hub, self.ok("recall"))
        self.ok("keep", "q1", "resident")
        self.assertNotIn("qsid", self.ok("recall"))
        self.assertIn("keep q1 clear", self.bad("done", "q1"))
        self.ok("keep", "q1", "clear")
        self.set_rec("q1", statusUpdatedAt=int((time.time() - 3 * 86400) * 1000))
        self.assertRegex(self.ok("recall"), r"q1\s+idle 3d")
        self.set_rec("q1", status="busy")
        self.assertNotIn("idle 3d", self.ok("recall"))
        self.assertIn("Nothing has been closed", self.ok("recall"))
        self.assertTrue(self.rec("q1"))

    # the real record has no tmux field and ms timestamps: lanes are found through the block's processes
    def test_records_map_through_block_processes(self):
        self.stub("map1", "--session-id", "mapsid")
        self.assertIn("map1", self.ok("list"))
        self.assertNotIn("map1", self.bad("close", "nosuch"))  # unknown lane: refuses, names nothing


class Pure(unittest.TestCase):
    """lane internals that need no Rex server."""
    @classmethod
    def setUpClass(cls):
        import importlib.util
        from unittest import mock
        spec = importlib.util.spec_from_file_location("lane", LANE)
        cls.lane = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.lane)
        cls.mock = mock

    def model(self, out):
        r = subprocess.CompletedProcess([], 0, stdout=out)
        with self.mock.patch.object(self.lane.subprocess, "run", return_value=r):
            return self.lane.argv_model(1)

    def test_argv_model_ignores_prompt(self):
        self.assertEqual(self.model("claude --model claude-example-model -- it's \"odd\n--model fake"), "claude-example-model")
        self.assertEqual(self.model("claude --model=m1 hello"), "m1")
        self.assertIsNone(self.model("claude -- --model fake"))
        self.assertIsNone(self.model("claude"))

    def draft(self, text):
        with self.mock.patch.object(self.lane, "rex", return_value=text):
            return self.lane.has_draft("b")

    def test_draft_reads_only_the_input_box(self):
        rule = "-" * 20
        self.assertFalse(self.draft("> /model x\nreply\n%s\n>\u00a0\n%s\nstatus" % (rule, rule)))
        self.assertTrue(self.draft("> /model x\n%s\n> typed text\n%s\nstatus" % (rule, rule)))
        self.assertTrue(self.draft("old\n> typed"))  # no box: the old check

    def vt(self, box, session=None, title=""):
        rule = "\x1b[2m" + "-" * 20 + title + "\x1b[0m"
        with self.mock.patch.object(self.lane, "rex", return_value="> /model x\nreply\n%s\n%s\n%s\nstatus" % (rule, box, rule)) as m:
            got = self.lane.has_draft("b", session)
        return got, m.call_args.args

    def test_draft_vt_capture(self):
        self.assertFalse(self.vt("> \x1b[2mtry something\x1b[0m")[0])  # dim suggestion
        self.assertFalse(self.vt("> 1. Yes")[0])  # question-menu pick
        self.assertFalse(self.vt(">\u00a0")[0])
        self.assertTrue(self.vt("> typed text")[0])
        self.assertTrue(self.vt("> \x1b[2mhint\x1b[0m typed", title=" title ")[0])  # titled wide-pane rule bounds the box
        self.assertEqual(self.vt("> x", session="s1")[1][:2], ("capture", "-s"))
        self.assertIn("--format=vt", self.vt("> x")[1])
        self.assertNotIn("-s", self.vt("> x")[1])

    def test_rex_bin_versions_and_fallbacks(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("rex_cli", Path(LANE).parent / "lib/rex_cli.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as d:
            for v in ("9", "10", "x"):
                exe = Path(d) / "Versions" / v / "bin/rex"
                exe.parent.mkdir(parents=True)
                exe.write_text("#!/bin/sh\n")
                exe.chmod(0o755)
            env = {"PATH": "/nonexistent", "HOME": d, "REX_APP_SUPPORT": d}
            self.assertEqual(mod.find_rex(env), str(Path(d) / "Versions/10/bin/rex"))
            self.assertEqual(mod.find_rex(dict(env, REX_BIN=d + "/Versions/9/bin/rex")), d + "/Versions/9/bin/rex")
            plain = Path(d) / "rex"
            plain.write_text("#!/bin/sh\n")  # not executable: never accepted
            self.assertNotEqual(mod.find_rex({"PATH": "/nonexistent", "HOME": d, "REX_BIN_DIR": d}), str(plain))

    def test_rex_bin_resolution(self):
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "rex"
            exe.write_text("#!/bin/sh\n")
            exe.chmod(0o755)
            with self.mock.patch.dict(os.environ, {"PATH": "/nonexistent", "REX_BIN_DIR": d}):
                self.assertEqual(self.lane.rex_bin(), str(exe))
            with self.mock.patch.dict(os.environ, {"PATH": d}):
                self.assertEqual(self.lane.rex_bin(), str(exe))


if __name__ == "__main__":
    if not shutil.which("rex"):
        print("skip: rex is not installed")
        unittest.main(argv=[sys.argv[0], "Pure"])
        sys.exit(0)
    unittest.main()
