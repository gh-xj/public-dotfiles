#!/usr/bin/env python3
"""Assert the generated tmux config registers plugin bindings without plugin init."""
from pathlib import Path
import subprocess
import sys
import tempfile

conf = Path(sys.argv[1]) / "home-files/.config/tmux/tmux.conf"
assert "run-shell /nix/store" not in conf.read_text(), "plugin init scripts run on server start again"
with tempfile.TemporaryDirectory(prefix="tmux-plugins-", dir="/tmp") as tmp:
    sock = ["tmux", "-S", f"{tmp}/s"]
    subprocess.run([*sock, "-f", str(conf), "new-session", "-d", "sleep 30"], check=True)
    try:
        keys = subprocess.run([*sock, "list-keys"], check=True, capture_output=True, text=True).stdout
    finally:
        subprocess.run([*sock, "kill-server"], check=False)
for table, key, needle in (("prefix", "u", "fzf-url.sh"), ("prefix", "J", "easyjump.py"),
                           ("copy-mode", "C-J", "easyjump.py"), ("copy-mode-vi", "C-J", "easyjump.py")):
    line = next((l for l in keys.splitlines() if l.split()[:4] == ["bind-key", "-T", table, key]), "")
    assert "run-shell -b" in line and needle in line, f"missing {table} {key} binding"
print("tmux plugin bindings load without plugin init scripts")
