#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

repo = Path(__file__).resolve().parent.parent
claude = json.loads((repo / "config/claude/settings.json").read_text())
assert "refreshInterval" not in claude["statusLine"]
assert {"Edit(//**/.env)", "Edit(//**/.env.local)", "Edit(//**/*.pem)", "Edit(//**/*.key)",
        "Edit(//**/secrets/**)"} <= set(claude["permissions"]["deny"])
codex = json.loads((repo / "config/codex/hooks.json").read_text())
for config in (claude, codex):
    assert "agent-workmux-status" not in json.dumps(config), "block status comes from Rex, not a Workmux hook"
for config, provider in ((claude, "claude"), (codex, "codex")):
    commands = {h["command"] for entries in config["hooks"].values() for e in entries for h in e["hooks"]}
    hook = '"$HOME/.local/bin/agent-session" %s %s'  # absolute: a pane with a bare PATH must still run it
    assert {hook % (provider, "start"), hook % (provider, "end")} <= commands

# The status line starts the title helper (Python) only for a new name, or after someone else set the title.
with tempfile.TemporaryDirectory() as d:
    d = Path(d)
    (d / "bin").mkdir()
    helper = d / "bin/agent-pane-title"
    helper.write_text('#!/bin/sh\necho "$2" >> "%s"\n' % (d / "calls"))
    helper.chmod(0o755)
    quiet = dict(os.environ, PATH="%s:%s" % (d / "bin", os.environ["PATH"]), HOME=str(d), XDG_RUNTIME_DIR=str(d),
                 REX_SERVER="unix:///nowhere", REX_BLOCK="block:test")
    (d / "agent-pane-title").mkdir()

    def refresh(name):
        subprocess.run(["bash", str(repo / ".claude/statusline-command.sh")], env=quiet, check=True,
                       input=json.dumps({"session_name": name, "cwd": str(d)}), text=True, capture_output=True)
        return (d / "calls").read_text().split()

    assert refresh("one") == ["one"]
    assert refresh("one") == ["one"], "a settled name does not start the helper"
    assert refresh("two") == ["one", "two"]
    cache = d / "agent-pane-title" / hashlib.sha256(b"unix:///nowhereblock:test").hexdigest()
    cache.write_text("{}")  # what the real helper writes when a hook sets or clears the title
    later = time.time() + 5
    os.utime(cache, (later, later))
    assert refresh("two") == ["one", "two", "two"], "a title changed elsewhere is restored"

if not shutil.which("rex"):
    print("skip: rex is not installed")
    raise SystemExit(0)

# agent-pane-title and agent-session rename the Rex block through REX_BLOCK on an isolated server.
tmp = Path(tempfile.mkdtemp(prefix="as-", dir="/tmp"))  # short: unix socket paths are length-limited
bin_dir = tmp / "bin"
bin_dir.mkdir()
for name, script in (("agent-pane-title", "agent-pane-title.py"), ("agent-session", "agent-session.py")):
    (bin_dir / name).write_text('#!/bin/sh\nexec python3 %s "$@"\n' % (repo / "scripts" / script))
    (bin_dir / name).chmod(0o755)
env = dict(os.environ, PATH="%s:%s" % (bin_dir, os.environ["PATH"]), XDG_RUNTIME_DIR=str(tmp),
           REX_SERVER="unix://%s/r.sock" % tmp)
env.pop("REX_BLOCK", None)
(tmp / "state").mkdir()
server = subprocess.Popen(["rex", "server", "run", "--listen", env["REX_SERVER"], "--state-dir", str(tmp / "state"),
                           "--restore=false"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def rx(*args):
    return subprocess.run(["rex", *args], env=env, capture_output=True, text=True, check=True).stdout


def label_of(session, block):
    def walk(node):
        if isinstance(node, dict):
            if node.get("block_id") == block and "label" in node:
                return node["label"]
            node = list(node.values())
        if isinstance(node, list):
            for child in node:
                hit = walk(child)
                if hit is not None:
                    return hit
    return walk(json.loads(rx("session", "inspect", session, "--json")))


def wait_for(check):
    for _ in range(100):
        if check():
            return True
        time.sleep(0.1)
    return False


try:
    assert wait_for(lambda: subprocess.run(["rex", "ls"], env=env, capture_output=True).returncode == 0)
    created = json.loads(rx("new", "t", "--json"))
    session, block = created["session_id"], created["initial_windows"][0]["block_ids"][0]
    default = label_of(session, block)

    def run(*cmd, stdin="", **overrides):
        subprocess.run(cmd, env={**env, "REX_BLOCK": block, **overrides}, input=stdin, text=True, check=True)

    run("agent-pane-title", "set", "Codex · task")
    assert label_of(session, block) == "Codex · task"
    run("agent-pane-title", "clear")
    assert label_of(session, block) == default, "clear returns the block to Rex's own name"
    run("agent-pane-title", "set", "x" * 200)
    assert label_of(session, block) == "x" * 80, "labels are bounded to 80 cells"
    run("agent-pane-title", "clear", REX_BLOCK="")
    assert label_of(session, block) == "x" * 80, "outside a Rex block the helper is a no-op"
    run("agent-pane-title", "clear")
    run("agent-session", "claude", "start", stdin=json.dumps({"session_id": "s1", "cwd": str(repo)}))
    assert label_of(session, block) == repo.name
    run("agent-pane-title", "set", "role · task")
    run("agent-session", "claude", "start", stdin=json.dumps({"session_id": "s1", "cwd": str(repo), "source": "compact"}))
    assert label_of(session, block) == "role · task", "a later SessionStart keeps the label"
    run("agent-session", "codex", "start", stdin=json.dumps({"session_id": "s2", "cwd": str(repo)}))
    assert label_of(session, block) == "Codex · " + repo.name, "non-default providers are prefixed"
    run("agent-pane-title", "clear")
    run("agent-session", "claude", "start", stdin=json.dumps({"session_id": "s1", "cwd": str(repo)}))
    # A detached hook from a process outside the block must not clear its identity.
    run("agent-session", "claude", "end", stdin=json.dumps({"session_id": "s1"}))
    assert label_of(session, block) == repo.name
    # The same hook run by a process that belongs to a block clears that block.
    flag = tmp / "go"
    inside = tmp / "inside.sh"
    inside.write_text('#!/bin/sh\nwhile [ ! -e "%s" ]; do sleep 0.1; done\n'
                      'printf \'{"session_id":"s1"}\' | agent-session claude end\nsleep 30\n' % flag)
    inside.chmod(0o755)
    other = json.loads(rx("split", "-b", block, "--split=right", "--shell=none", "--focus=false", "--json", "--", str(inside)))["block_ids"][0]
    subprocess.run(["agent-pane-title", "set", "inner"], env=dict(env, REX_BLOCK=other), check=True)
    assert label_of(session, other) == "inner"
    flag.touch()
    assert wait_for(lambda: label_of(session, other) != "inner"), "an end hook from inside the block clears it"
    assert label_of(session, block) == repo.name, "and leaves other blocks alone"
finally:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()
    shutil.rmtree(tmp, ignore_errors=True)
print("agent identity renames the Rex block and ignores hooks from outside it")
