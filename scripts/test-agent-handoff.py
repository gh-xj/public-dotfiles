#!/usr/bin/env python3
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
