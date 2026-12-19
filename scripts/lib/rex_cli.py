"""Shared Rex CLI resolver for lane and agent-pane-title (nix wrappers put this directory on PYTHONPATH)."""
import os
from pathlib import Path
import re
import shutil


def _versions(root):
    """Executables under <root>/Versions/<N>/**/rex, newest numeric version first (10 beats 9)."""
    found = []
    for v in Path(root).glob("Versions/*"):
        if re.fullmatch(r"\d+", v.name):
            found += [(int(v.name), str(p)) for p in v.glob("**/rex") if os.access(p, os.X_OK)]
    return [p for _, p in sorted(found, reverse=True)]


def find_rex(env=None):
    """Path to an executable rex, or None. PATH wins, then $REX_BIN (a file) and $REX_BIN_DIR/rex overrides
    (for a GUI-launched hook without the shell PATH), the newest bundle under $REX_APP_SUPPORT, common install dirs."""
    env = os.environ if env is None else env
    found = shutil.which("rex", path=env.get("PATH"))
    if found:
        return found
    cands = [env.get("REX_BIN"), (env.get("REX_BIN_DIR") or "") and env["REX_BIN_DIR"] + "/rex"]
    if env.get("REX_APP_SUPPORT"):
        cands += _versions(env["REX_APP_SUPPORT"])
    home = env.get("HOME") or str(Path.home())
    cands += [d + "/rex" for d in (home + "/.local/bin", "/opt/homebrew/bin", "/usr/local/bin")]
    return next((c for c in cands if c and os.access(c, os.X_OK)), None)
