#!/usr/bin/env python3
"""Keep an installed vendor CLI's skills in sync with declarative local edits."""
import argparse
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

REQUIRED_EDIT = ("skill", "file", "pattern", "replace", "why")


def expand(value):
    return Path(os.path.expandvars(os.path.expanduser(value)))


def tree_files(root):
    return {str(p.relative_to(root)): p for p in sorted(root.rglob("*")) if p.is_file()}


def tree_hash(root):
    digest = hashlib.sha256()
    for name, path in tree_files(root).items():
        digest.update(name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()


def validate(cli):
    for index, edit in enumerate(cli.get("edits", [])):
        missing = [key for key in REQUIRED_EDIT if not isinstance(edit.get(key), str) or (key != "replace" and not edit[key].strip())]
        if missing:
            raise SystemExit(f"{cli['name']}: edit #{index} missing {', '.join(missing)} (every edit needs a why)")
        try:
            re.compile(edit["pattern"], re.M)
        except re.error as error:
            raise SystemExit(f"{cli['name']}: edit #{index} has an invalid pattern: {error}")
    for key in ("name", "skills", "local_dir"):
        if not cli.get(key):
            raise SystemExit(f"cli entry missing {key}")
    if not (cli.get("source_dir") or (cli.get("git_url") and cli.get("tag"))):
        raise SystemExit(f"{cli['name']}: set source_dir (installed package) or git_url with tag")


def state_path(cli, state_dir):
    return state_dir / f"{cli['name']}.json"


def load_state(cli, state_dir):
    path = state_path(cli, state_dir)
    return json.loads(path.read_text()) if path.exists() else {}


def installed_version(cli):
    command = cli.get("version_command")
    if not command:
        return None
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


def synced_skills(cli):
    """Only skills that already exist locally are synced; local-only skills are never touched."""
    local = expand(cli["local_dir"])
    return [skill for skill in cli["skills"] if (local / skill).is_dir()]


def stage(cli, source, staging):
    """Copy upstream skills into staging and apply the declarative edits."""
    for skill in synced_skills(cli):
        if not (source / skill).is_dir():
            print(f"{cli['name']}: {skill} is not in the upstream tree; skipped", file=sys.stderr)
            continue
        shutil.copytree(source / skill, staging / skill)
    for edit in cli.get("edits", []):
        target = staging / edit["skill"] / edit["file"]
        if not target.exists():
            continue
        text = target.read_text()
        new, count = re.subn(edit["pattern"], edit["replace"], text, flags=re.M)
        if not count:
            raise SystemExit(f"{cli['name']}: edit for {edit['skill']}/{edit['file']} matched nothing ({edit['why']})")
        target.write_text(new)


def fetch(cli, scratch):
    if cli.get("source_dir"):
        source = expand(cli["source_dir"])
        if not source.is_dir():
            raise SystemExit(f"{cli['name']}: source_dir {source} does not exist")
        return source
    checkout = scratch / "upstream"
    subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", cli["tag"], cli["git_url"], str(checkout)], check=True)
    return checkout / cli.get("git_subdir", "skills")


def diff_stat(local, staged):
    names = sorted(set(tree_files(local)) | set(tree_files(staged)))
    lines, changed = [], 0
    for name in names:
        old = (local / name).read_text(errors="replace").splitlines() if (local / name).exists() else []
        new = (staged / name).read_text(errors="replace").splitlines() if (staged / name).exists() else []
        delta = list(difflib.unified_diff(old, new, lineterm="", n=0))
        plus = sum(1 for line in delta if line.startswith("+") and not line.startswith("+++"))
        minus = sum(1 for line in delta if line.startswith("-") and not line.startswith("---"))
        if plus or minus:
            changed += 1
            lines.append(f"  {name} | +{plus} -{minus}")
    return changed, lines


def status(cli, state_dir):
    local, state = expand(cli["local_dir"]), load_state(cli, state_dir)
    print(f"{cli['name']}: installed={installed_version(cli) or 'unknown'} tag={cli.get('tag') or 'n/a'} baseline={state.get('tag', 'none')}")
    for skill in cli["skills"]:
        if not (local / skill).is_dir():
            print(f"  {skill}: not installed locally (skipped)")
            continue
        recorded = state.get("skills", {}).get(skill)
        now = tree_hash(local / skill)
        print(f"  {skill}: " + ("no baseline" if not recorded else "clean" if recorded == now else "modified since baseline"))
    for shadow in cli.get("shadow_dirs", []):
        for skill in cli["skills"]:
            if (expand(shadow) / skill).exists():
                print(f"  {skill}: duplicate shadow copy in {shadow}")


def sync(cli, state_dir, apply, force):
    local, state = expand(cli["local_dir"]), load_state(cli, state_dir)
    with tempfile.TemporaryDirectory(prefix="skill-sync-") as tmp:
        scratch = Path(tmp)
        staging = scratch / "staged"
        staging.mkdir()
        stage(cli, fetch(cli, scratch), staging)
        staged = sorted(path.name for path in staging.iterdir())
        total = 0
        for skill in staged:
            changed, lines = diff_stat(local / skill, staging / skill)
            total += changed
            print(f"{skill}: {changed} file(s) differ")
            print("\n".join(lines))
            recorded = state.get("skills", {}).get(skill)
            if apply and changed and recorded and recorded != tree_hash(local / skill) and not force:
                raise SystemExit(f"{skill} was modified locally since the baseline; rerun with --force to overwrite")
        if not apply:
            print("dry run: nothing written (use --apply)")
            return
        hashes = dict(state.get("skills", {}))
        for skill in staged:
            shutil.rmtree(local / skill)
            shutil.copytree(staging / skill, local / skill)
            hashes[skill] = tree_hash(local / skill)
        state_dir.mkdir(parents=True, exist_ok=True)
        state_path(cli, state_dir).write_text(json.dumps({"tag": cli.get("tag"), "version": installed_version(cli), "skills": hashes}, indent=2) + "\n")
        print(f"applied {len(staged)} skill(s); baseline recorded")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("status", "sync"))
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path,
                        default=Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "public-dotfiles/skill-sync")
    parser.add_argument("--only", help="limit to one CLI name")
    parser.add_argument("--apply", action="store_true", help="write synced skills and record the baseline (default is a dry run)")
    parser.add_argument("--force", action="store_true", help="overwrite skills modified locally since the baseline")
    args = parser.parse_args(argv)
    clis = [cli for cli in json.loads(args.config.read_text()).get("clis", []) if not args.only or cli.get("name") == args.only]
    for cli in clis:
        validate(cli)
    for cli in clis:
        status(cli, args.state_dir) if args.command == "status" else sync(cli, args.state_dir, args.apply, args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
