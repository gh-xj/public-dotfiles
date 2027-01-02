#!/usr/bin/env python3
import importlib.util
import json
import os
from pathlib import Path
import py_compile
import subprocess
import sys
import tempfile

script = Path(__file__).resolve().parent / "agent-handoff.py"
with tempfile.TemporaryDirectory() as tmp:
    py_compile.compile(str(script), cfile=str(Path(tmp) / "x.pyc"), doraise=True)
env = {k: v for k, v in os.environ.items() if k != "REX_BLOCK"}
run = lambda *a: subprocess.run([sys.executable, "-I", str(script), *a], capture_output=True, text=True, env=env)
assert run("--why", "x").returncode == 2, "a command is required"
assert run("--why", "x", "--", "a\nb").returncode == 2, "multi-line parts are rejected"
out = run("--why", "x", "--", "true")
assert out.returncode and "REX_BLOCK" in out.stderr, "outside Rex it must fail loudly, not hang"

# The pane script itself: a narrow server PATH still finds tools from the fixed directories.
spec = importlib.util.spec_from_file_location("handoff", script)
handoff = importlib.util.module_from_spec(spec)
spec.loader.exec_module(handoff)
with tempfile.TemporaryDirectory() as tmp:
    tool = Path(tmp) / ".local/bin/handoff-probe"
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\n")
    tool.chmod(0o755)
    status = Path(tmp) / "status.json"
    pane = handoff.PANE.replace("vared -p '%# ' line; typed=$?", "true; typed=$?").replace("read -k1", "")
    assert pane.count("true; typed=$?") == 1, "the prompt line moved; the pane would wait for input"
    shown = subprocess.run(["zsh", "-f", "-c", pane, "zsh", "banner", "handoff-probe", "", str(status), "d2h5"],
                           env={"HOME": tmp, "PATH": "/usr/bin:/bin"}, capture_output=True, check=True, text=True).stdout
    blocked = shown.index("\x1b]7501;state=blocked:kind=permission:app=agent-handoff:msg=d2h5\x1b\\")
    assert blocked < shown.index("\x1b]7501;state=clear\x1b\\"), "blocked while waiting, cleared before it runs"
    assert json.loads(status.read_text())["exit"] == 0, status.read_text()
    assert handoff.started_marker(status).exists(), "an accepted line leaves the started marker"

    # A closed pane: never started is abandoned, started is interrupted; a timeout splits the same way.
    handoff.rex = lambda *a: subprocess.CompletedProcess(a, 1, "", "")
    gone = Path(tmp) / "gone.json"
    assert handoff.wait(gone, "b", 5)["state"] == "abandoned"
    assert handoff.wait(gone, "b", 0)["state"] == "timeout"
    handoff.started_marker(gone).touch()
    assert handoff.wait(gone, "b", 5)["state"] == "interrupted"
    assert handoff.wait(gone, "b", 0)["state"] == "running"
