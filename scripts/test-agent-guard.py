#!/usr/bin/env python3
"""agent-guard session-start and the agent-job wrapper."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.dont_write_bytecode = True
for name in subprocess.check_output(["git", "rev-parse", "--local-env-vars"], text=True).split():
    os.environ.pop(name, None)
repo = Path(__file__).resolve().parent.parent


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, repo / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


guard = load("guard", "scripts/agent-guard.py")
job = load("job", "scripts/agent-job.py")
control = load("control", "scripts/public-control.py")
DAY = 86400

for name, event in (("claude", "claude"), ("codex", "codex")):
    path = "config/claude/settings.json" if name == "claude" else "config/codex/hooks.json"
    commands = [h["command"] for entry in json.loads((repo / path).read_text())["hooks"]["SessionStart"] for h in entry["hooks"]]
    bin_dir = '"$HOME/.local/bin/'
    resume = [f'{bin_dir}agent-rex-resume"' + (" codex" if name == "codex" else "")]
    assert commands == [f'{bin_dir}agent-session" {event} start', f'{bin_dir}agent-guard" session-start', *resume], commands
print("Claude and Codex run agent-guard session-start after agent-session")

for command in ("brew bundle cleanup --file Brewfile --force", "brew bundle cleanup --file=x",
                "HOMEBREW_NO_AUTO_UPDATE=1 brew bundle cleanup", "env FOO=1 brew bundle --file x cleanup",
                "sudo -u someone brew bundle cleanup", "cd a && brew bundle install --force-cleanup",
                "true; /opt/homebrew/bin/brew bundle upgrade --force-cleanup", "echo hi\nbrew bundle cleanup",
                "brew bundle --force-cleanup", "brew bundle --file x --force-cleanup"):
    assert guard.destructive_brew(command), command
for command in ("brew bundle check", "FOO=1 brew bundle check", "brew bundle install", "brew bundle cleanup --help",
                "brew bundle cleanup -h", "brew bundle cleanup --dry-run", "brew bundle dump", "brew list --cask", "brew bundle --file x",
                "echo 'brew bundle cleanup'", "git log --grep 'brew bundle cleanup'"):
    assert not guard.destructive_brew(command), command
blocked = subprocess.run([sys.executable, str(repo / "scripts/agent-guard.py"), "pre-tool"],
                         input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "brew bundle cleanup --file Brewfile --force"}}),
                         capture_output=True, text=True)
assert blocked.returncode == 2 and "brew bundle cleanup" in blocked.stderr, blocked
assert guard.masks_gate_status("task check | tail -40")
assert guard.masks_gate_status("go test ./... 2>&1 | tail -80")
assert guard.masks_gate_status("cd fixtures && npm run typecheck | tee check.log")
assert guard.masks_gate_status("printf ok; cargo clippy |& /usr/bin/head")
assert not guard.masks_gate_status("git log | head")
assert not guard.masks_gate_status("printf '%s\\n' 'task check | tail'")
assert not guard.masks_gate_status("cat <<'TEXT'\ntask check | tail\nTEXT")
assert not guard.masks_gate_status("set -o pipefail; task check | tail")
assert not guard.masks_gate_status("task check > gate.log && git diff | tail")
assert not guard.masks_gate_status("task check | tail 'unclosed")
for name, key in (("Bash", "command"), ("exec_command", "cmd")):
    result = subprocess.run([sys.executable, str(repo / "scripts/agent-guard.py"), "pre-tool"],
                            input=json.dumps({"tool_name": name, "tool_input": {key: "task check | tail"}}),
                            capture_output=True, text=True)
    assert result.returncode == 2 and "pipefail" in result.stderr
print("agent-guard blocks simple masked verification and keeps read-only inspection pipelines")

# Synthetic keys, joined at run time so this file holds no key-shaped string.
for kind, text, code in (("GitHub", "gh" + "p_" + "A" * 36, 2), ("Slack", "xo" + "xb-" + "1" * 12 + "-" + "D" * 24, 2),
                         ("Google", "AI" + "za" + "E" * 35, 2), ("short Slack prefix", "xo" + "xb-docs", 0),
                         ("short Google prefix", "AI" + "zaExample", 0)):
    result = subprocess.run([sys.executable, str(repo / "scripts/agent-guard.py"), "pre-tool"],
                            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo " + text}}),
                            capture_output=True, text=True)
    assert result.returncode == code and text not in result.stderr, (kind, result.returncode)
print("agent-guard blocks GitHub, Slack and Google key shapes without echoing them")

with tempfile.TemporaryDirectory(prefix="agent-guard-") as tmp:
    root = Path(tmp).resolve()
    link = root / "localtime"
    link.symlink_to("/var/db/timezone/zoneinfo/America/Los_Angeles")
    assert guard.tz_line({}, link) is None
    assert guard.tz_line({"TZ": "America/Los_Angeles"}, link) is None
    assert guard.tz_line({"TZ": ":/usr/share/zoneinfo/America/Los_Angeles"}, link) is None
    line = guard.tz_line({"TZ": "Asia/Shanghai"}, link)
    assert line.startswith("TZ=Asia/Shanghai but system zone is America/Los_Angeles;") and "env -u TZ" in line, line
    print("session-start names a TZ that differs from the system zone")

    work = root / "work repo"
    work.mkdir()
    git_env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
    def git(*args):
        subprocess.run(["git", "-C", str(work), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       check=True, capture_output=True, env=git_env)
    git("init", "-q")
    for name in ("tracked", "moved", "gone"):
        (work / name).write_text("one\n")
    git("add", "-A")
    git("commit", "-q", "-m", "base")
    now = time.time()
    assert guard.dirty_line(str(work), now, 7) is None, "a clean repo is silent"
    assert guard.dirty_line(str(root), now, 7) is None, "outside a repo is silent"
    (work / "tracked").write_text("two\n")
    (work / "new file").write_text("x\n")
    (work / "gone").unlink()
    git("mv", "moved", "renamed")
    assert guard.dirty_line(str(work), now, 7) is None, "fresh edits are silent"
    os.utime(work / "new file", (now - 56.5 * DAY, now - 56.5 * DAY))
    assert guard.dirty_line(str(work / ".git" / ".."), now, 7) == "work repo: 4 uncommitted paths, oldest 56 days. Commit or ask xj."
    assert guard.dirty_line(str(work), now, 60) is None
    os.environ["AGENT_GUARD_DIRTY_DAYS"] = "90"
    assert guard.dirty_line(str(work), now) is None, "the threshold is overridable"
    del os.environ["AGENT_GUARD_DIRTY_DAYS"]
    print("session-start reports uncommitted paths older than the threshold, counting renames once")

    home = root / "home"
    assert guard.jobs_line(home, 3600) is None, "no jobs directory is silent"
    jobs = home / ".local/state/public-dotfiles/jobs"
    jobs.mkdir(parents=True)
    (jobs / "fine.json").write_text(json.dumps({"ok": True, "at": 1000, "expires": 5000}))
    assert guard.jobs_line(home, 3600) is None
    for name, body in {"late": {"ok": True, "at": 1000, "expires": 2000}, "odd": {"ok": True},
                       "broke": {"ok": False, "at": 1000, "expires": 5000, "detail": "exit 1 in 12s"}}.items():
        (jobs / (name + ".json")).write_text(json.dumps(body))
    (jobs / "torn.json").write_text("{")
    line = guard.jobs_line(home, 3600)
    assert line == ("scheduled jobs need attention: broke failed (exit 1 in 12s), late stale (0d since last run), "
                    "odd unreadable, torn unreadable. Records: ~/.local/state/public-dotfiles/jobs/"), line
    flagged = {name for name, item in control.job_outcomes(home, now=3600).items() if item["state"] != "ok"}
    assert flagged == {"broke", "late", "odd", "torn"}, "the hook and doctor agree on which jobs are findings"
    print("session-start reports failed, stale and unreadable job records exactly as doctor classifies them")

    def session(cwd, stdin, **env):
        clean = {k: v for k, v in os.environ.items() if k not in ("TZ", "AGENT_GUARD_DIRTY_DAYS")}
        return subprocess.run([sys.executable, str(repo / "scripts/agent-guard.py"), "session-start"], input=stdin, cwd=cwd,
                              capture_output=True, text=True, timeout=20, env=dict(clean, HOME=str(home), **env))
    for name in ("late", "odd", "broke", "torn"):
        (jobs / (name + ".json")).unlink()
    (jobs / "fine.json").write_text(json.dumps({"ok": True, "at": int(now), "expires": int(now) + DAY}))
    quiet = root / "quiet"
    quiet.mkdir()
    result = session(quiet, json.dumps({"cwd": str(quiet), "session_id": "s"}))
    assert (result.returncode, result.stdout, result.stderr) == (0, "", ""), result
    (jobs / "broke.json").write_text('{"ok":false,"at":1,"expires":2,"detail":"x"}\n')
    result = session(quiet, json.dumps({"cwd": str(work)}), TZ="Mars/Olympus")
    lines = result.stdout.splitlines()
    assert result.returncode == 0 and len(lines) == 3 and all(l.startswith("agent-guard: session: ") for l in lines), result
    assert "TZ=Mars/Olympus" in lines[0] and lines[1].startswith("agent-guard: session: work repo: 4 ") and "broke failed (x)" in lines[2]
    result = session(work, "not json", PATH="/nonexistent")
    assert result.returncode == 0 and result.stdout.count("\n") == 1 and result.stderr == "", "a broken check costs only itself"
    print("session-start is silent when all is well, prints one tagged line per finding and always exits 0")

    # agent-job
    assert [job.seconds(text) for text in ("90", "30s", "45m", "2h", "8d")] == [90, 30, 2700, 7200, 691200]
    assert job.parse(["n", "--expires", "8d", "--timeout", "45m", "--", "cmd", "--", "-x"]) == ("n", 691200, 2700, ["cmd", "--", "-x"])
    assert job.parse(["n", "--", "cmd"]) == ("n", 2 * DAY, None, ["cmd"])
    for bad in (["--", "cmd"], ["n"], ["n", "--"], ["../n", "--", "cmd"], ["n", "--timeout", "soon", "--", "cmd"],
                ["n", "--timeout", "0", "--", "cmd"], ["n", "--bogus", "1", "--", "cmd"], ["n", "--expires", "--", "cmd"]):
        try:
            job.parse(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")

    def agent_job(*args, **env):
        started = time.time()
        result = subprocess.run([sys.executable, str(repo / "scripts/agent-job.py"), *args], capture_output=True, text=True,
                                timeout=60, env=dict(os.environ, HOME=str(home), **env))
        return result, started
    def outcome(name):
        text = (jobs / (name + ".json")).read_text()
        value = json.loads(text)
        assert text == json.dumps(value, separators=(",", ":")) + "\n" and list(value) == ["ok", "at", "expires", "detail"], text
        assert not list(jobs.glob(".*")), "no temporary file is left behind"
        return value
    (jobs / "broke.json").unlink()

    result, started = agent_job("good", "--expires", "8d", "--", "/bin/sh", "-c", 'echo "tz=${TZ-unset}"; echo err >&2', TZ="Asia/Shanghai")
    assert (result.returncode, result.stdout, result.stderr) == (0, "tz=unset\n", "err\n"), result
    value = outcome("good")
    assert value["ok"] is True and value["detail"] == "exit 0 in 0s" and value["expires"] - value["at"] == 8 * DAY
    assert int(started) <= value["at"] <= time.time()
    assert '"ok":false' not in (jobs / "good.json").read_text(), "shell writers grep this literal"
    print("agent-job strips TZ, passes output through and records success")

    result, _ = agent_job("bad", "--", "/bin/sh", "-c", "exit 3")
    assert result.returncode == 3 and outcome("bad")["ok"] is False and outcome("bad")["detail"] == "exit 3 in 0s"
    assert '"ok":false' in (jobs / "bad.json").read_text()
    result, _ = agent_job("absent", "--", str(root / "no-such-command"))
    assert result.returncode == 127 and outcome("absent")["detail"] == "exit 127 in 0s" and "cannot run" in result.stderr
    result, _ = agent_job("killed", "--", "/bin/sh", "-c", "kill -TERM $$")
    assert result.returncode == 143 and outcome("killed")["detail"] == "exit 143 in 0s"
    result, _ = agent_job("--", "true")
    assert result.returncode == 2 and "Usage:" in result.stderr and not (jobs / "true.json").exists()
    print("agent-job exits with the command's code and records failures")

    pidfile = root / "grandchild.pid"
    result, started = agent_job("slow", "--timeout", "1s", "--", "/bin/sh", "-c", f'sleep 60 & echo $! > "{pidfile}"; wait')
    assert result.returncode == 124 and time.time() - started < 8, result
    value = outcome("slow")
    assert value["ok"] is False and value["detail"] == "timeout after 1s"
    grandchild = int(pidfile.read_text())
    for _ in range(50):
        try:
            os.kill(grandchild, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        raise AssertionError("a timeout must end the whole process group")
    print("agent-job enforces its timeout on the whole process group and exits 124")

    states = control.job_outcomes(home)
    assert {name: item["state"] for name, item in states.items()} == {
        "absent": "failed", "bad": "failed", "fine": "ok", "good": "ok", "killed": "failed", "slow": "failed"}, states
    assert control.job_outcomes(home, now=time.time() + 9 * DAY)["good"]["state"] == "stale"
    line = guard.jobs_line(home)
    assert "good" not in line and "slow failed (timeout after 1s)" in line, line
    print("agent-job records round-trip through doctor's reader and the session-start hook")

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    watched, rules, state = root / "watched", root / "rules", root / "state"
    watched.mkdir(), rules.mkdir()
    for argv in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x"]):
        subprocess.run(["git", "-C", str(watched), *argv], check=True)
    (rules / "after-commit.json").write_text(json.dumps({"repos": [str(watched)], "run": ["/bin/echo", "noted"]}))
    env = {**os.environ, "AGENT_GUARD_RULES": str(rules), "XDG_STATE_HOME": str(state)}

    def after(command, cwd=root):
        r = subprocess.run([sys.executable, str(repo / "scripts/agent-guard.py"), "after-commit"], env=env, text=True,
                           capture_output=True, input=json.dumps({"cwd": str(cwd), "tool_input": {"command": command}}))
        assert r.returncode == 0, r
        return r.stdout

    assert after("git status", watched) == "" and after("git commit -m x") == ""
    assert f"noted {watched}" in after(f"git -C {watched} commit -m x")
    assert after("git commit -m x", watched) == "", "one commit is reported once"
    assert (state / "agent-guard/after-commit.log").read_text().count("reminded") == 1
    print("agent-guard after-commit reminds once per commit, only in listed repos")
