#!/usr/bin/env python3
"""Set up and review LuLu, the outbound firewall. See docs/lulu.md.

  lulu-firewall setup          write the shared settings (asks for sudo), ask macOS to keep LuLu's log
                               for 30 days, and restart LuLu's filter when its settings changed
  lulu-firewall status         compare the live settings with the shared ones and test that a listed
                               address is blocked; exit 1 on a problem
  lulu-firewall review [--days N] [--offline]
                               group recorded connections by program, mark the ones worth a look, and
                               list what LuLu blocked
"""
import argparse
import collections
import datetime
import errno
import ipaddress
import json
import os
import plistlib
import re
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = "/Library/Objective-See/LuLu"
EXTENSION = "com.objective-see.lulu.extension"
BLOCK_LIST = "https://raw.githubusercontent.com/hagezi/dns-blocklists/main/ips/tif.txt"
# Quiet: allow and record what has no rule yet. The block list is checked first, so it still blocks.
SETTINGS = {
    "passiveMode": True, "passiveModeAction": 0, "passiveModeRules": 1,
    "allowApple": True, "allowInstalled": True, "allowDNS": True, "allowLocalHost": True,
    "blockMode": False, "useBlockList": True, "blockList": BLOCK_LIST,
}
# Only the system log says what LuLu blocked, and a busy Mac drops it within hours. This keeps most of
# it for longer, not all: macOS still deletes log files when its store is full.
LOG_PLIST = "/Library/Preferences/Logging/Subsystems/com.objective-see.lulu.plist"
LOG_SETTING = {"DEFAULT-OPTIONS": {"TTL": {"Default": 30}}}  # days
APPLE_EPOCH = datetime.datetime(2001, 1, 1, tzinfo=datetime.timezone.utc)
NOT_LOADED = "a listed address was not blocked: LuLu has not loaded the threat list"
AD_HOC = 4  # LuLu's enum Signer: None, Apple, AppStore, DevID, AdHoc
# Tools malware borrows: an allow-everything rule for one of these hides what it is used for.
BORROWED = re.compile(r"^(curl|wget|nc|ncat|socat|ssh|git-remote-https?|osascript|(ba|z|k|tc)?sh|perl|ruby|php|node|bun|deno|python[\d.]*)$", re.I)
TEMPORARY = re.compile(r"^(/private)?/(tmp|var/(folders|tmp))/|/Downloads/|^/Users/Shared/")
MANAGED = ("/nix/store/", "/opt/homebrew/", "/usr/local/Cellar/")
USUAL_PORTS = {"*", "22", "53", "80", "123", "443", "853", "993", "5223", "5228"}


def unarchive(data):
    """Turn the NSKeyedArchiver file into plain dicts and lists."""
    objects = data["$objects"]

    def value(item):
        if isinstance(item, plistlib.UID):
            item = objects[item.data]
        if isinstance(item, dict):
            if "NS.keys" in item:
                return {value(k): value(v) for k, v in zip(item["NS.keys"], item["NS.objects"])}
            if "NS.objects" in item:
                return [value(v) for v in item["NS.objects"]]
            if "NS.time" in item:
                return item["NS.time"]
            return {k: value(v) for k, v in item.items() if k != "$class"}
        return None if item == "$null" else item

    return value(data["$top"]["root"])


def program(path):
    """One name per program: a Nix rebuild changes the hash and version, not the program."""
    return re.sub(r"^/nix/store/[a-z0-9]{32}-([A-Za-z][\w+-]*?)-\d[^/]*", r"nix:\1", path)


def public_ip(address):
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def concerns(rule, listed=frozenset(), exists=os.path.exists):
    path, address = rule.get("path") or "", rule.get("endpointAddr") or "*"
    port, info = rule.get("endpointPort") or "*", rule.get("csInfo") or {}
    found = []
    if address in listed and public_ip(address):  # a reserved one is this script's own test
        found.append("on the threat list")
    if TEMPORARY.search(path):
        found.append("runs from a temporary or download folder")
    if not path.startswith(MANAGED) and (info.get("signatureStatus", -1) != 0 or info.get("signatureSigner") in (None, 0, AD_HOC)):
        found.append("no verified signer")
    if address == "*" and port == "*" and rule.get("action") and BORROWED.match(os.path.basename(path)):
        found.append("allowed everywhere, so its connections are not recorded")
    if public_ip(address) and port not in USUAL_PORTS:
        found.append("bare IP address on an unusual port")
    if path.startswith("/") and not path.startswith("/nix/store/") and not exists(path):
        found.append("program no longer exists")
    return found


def load_rules():
    with open(f"{ROOT}/rules.plist", "rb") as handle:
        return [rule for entry in unarchive(plistlib.load(handle)).values() for rule in entry["rules"]]


def threat_list():
    with urllib.request.urlopen(BLOCK_LIST, timeout=30) as response:
        lines = response.read().decode().splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def refused(address):
    """LuLu fails a blocked connection at once; without it, an address nobody can reach times out."""
    with socket.socket() as probe:
        probe.settimeout(3)
        return probe.connect_ex((address, 443)) == errno.EBADF


def blocking_problem():
    try:
        # Reserved addresses that ended up on the list: if LuLu does not block one, it still reaches nobody.
        targets = [a for a in sorted(threat_list()) if not public_ip(a)]
    except OSError as error:
        return [f"blocking was not tested, the threat list did not download: {error}"]
    if not targets:
        return ["blocking was not tested, the threat list has no reserved address left to try"]
    return [] if any(refused(a) for a in targets[:5]) else [NOT_LOADED]


