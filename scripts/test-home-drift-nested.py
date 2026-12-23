#!/usr/bin/env python3
"""verify-home-drift.sh must recurse below directory links."""
import os
from pathlib import Path
import subprocess
import tempfile

script = Path(__file__).with_name("verify-home-drift.sh").resolve()
git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
git_env.update(GIT_CONFIG_GLOBAL=os.devnull, XDG_CONFIG_HOME=os.devnull)


def run(home):
    return subprocess.run([str(script), str(home)], capture_output=True, text=True, env=git_env)


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    source = root / "checkout/conf"
    source.mkdir(parents=True)
    (source / "tracked.txt").write_text("x")
    subprocess.run(["git", "init", "-q", str(root / "checkout")], check=True, env=git_env)
    subprocess.run(["git", "-C", str(root / "checkout"), "add", "conf/tracked.txt"], check=True, env=git_env)
    generation = root / "gen"
    (generation / "home-files").mkdir(parents=True)
    (generation / "home-files/conf").symlink_to(source)
    home = root / "home"
    profile = home / ".local/state/nix/profiles"
    profile.mkdir(parents=True)
    (profile / "home-manager").symlink_to(generation)
    (home / "conf").symlink_to(source)

    clean = run(home)
    assert clean.returncode == 0, clean.stderr

    (source / "stray.txt").write_text("y")
    stray = run(home)
    assert stray.returncode == 0 and "untracked in owned directory (not ignored): conf/stray.txt" in stray.stderr, stray.stderr

    (root / "checkout/.gitignore").write_text("plugins/\nlocal/\n")
    (source / "plugins").mkdir()
    (source / "plugins/helper").write_text("z")
    excluded = run(home)
    assert excluded.returncode == 0 and "ignored in owned directory (only on this Mac): conf/plugins/" in excluded.stderr, excluded.stderr

    # A linked directory that is itself ignored tracks nothing and must still be named.
    (root / "checkout/local").mkdir()
    (root / "checkout/local/state").write_text("s")
    (generation / "home-files/local").symlink_to(root / "checkout/local")
    (home / "local").symlink_to(root / "checkout/local")
    whole = run(home)
    assert "(only on this Mac): local/\n" in whole.stderr, whole.stderr

    (source / "dangling").symlink_to(root / "nowhere")
    broken = run(home)
    assert broken.returncode == 1 and "broken nested link: conf/dangling" in broken.stderr, broken.stderr
print("home drift nested audit tests passed")
