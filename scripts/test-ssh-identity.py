#!/usr/bin/env python3
"""Exercise ssh-identity.py and remote-attach.py with a temporary HOME and synthetic names."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
here = Path(__file__).parent
ident = here / "ssh-identity.py"


def run(home, *args):
    env = {**os.environ, "HOME": str(home)}
    return subprocess.run([sys.executable, str(ident), *args], env=env, capture_output=True, text=True)


with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    ssh = home / ".ssh"
    cfg = ssh / "config"
    key = ssh / "id_ed25519_git_box1"

    r = run(home, "add", "git", "box1", "--dry-run")
    assert r.returncode == 0 and "dry-run" in r.stdout and not ssh.exists(), r
    r = run(home, "add", "git", "../x")
    assert r.returncode != 0 and not ssh.exists()

    r = run(home, "add", "git", "box1", "--user", "alice", "--hostname", "box1.example.test")
    assert r.returncode == 0, r.stderr
    assert key.exists() and Path(f"{key}.pub").exists() and oct(key.stat().st_mode)[-3:] == "600"
    secret = key.read_text()
    assert secret not in r.stdout + r.stderr
    text = cfg.read_text()
    assert "Host git-box1" in text and "HostName box1.example.test" in text
    assert text.count("BEGIN public-dotfiles ssh-identity git-box1") == 1

    # Idempotent: key reused and config unchanged.
    r = run(home, "add", "git", "box1", "--user", "alice", "--hostname", "box1.example.test")
    assert r.returncode == 0 and "reuse existing key" in r.stdout
    assert key.read_text() == secret and cfg.read_text() == text

    # Differing managed block is refused and nothing changes.
    r = run(home, "add", "git", "box1", "--user", "bob", "--hostname", "box1.example.test")
    assert r.returncode == 2 and "differs" in r.stderr and cfg.read_text() == text

    # Unmanaged Host with the same alias is refused.
    cfg.write_text("Host ci-box2\n  HostName other.example.test\n")
    r = run(home, "add", "ci", "box2")
    assert r.returncode == 2 and "unmanaged" in r.stderr
    assert not (ssh / "id_ed25519_ci_box2").exists() and cfg.read_text().startswith("Host ci-box2")

    # Existing private key without .pub is never overwritten.
    stray = ssh / "id_ed25519_ci_box3"
    stray.write_text("stray")
    r = run(home, "add", "ci", "box3")
    assert r.returncode == 2 and stray.read_text() == "stray"

    # Existing key pair is reused, not regenerated; foreign config is preserved.
    cfg.write_text("Host keep\n  HostName keep.example.test\n")
    r = run(home, "add", "git", "box1", "--user", "alice", "--hostname", "box1.example.test")
    assert r.returncode == 0 and "reuse existing key" in r.stdout and key.read_text() == secret
    assert cfg.read_text().startswith("Host keep\n  HostName keep.example.test\n\n# BEGIN")

    # Remove: dry-run changes nothing; real remove keeps key and foreign config.
    before = cfg.read_text()
    assert run(home, "remove", "git", "box1", "--dry-run").returncode == 0 and cfg.read_text() == before
    r = run(home, "remove", "git", "box1")
    assert r.returncode == 0 and cfg.read_text() == "Host keep\n  HostName keep.example.test\n"
    assert key.exists()
    r = run(home, "remove", "git", "box1", "--delete-key")
    assert r.returncode == 0 and not key.exists() and not Path(f"{key}.pub").exists()

# remote-attach gate
spec = importlib.util.spec_from_file_location("remote_attach", here / "remote-attach.py")
ra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ra)
assert ra.gate(None, 1, tty=False) == 2
assert ra.gate(["true"], 1, tty=True) == 0
assert ra.gate(None, 1, tty=True) == 0
assert ra.gate(["false"], 1, tty=True) == 3
assert ra.gate(["sleep", "5"], 0.2, tty=True) == 3
assert ra.gate(["/nonexistent-cmd"], 1, tty=True) == 3
r = subprocess.run([sys.executable, str(here / "remote-attach.py"), "--", "true"],
                   stdin=subprocess.DEVNULL, capture_output=True, text=True)
assert r.returncode == 2
print("ssh-identity tests passed")
