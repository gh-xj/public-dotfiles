#!/usr/bin/env bash
# Compare the live home with the activated standalone Home Manager manifest.
set -euo pipefail

[ "$#" -le 1 ] || { printf 'usage: %s [home-directory]\n' "$0" >&2; exit 2; }
home_dir="${1:-$HOME}"
profile="${home_dir}/.local/state/nix/profiles/home-manager"
[ -e "$profile" ] || { printf 'no active Home Manager profile\n' >&2; exit 1; }
manifest="$(readlink -f "$profile/home-files" 2>/dev/null || true)"
[ -d "$manifest" ] || { printf 'active profile has no home-files manifest\n' >&2; exit 1; }

python3 - "$manifest" "$home_dir" <<'PY'
import os
import sys

manifest, home = sys.argv[1:]
leaves = []
for root, dirs, files in os.walk(manifest):
    for name in list(dirs):
        path = os.path.join(root, name)
        if os.path.islink(path):
            dirs.remove(name)
            leaves.append(os.path.relpath(path, manifest))
    leaves.extend(os.path.relpath(os.path.join(root, name), manifest) for name in files)

missing, drifted, unavailable, matched = [], [], [], 0
for relative in sorted(leaves):
    wanted = os.path.join(manifest, relative)
    live = os.path.join(home, relative)
    try:
        os.stat(wanted)
    except OSError:
        unavailable.append((relative, "declared"))
        continue
    if not os.path.lexists(live):
        missing.append(relative)
        continue
    try:
        os.stat(live)
        if os.path.realpath(live) == os.path.realpath(wanted):
            matched += 1
        else:
            drifted.append(relative)
    except OSError:
        unavailable.append((relative, "live"))

# Recurse below directory links: a healthy top link can hide a broken nested
# link, or files that exist live but are neither tracked nor ignored.
import subprocess
nested_broken, unowned, ignored = [], [], []
for relative in sorted(leaves):
    live = os.path.join(home, relative)
    if not (os.path.islink(live) and os.path.isdir(live)):
        continue
    target = os.path.realpath(live)
    for root, dirs, files in os.walk(target):
        for name in dirs + files:
            path = os.path.join(root, name)
            if os.path.islink(path) and not os.path.exists(path):
                nested_broken.append(os.path.join(relative, os.path.relpath(path, target)))
    if target.startswith("/nix/store"):
        continue
    # Ignored files are listed too: a directory link owns them, but no other Mac gets them.
    for found, extra in ((unowned, []), (ignored, ["--ignored", "--directory"])):
        listed = subprocess.run(["git", "-C", target, "ls-files", "-z", "--others", "--exclude-standard", *extra],
                                capture_output=True, text=True)
        if listed.returncode == 0:
            found.extend(os.path.join(relative, "" if n == "./" else n) for n in listed.stdout.split("\0")
                         if n and os.path.basename(n) != ".DS_Store")

for relative in nested_broken:
    print(f"broken nested link: {relative}", file=sys.stderr)
for relative in unowned:
    print(f"untracked in owned directory (not ignored): {relative}", file=sys.stderr)
for relative in ignored:
    print(f"ignored in owned directory (only on this Mac): {relative}", file=sys.stderr)
for relative in missing:
    print(f"missing: {relative}", file=sys.stderr)
for relative in drifted:
    print(f"drifted: {relative}", file=sys.stderr)
for relative, side in unavailable:
    print(f"unavailable {side} target: {relative}", file=sys.stderr)
if missing or drifted or unavailable or nested_broken:
    print(f"home drift: {matched}/{len(leaves)} match, {len(missing)} missing, "
          f"{len(drifted)} drifted, {len(unavailable)} unavailable", file=sys.stderr)
    raise SystemExit(1)
print(f"home matches the activated generation ({len(leaves)} declared paths)")
PY
