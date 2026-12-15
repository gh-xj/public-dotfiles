#!/usr/bin/env python3
"""lane CLI on an isolated tmux socket, synthetic session records and a stub `claude`."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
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
open("%s/argv-%s" % (cfg, sid), "w").write(json.dumps(dict(argv=a, cwd=os.getcwd())))
if mode == "trust":
    print("Do you trust the files in this folder?")
elif mode == "never":
    print("STUB-NEVER-REGISTERS")
else:
    time.sleep(0.2)
    json.dump(dict(pid=os.getpid(), sessionId=sid, tmux=os.environ["TMUX_PANE"], name=val("-n") or val("--name"),
                   status="idle", statusUpdatedAt=int(time.time() * 1000)),
              open("%s/sessions/%d.json" % (cfg, os.getpid()), "w"))
    print("> SECRET-DRAFT")
time.sleep(60)  # bounded so a crashed run leaks nothing for long
'''


class Lane(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="lane-test-"))
        cls.cfg = cls.tmp / "claude"
        (cls.cfg / "sessions").mkdir(parents=True)
        (cls.cfg / "projects" / "p").mkdir(parents=True)
        (cls.tmp / "bin").mkdir()
        (cls.tmp / "bin" / "claude").write_text(STUB)
        (cls.tmp / "bin" / "claude").chmod(0o755)
        (cls.tmp / "work").mkdir()
        (cls.tmp / "brief.md").write_text("brief")
        cls.sock = "lane-test-%d" % os.getpid()
        cls.env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cls.cfg), LANE_TIMEOUT="3",
                       PATH="%s:%s" % (cls.tmp / "bin", os.environ["PATH"]), TMUX_TMPDIR=str(cls.tmp))
        cls.env.pop("TMUX", None)
        cls.mode("register")
        cls.t("-f", "/dev/null", "new-session", "-d", "-s", "hub", "-x", "200", "-y", "50", "sleep 600")
        cls.t("set-option", "-g", "default-shell", "/bin/sh")  # no user rc rewriting PATH, so the stub wins
        cls.hub = cls.t("display", "-p", "-t", "hub", "#{pane_id}")
        spath = cls.t("display", "-p", "#{socket_path}")
        cls.env["TMUX"] = spath + ",0,0"
        cls.env["TMUX_PANE"] = cls.hub
        cls.hub_record("bypassPermissions")
        cls.t("new-session", "-d", "-s", "other", "sleep 600")

    @classmethod
    def tearDownClass(cls):
        for pid in cls.t("list-panes", "-a", "-F", "#{pane_pid}").split():
            subprocess.run(["kill", pid])  # the pane process is the stub itself
        subprocess.run(["tmux", "-L", cls.sock, "kill-server"], capture_output=True, env=dict(cls.env, TMUX=""))

    @classmethod
    def t(cls, *args):
        env = {k: v for k, v in cls.env.items() if k != "TMUX"}
        r = subprocess.run(["tmux", "-L", cls.sock, *args], capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    @classmethod
    def mode(cls, m):
        (cls.cfg / "stub-mode").write_text(m)

    @classmethod
    def hub_record(cls, perm, model="hub-model"):
        pid = int(cls.t("display", "-p", "-t", cls.hub, "#{pane_pid}"))
        (cls.cfg / "sessions" / "hub.json").write_text(json.dumps(
            dict(pid=pid, sessionId="hubsid", tmux=cls.hub, name="hub", status="busy", statusUpdatedAt=0)))
        cls.transcript("hubsid", [dict(permissionMode=perm), dict(message=dict(role="assistant", model=model))])

    @classmethod
    def transcript(cls, sid, lines, title=None):
        rows = ([dict(customTitle=title)] if title else []) + lines
        (cls.cfg / "projects" / "p" / (sid + ".jsonl")).write_text("\n".join(json.dumps(x) for x in rows) + '\n{"half')

    def lane(self, *args, pane=None):
        env = dict(self.env, TMUX_PANE=pane or self.hub)
        return subprocess.run(["python3", LANE, *args], capture_output=True, text=True, env=env)

    def ok(self, *args, **kw):
        r = self.lane(*args, **kw)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout + r.stderr

    def fail(self, *args, **kw):
        r = self.lane(*args, **kw)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        return r.stderr

    def window(self, name, command="sleep 600"):
        self.t("new-window", "-d", "-t", "hub", "-n", name, command)
        return self.t("display", "-p", "-t", "hub:" + name, "#{pane_id}")

    def stub(self, window, *args):
        """Start a stub lane as the first pane of an existing window by respawning it."""
        pane = self.t("display", "-p", "-t", "hub:" + window, "#{pane_id}")
        self.t("respawn-pane", "-k", "-t", pane, "claude " + " ".join(args))
        self.wait(lambda: self.rec(pane))
        return pane

    def wait(self, fn):
        for _ in range(50):
            if fn():
                return fn()
            time.sleep(0.1)
        self.fail("timeout")

    def rec(self, pane):
        for f in (self.cfg / "sessions").glob("*.json"):
            r = json.loads(f.read_text())
            if r["tmux"] == pane:
                try:
                    os.kill(r["pid"], 0)
                    return r
                except OSError:
                    pass

    def set_rec(self, pane, **kw):
        r = self.rec(pane)
        (self.cfg / "sessions" / ("%d.json" % r["pid"])).write_text(json.dumps(dict(r, **kw)))

    def argv(self, sid):
        return json.loads(self.wait(lambda: (self.cfg / ("argv-" + sid)).exists() and (self.cfg / ("argv-" + sid)).read_text()))

    def windows(self):
        return self.t("list-windows", "-t", "hub", "-F", "#{window_name}").split("\n")

    # 1 + 8
    def test_spawn_placement_and_permissions(self):
        self.window("topic1")
        self.assertIn("pane in window topic1", self.ok("spawn", "a1", str(self.tmp / "work"), str(self.tmp / "brief.md"), "--in", "topic1"))
        self.assertEqual(len(self.t("list-panes", "-t", "hub:topic1", "-F", "x").split()), 2)
        self.assertIn("new window", self.ok("spawn", "a2", str(self.tmp / "work"), str(self.tmp / "brief.md"), "--new"))
        self.assertIn("a2", self.windows())
        self.assertIn("--in", self.fail("spawn", "a3", str(self.tmp / "work"), str(self.tmp / "brief.md")))
        # permissive hub mode is never copied; explicit modes are capped at the hub's
        a = json.loads(self.wait(lambda: next((p.read_text() for p in self.cfg.glob("argv-sid-*") if "a2" in p.read_text()), None)))
        self.assertNotIn("--permission-mode", a["argv"])
        self.assertTrue(any("brief.md" in x for x in a["argv"]))
        self.hub_record("acceptEdits")
        self.assertIn("more permissive", self.fail("spawn", "a4", str(self.tmp / "work"), str(self.tmp / "brief.md"), "--new", "--permission-mode", "bypassPermissions"))
        self.ok("spawn", "a5", str(self.tmp / "work"), str(self.tmp / "brief.md"), "--new", "--permission-mode", "plan")
        self.hub_record("bypassPermissions")

    # 2
    def test_spawn_registration_failure_shows_pane(self):
        for mode, text in (("never", "STUB-NEVER"), ("trust", "trust the files")):
            self.mode(mode)
            self.addCleanup(self.mode, "register")
            self.assertIn(text, self.fail("spawn", "x" + mode, str(self.tmp / "work"), str(self.tmp / "brief.md"), "--new"))

    # 3
    def test_adopt_model_order_and_idle_guard(self):
        self.window("adopt1")
        sid = "adopt-sid"
        self.transcript(sid, [dict(cwd=str(self.tmp / "work")), dict(cwd="/elsewhere"),
                              dict(message=dict(role="assistant", model="m-old")),
                              dict(message=dict(role="assistant", model="m-new")),
                              dict(message=dict(role="assistant", model="<synthetic>"))])
        pane = self.stub("adopt1", "-n", "adopt1", "--session-id", sid)
        self.set_rec(pane, status="busy")
        self.assertIn("idle", self.fail("adopt", "adopt1"))
        self.set_rec(pane, status="idle")
        self.ok("adopt", pane)
        a = self.argv(sid)
        self.assertEqual(a["argv"][a["argv"].index("--model") + 1], "m-new")
        self.assertEqual(os.path.realpath(a["cwd"]), os.path.realpath(self.tmp / "work"))
        self.assertNotIn("bypassPermissions", a["argv"])
        # argv model wins over transcript; hub model is the last resort; nothing known fails closed
        self.window("adopt2")
        p2 = self.stub("adopt2", "-n", "adopt2", "--session-id", "s2", "--model", "m-argv")
        self.transcript("s2", [dict(message=dict(role="assistant", model="m-t"))])
        self.ok("adopt", p2)
        self.assertEqual(self.argv("s2")["argv"][-1], "m-argv")
        self.window("adopt3")
        p3 = self.stub("adopt3", "-n", "adopt3", "--session-id", "s3")
        self.transcript("s3", [dict(cwd=str(self.tmp))])
        self.ok("adopt", p3)
        self.assertEqual(self.argv("s3")["argv"][-1], "hub-model")
        self.window("adopt4")
        self.stub("adopt4", "-n", "adopt4", "--session-id", "s4")
        self.transcript("s4", [dict(cwd=str(self.tmp))])
        (self.cfg / "projects" / "p" / "hubsid.jsonl").write_text("{}")
        self.assertIn("no model", self.fail("adopt", "adopt4"))
        self.hub_record("bypassPermissions")

    # 4 + resume + move
    def test_close_resume_move(self):
        shared = self.window("topic2")
        self.transcript("c1", [dict(cwd=str(self.tmp / "work"))], title="lane-c1")
        self.t("split-window", "-d", "-t", shared, "claude -n lane-c1 --session-id c1")
        lane = self.wait(lambda: next((p for p in self.t("list-panes", "-t", "hub:topic2", "-F", "#{pane_id}").split() if self.rec(p)), None))
        self.set_rec(lane, status="busy")
        self.assertIn("not idle", self.fail("close", "lane-c1"))
        self.assertIn("pane only", self.ok("close", "lane-c1", "--force"))
        self.assertTrue(self.t("list-panes", "-t", shared, "-F", "x"))  # shared window survived
        self.assertIn("other", self.fail("close", self.t("display", "-p", "-t", "other", "#{pane_id}")))
        # resume goes back to the window it was closed from, in the first cwd
        self.assertIn("pane in window topic2", self.ok("resume", "lane-c1"))
        self.assertEqual(os.path.realpath(self.argv("c1")["cwd"]), os.path.realpath(self.tmp / "work"))
        self.assertIn("already running", self.fail("resume", "lane-c1"))
        # move: new window, then back into a topic; the session keeps running
        self.ok("move", "lane-c1", "--new")
        self.assertIn("lane-c1", self.windows())
        self.ok("move", "lane-c1", "--in", "topic2")
        self.assertNotIn("lane-c1", self.windows())
        self.assertTrue(self.rec(self.t("list-panes", "-t", "hub:topic2", "-F", "#{pane_id}").split()[-1]))
        self.assertIn("--in", self.fail("move", "lane-c1"))
        # own window with only shells beside it dies with the lane
        own = self.window("own1")
        self.stub("own1", "-n", "own1", "--session-id", "o1")
        self.t("split-window", "-d", "-t", own, "exec sh")
        self.assertIn("with its window", self.ok("close", "own1"))
        self.assertNotIn("own1", self.windows())
        # resume with a vanished cwd says so and falls back
        self.transcript("gone", [dict(cwd="/nonexistent/lane-test")], title="lane-gone")
        self.assertIn("missing", self.ok("resume", "lane-gone", "--new"))

    # 5
    def test_service_stop_and_reused_pid(self):
        self.window("svc")
        pane = self.stub("svc", "-n", "svc", "--session-id", "svcsid")
        tree = subprocess.Popen(["sh", "-c", "sleep 401 & wait"])
        lone = subprocess.Popen(["sleep", "402"])
        self.addCleanup(lone.kill)
        time.sleep(0.3)
        self.ok("service", "add", str(tree.pid), "--port", "3000", pane=pane)
        self.ok("service", "add", str(lone.pid), pane=pane)
        services = json.loads(self.t("show-options", "-pqv", "-t", pane, "@lane_services"))
        services[1]["start"] = "bogus"
        self.t("set-option", "-p", "-t", pane, "@lane_services", json.dumps(services))
        self.assertIn("3000", self.ok("service", "ls", pane=pane))
        self.ok("close", "svc")
        self.assertIsNotNone(tree.wait(timeout=5))
        self.assertIsNone(lone.poll())

    # 6 + 7
    def test_done_keep_recall_and_no_draft_leak(self):
        self.window("q1")
        pane = self.stub("q1", "-n", "q1", "--session-id", "qsid")
        self.t("split-window", "-d", "-t", pane, "exec sh")
        out = self.ok("list", "--idle")
        self.assertIn("draft yes", out)
        self.assertNotIn("SECRET-DRAFT", out)
        self.assertNotIn(pane, self.ok("recall"))
        self.assertIn("bare shell", self.ok("recall"))
        self.ok("done", "q1", "--note", "delivered")
        out = self.ok("recall")
        self.assertRegex(out, r"q1\s+done delivered\s+resume: qsid")
        self.assertNotIn("SECRET-DRAFT", out)
        self.ok("done", self.hub)
        self.assertNotIn(self.hub, self.ok("recall"))
        self.ok("keep", "q1", "resident")
        self.assertNotIn("qsid", self.ok("recall"))
        self.assertIn("keep q1 clear", self.fail("done", "q1"))
        self.ok("keep", "q1", "clear")
        self.set_rec(pane, statusUpdatedAt=int((time.time() - 3 * 86400) * 1000))
        self.assertRegex(self.ok("recall"), r"q1\s+idle 3d")
        self.set_rec(pane, status="busy")
        self.assertNotIn("idle 3d", self.ok("recall"))
        self.assertIn("Nothing has been closed", self.ok("recall"))
        self.assertTrue(self.rec(pane))


if __name__ == "__main__":
    unittest.main()
