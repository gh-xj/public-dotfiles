#!/usr/bin/env python3
"""Block-local agent identity: the Rex block label. Cache is runtime state, never repository data."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unicodedata


def rex_bin():
    """Rex CLI for hooks that may run without the shell PATH; falls back silently to the bare name."""
    found = shutil.which("rex")
    if found:
        return found
    for d in (os.getenv("REX_BIN_DIR"), str(Path.home() / ".local/bin"), "/opt/homebrew/bin", "/usr/local/bin"):
        if d and os.access(d + "/rex", os.X_OK):
            return d + "/rex"
    return "rex"


def main():
    block, server = os.getenv("REX_BLOCK", ""), os.getenv("REX_SERVER", "")
    if not block:
        return
    if len(sys.argv) < 2 or sys.argv[1] not in ("set", "clear"):
        raise SystemExit("usage: agent-pane-title set <label> | clear")
    label = ""
    if sys.argv[1] == "set":
        if len(sys.argv) != 3:
            raise SystemExit("set requires one label")
        width = 0
        for char in sys.argv[2]:
            if unicodedata.category(char).startswith("C"):
                continue
            cells = 0 if unicodedata.combining(char) else (2 if unicodedata.east_asian_width(char) in ("W", "F") else 1)
            if width + cells > 80:
                break
            label += char
            width += cells
        label = label.strip()
    root = Path(os.getenv("XDG_RUNTIME_DIR", str(Path.home() / ".cache"))) / "agent-pane-title"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    cache = root / hashlib.sha256((server + block).encode()).hexdigest()
    # Serialize statusline and hook writers for this exact server/block.
    with open(str(cache) + ".lock", "a") as lock:
        os.chmod(lock.name, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            old = json.loads(cache.read_text())
        except (OSError, ValueError):
            old = {"label": "", "native": ""}

        def rename(text):
            subprocess.run([rex_bin(), "block", "rename", block, text], check=True, capture_output=True)

        if old["label"] == label:
            return
        if label:
            if old["label"]:
                native = old["native"]
            else:
                shown = subprocess.run([rex_bin(), "block", "inspect", block, "--json"], capture_output=True, text=True)
                native = json.loads(shown.stdout)["block"]["label"] if shown.returncode == 0 else ""
            rename(label)
        else:
            native = ""
            rename(old["native"])  # An empty name returns the block to Rex's default.
        cache.write_text(json.dumps({"label": label, "native": native}))
        cache.chmod(0o600)


if __name__ == "__main__":
    main()
