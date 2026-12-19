#!/usr/bin/env python3
"""Per-service SSH identity bootstrap: one ed25519 key and one managed Host block.

  ssh-identity.py add SERVICE HOST [--user U] [--hostname H] [--dry-run]
  ssh-identity.py remove SERVICE HOST [--delete-key] [--dry-run]

Alias is `SERVICE-HOST`; key is ~/.ssh/id_ed25519_SERVICE_HOST. An existing key is
reused, never overwritten. A managed block that differs from the desired one, or an
unmanaged `Host` entry with the same alias, is refused. Key material is never
printed and no passphrase is read or captured; ssh-keygen only runs for a new key.
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._]*$")


def ssh_dir():
    return Path(os.environ.get("HOME", str(Path.home()))) / ".ssh"


def render(alias, hostname, user, key):
    lines = [f"# BEGIN public-dotfiles ssh-identity {alias}", f"Host {alias}",
             f"  HostName {hostname}"]
    if user:
        lines.append(f"  User {user}")
    lines += [f"  IdentityFile {key}", "  IdentitiesOnly yes", "  AddKeysToAgent yes",
              f"# END public-dotfiles ssh-identity {alias}"]
    return "\n".join(lines) + "\n"


def find_block(text, alias):
    m = re.search(rf"^# BEGIN public-dotfiles ssh-identity {re.escape(alias)}\n.*?"
                  rf"^# END public-dotfiles ssh-identity {re.escape(alias)}\n", text, re.S | re.M)
    return m


def unmanaged_host(text, alias):
    stripped = text
    m = find_block(text, alias)
    if m:
        stripped = text[:m.start()] + text[m.end():]
    return re.search(rf"^\s*Host\s+(.*\s)?{re.escape(alias)}(\s.*)?$", stripped, re.M) is not None


def names(args):
    for n in (args.service, args.host):
        if not NAME.match(n):
            sys.exit(f"invalid name: {n!r}")
    return f"{args.service}-{args.host}", ssh_dir() / f"id_ed25519_{args.service}_{args.host}"


def write_config(cfg, text):
    cfg.parent.mkdir(mode=0o700, exist_ok=True)
    tmp = cfg.with_name(cfg.name + ".tmp")
    tmp.write_text(text)
    tmp.chmod(0o600)
    os.replace(tmp, cfg)


def add(args):
    alias, key = names(args)
    cfg = ssh_dir() / "config"
    text = cfg.read_text() if cfg.exists() else ""
    want = render(alias, args.hostname or args.host, args.user, key)
    block = find_block(text, alias)
    if block and block.group(0) != want:
        print(f"refused: managed block for {alias} differs; remove it first", file=sys.stderr)
        return 2
    if not block and unmanaged_host(text, alias):
        print(f"refused: unmanaged Host {alias} already in config", file=sys.stderr)
        return 2
    have_key = key.exists()
    if have_key and not Path(f"{key}.pub").exists():
        print(f"refused: {key} exists without a .pub; not touching it", file=sys.stderr)
        return 2
    plan = [("reuse existing key" if have_key else "create key"), f"key {key}",
            ("block already current" if block else "append managed block")]
    if args.dry_run:
        print("dry-run: " + "; ".join(plan))
        return 0
    if not have_key:
        ssh_dir().mkdir(mode=0o700, exist_ok=True)
        r = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", alias,
                            "-f", str(key)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode:
            print("ssh-keygen failed", file=sys.stderr)
            return 1
    if not block:
        sep = "" if not text or text.endswith("\n\n") else ("\n" if text.endswith("\n") else "\n\n")
        write_config(cfg, text + sep + want)
    print("ok: " + "; ".join(plan))
    return 0


def remove(args):
    alias, key = names(args)
    cfg = ssh_dir() / "config"
    text = cfg.read_text() if cfg.exists() else ""
    block = find_block(text, alias)
    plan = ["remove managed block" if block else "no managed block"]
    if args.delete_key:
        plan.append(f"delete key {key}")
    if args.dry_run:
        print("dry-run: " + "; ".join(plan))
        return 0
    if block:
        write_config(cfg, (text[:block.start()] + text[block.end():]).rstrip("\n") + "\n"
                     if (text[:block.start()] + text[block.end():]).strip() else "")
    if args.delete_key:
        for p in (key, Path(f"{key}.pub")):
            p.unlink(missing_ok=True)
    print("ok: " + "; ".join(plan))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    r = sub.add_parser("remove")
    for s in (a, r):
        s.add_argument("service")
        s.add_argument("host")
        s.add_argument("--dry-run", action="store_true")
    a.add_argument("--user")
    a.add_argument("--hostname")
    r.add_argument("--delete-key", action="store_true")
    args = p.parse_args(argv)
    return add(args) if args.cmd == "add" else remove(args)


if __name__ == "__main__":
    sys.exit(main())
