#!/usr/bin/env python3
"""Build a macOS app from its open-source release, sign it locally and install it.

One recipe per app in config/source-apps/<name>.json; see docs/source-apps.md.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

RECIPES = Path(__file__).resolve().parent.parent / "config/source-apps"
IDENTITY = "Local Source Apps"
HOME = Path.home()
APPS = Path("/Applications")
XCODE = Path("/Applications/Xcode.app/Contents/Developer")


def run(*command, **kwargs):
    return subprocess.run(command, check=True, **kwargs)


def output(*command):
    return subprocess.run(command, capture_output=True, text=True).stdout


def work_dir(name):
    return HOME / ".local/share/source-apps" / name


def version_of(app):
    info = app / "Contents/Info.plist"
    if not info.is_file():
        return None
    return output("plutil", "-extract", "CFBundleShortVersionString", "raw", str(info)).strip() or None


def latest_tag(recipe):
    url = f"https://api.github.com/repos/{recipe['github']}/releases/latest"
    with urllib.request.urlopen(url, timeout=15) as response:
        return json.load(response)["tag_name"]


def requirement(app):
    """The designated requirement macOS privacy grants are bound to."""
    lines = output("codesign", "-d", "-r-", str(app)).splitlines()
    return next((line for line in lines if "designated" in line), "")


def ensure_identity():
    """Create the self-signed code signing identity once, so grants survive upgrades."""
    if f'"{IDENTITY}"' in output("security", "find-identity", "-p", "codesigning"):
        return
    with tempfile.TemporaryDirectory() as directory:
        key, cert = Path(directory, "key.pem"), Path(directory, "cert.pem")
        run("/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650",
            "-subj", f"/CN={IDENTITY}", "-addext", "extendedKeyUsage=critical,codeSigning",
            "-addext", "keyUsage=critical,digitalSignature",
            "-keyout", str(key), "-out", str(cert), stderr=subprocess.DEVNULL)
        keychain = str(HOME / "Library/Keychains/login.keychain-db")
        run("security", "import", str(key), "-k", keychain, "-T", "/usr/bin/codesign")
        run("security", "import", str(cert), "-k", keychain)


def build(name, recipe, tag):
    env = dict(os.environ)
    if XCODE.is_dir():
        env.setdefault("DEVELOPER_DIR", str(XCODE))
    missing = [tool for tool in recipe["needs"] if not shutil.which(tool)]
    if missing:
        sys.exit(f"missing build tools: {', '.join(missing)}")
    if subprocess.run(["xcodebuild", "-version"], env=env, capture_output=True).returncode:
        sys.exit("xcodebuild does not run: install Xcode and accept its license")
    preflight = recipe.get("preflight")
    if preflight and subprocess.run(preflight["command"], shell=True, env=env, capture_output=True).returncode:
        sys.exit(f"missing build component; run: {preflight['fix']}")
    source = work_dir(name) / "src"
    if not (source / ".git").is_dir():
        run("git", "clone", "--quiet", f"https://github.com/{recipe['github']}.git", str(source))
    run("git", "-C", str(source), "fetch", "--quiet", "--tags", "--force")
    run("git", "-C", str(source), "checkout", "--quiet", "--force", f"refs/tags/{tag}")
    log = work_dir(name) / "build.log"
    print(f"building {name} {tag}; log: {log}", flush=True)
    with log.open("w") as handle:
        result = subprocess.run(recipe["build"], shell=True, cwd=source, env=env,
                                stdout=handle, stderr=subprocess.STDOUT)
    if result.returncode:
        sys.exit(f"build failed (exit {result.returncode}); see {log}")
    for leftover in recipe.get("leftovers", []):
        shutil.rmtree(HOME / leftover, ignore_errors=True)
    ensure_identity()
    product = source / recipe["product"]
    run("codesign", "--force", "--deep", "--preserve-metadata=entitlements,flags",
        "--sign", IDENTITY, str(product))
    run("codesign", "--verify", "--deep", "--strict", str(product))
    return product


def quit_app(app):
    pattern = f"{app}/Contents/MacOS/"
    if not output("pgrep", "-f", pattern):
        return
    subprocess.run(["pkill", "-f", pattern])
    for _ in range(50):
        if not output("pgrep", "-f", pattern):
            return
        time.sleep(0.2)
    sys.exit(f"{app.name} is still running; quit it and retry")


def install(name, recipe, product):
    target = APPS / recipe["app"]
    previous = work_dir(name) / "previous"
    quit_app(target)
    old_requirement = requirement(target) if target.exists() else ""
    if target.exists():
        shutil.rmtree(previous, ignore_errors=True)
        previous.mkdir(parents=True)
        for entry in recipe.get("data", []):
            if (HOME / entry).exists():
                # -c clones on APFS: no extra space until the files diverge.
                run("/bin/cp", "-cR", str(HOME / entry), str(previous / Path(entry).name))
        shutil.move(str(target), str(previous / recipe["app"]))
    run("ditto", str(product), str(target))
    finish(recipe, target, old_requirement)
    print(f"installed {name} {version_of(target)}; previous copy: {previous}")


def rollback(name, recipe):
    target = APPS / recipe["app"]
    kept = work_dir(name) / "previous" / recipe["app"]
    if not kept.exists():
        sys.exit("no previous copy to roll back to")
    quit_app(target)
    old_requirement = requirement(target) if target.exists() else ""
    aside = kept.with_name("rolled-back-" + recipe["app"])
    shutil.rmtree(aside, ignore_errors=True)
    if target.exists():
        shutil.move(str(target), str(aside))
    shutil.move(str(kept), str(target))
    finish(recipe, target, old_requirement)
    print(f"restored {name} {version_of(target)}; app data was left as is, its backup is in {kept.parent}")


def finish(recipe, target, old_requirement):
    if old_requirement and old_requirement != requirement(target):
        # A new signer makes the old grants unusable while still listed as on.
        subprocess.run(["tccutil", "reset", "All", recipe["bundle_id"]])
        print("signer changed: grant the app its macOS permissions again")
    subprocess.run(["open", "-g", str(target)])


def check(names):
    """One line per source-built app with a newer release; never fails a caller."""
    for name in names:
        if not (work_dir(name) / "src").is_dir():
            continue
        recipe = json.loads((RECIPES / f"{name}.json").read_text())
        installed = version_of(APPS / recipe["app"])
        try:
            latest = latest_tag(recipe).lstrip("v")
        except (OSError, ValueError, KeyError):
            print(f"info: {name}: could not look up the latest release")
            continue
        if installed != latest:
            print(f"info: {name} {installed} installed, {latest} released: scripts/source-app.py upgrade {name}")


def main():
    names = sorted(path.stem for path in RECIPES.glob("*.json"))
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=["check", "build", "upgrade", "rollback"])
    parser.add_argument("name", nargs="?", choices=names)
    parser.add_argument("--tag", help="release tag to build instead of the latest")
    args = parser.parse_args()
    if args.action == "check":
        return check([args.name] if args.name else names)
    if not args.name:
        parser.error(f"{args.action} needs an app name: {', '.join(names)}")
    recipe = json.loads((RECIPES / f"{args.name}.json").read_text())
    if args.action == "rollback":
        return rollback(args.name, recipe)
    work_dir(args.name).mkdir(parents=True, exist_ok=True)
    product = build(args.name, recipe, args.tag or latest_tag(recipe))
    if args.action == "upgrade":
        install(args.name, recipe, product)


if __name__ == "__main__":
    main()