def blocks(lines):
    """Count LuLu's own log lines, "blocked PROGRAM -> HOST:PORT (rule: ...)", by program and address."""
    found = collections.Counter()
    for line in lines:
        try:
            message = json.loads(line).get("eventMessage") or ""
        except ValueError:
            continue
        match = re.match(r"blocked (.+) -> (\S+) \(rule: ", message)
        if match:
            # LuLu also refuses a connection whose program is already gone; that is no list match
            name = "a program that had already exited" if match[1] == "(null)" else program(match[1])
            found[name, match[2]] += 1
    return found


def print_blocks(days):
    query = 'subsystem == "com.objective-see.lulu" AND eventMessage BEGINSWITH "blocked "'
    log = subprocess.run(["/usr/bin/log", "show", "--style", "ndjson", "--last", f"{days or 30}d", "--predicate", query],
                         capture_output=True, text=True, check=True)
    found = blocks(log.stdout.splitlines())
    print(f"\n{sum(found.values())} blocked connections still in the system log")
    for (name, end), count in sorted(found.items()):
        print(f"  {name} -> {end}" + (f" ({count} times)" if count > 1 else ""))


def review(days, offline):
    listed = set() if offline else threat_list()
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days) - APPLE_EPOCH).total_seconds() if days else 0
    rules = [r for r in load_rules() if (r.get("creation") or 0) >= cutoff]
    groups = collections.defaultdict(lambda: (set(), set()))
    for rule in rules:
        ends, notes = groups[program(rule.get("path") or rule.get("key") or "?")]
        verdict = "" if rule.get("action") else "BLOCK "
        ends.add(f"{verdict}{rule.get('endpointAddr') or '*'}:{rule.get('endpointPort') or '*'}")
        notes.update(concerns(rule, listed))
    flagged = {name for name, (_, notes) in groups.items() if notes}
    print(f"{len(rules)} rules, {len(groups)} programs, {len(flagged)} worth a look"
          + ("" if offline else f"; compared with {len(listed)} threat addresses"))
    for name in sorted(groups, key=lambda n: (n not in flagged, n.lower())):
        ends, notes = groups[name]
        print(f"\n{'!' if notes else ' '} {name}" + "".join(f"\n    ! {note}" for note in sorted(notes)))
        shown = sorted(ends)
        print("    " + ", ".join(shown[:12]) + (f", and {len(shown) - 12} more" if len(shown) > 12 else ""))
    print_blocks(days)


def differences():
    with open(f"{ROOT}/preferences.plist", "rb") as handle:
        live = plistlib.load(handle)
    return [f"{key}: {live.get(key)!r}, shared setting is {want!r}" for key, want in SETTINGS.items() if live.get(key) != want]


def log_problem():
    try:
        with open(LOG_PLIST, "rb") as handle:
            kept = plistlib.load(handle) == LOG_SETTING
    except (OSError, plistlib.InvalidFileException):
        kept = False
    return [] if kept else ["macOS is not asked to keep LuLu's log, so blocks are lost within hours: run lulu-firewall setup"]


def filter_pid():
    return subprocess.run(["pgrep", "-x", EXTENSION], capture_output=True, text=True).stdout.strip()


def status():
    if not os.path.exists(f"{ROOT}/preferences.plist"):
        print("LuLu is not set up yet: open it and approve its system extension (docs/lulu.md)")
        return 1
    problems = differences() + log_problem() + (blocking_problem() if filter_pid() else ["the filter is not running"])
    print("\n".join(problems) or "LuLu runs with the shared settings and blocks a listed address")
    return 1 if problems else 0


def setup():
    if not os.path.exists(f"{ROOT}/preferences.plist") or not filter_pid():
        return status()
    if log_problem():
        subprocess.run(["sudo", "mkdir", "-p", os.path.dirname(LOG_PLIST)], check=True)
        subprocess.run(["sudo", "tee", LOG_PLIST], input=plistlib.dumps(LOG_SETTING), stdout=subprocess.DEVNULL, check=True)
        subprocess.run(["sudo", "chmod", "644", LOG_PLIST], check=True)
    changed = differences()
    # Restart for an unloaded list, but not when the test could not run: offline, a restart would lose a good list.
    if not changed and blocking_problem() != [NOT_LOADED]:
        return status()
    plist = f"{ROOT}/preferences.plist"
    if changed:
        for key, want in SETTINGS.items():
            kind = {bool: "-bool", int: "-int", str: "-string"}[type(want)]
            subprocess.run(["sudo", "defaults", "write", plist, key, kind, str(want).lower() if kind == "-bool" else str(want)], check=True)
        subprocess.run(["sudo", "chmod", "644", plist], check=True)
        print("LuLu's window still has the old settings: quit LuLu from its menu and open it again before you use Settings")
    old = filter_pid()
    # The filter reads its settings and the list at start; macOS starts it again by itself.
    subprocess.run(["sudo", "pkill", "-x", EXTENSION], check=True)
    for _ in range(60):
        time.sleep(0.5)
        if filter_pid() not in ("", old):
            break
    for _ in range(10):  # the filter downloads the list after it starts, and retries every 3 seconds
        if not blocking_problem():
            break
        time.sleep(3)
    return status()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup")
    commands.add_parser("status")
    look = commands.add_parser("review")
    look.add_argument("--days", type=int, default=0, help="only rules made in the last N days")
    look.add_argument("--offline", action="store_true", help="do not download the threat list")
    options = parser.parse_args()
    if options.command == "review":
        return review(options.days, options.offline)
    return setup() if options.command == "setup" else status()


if __name__ == "__main__":
    sys.exit(main())
