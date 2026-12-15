#!/usr/bin/env python3
"""Versioned topology recovery. A bad pane, session or directory never costs the rest.

No scrollback, no recorded commands, no agent databases. Capture takes one
`list-panes -a` snapshot; restore builds each session independently and starts nothing.
"""
import argparse
import fcntl
import glob
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import time
import tomllib

FORMAT = "public-dotfiles.tmux-recovery"
VERSION = 1
PREFIX = "public-tmux-v1-"
DOCUMENT = "@recovery_document"
RESUME = "@resume_target"  # "<provider> <session_id>"; prompt hooks never clear it.
SEP = "\x1f"
SHELLS = {"zsh", "bash", "fish", "sh", "dash", "nu"}
BUILTINS = {
    "claude": {"option": "@claude_sid", "argv": ["claude", "--resume", "{session_id}"]},
    "codex": {"option": "@codex_sid", "argv": ["codex", "resume", "{session_id}"]},
}


class RecoveryError(ValueError):
    """Public, actionable validation messages without private checkpoint data."""


def resume_memory():
    state = {"pressure": "unknown", "swap_used_gib": None}
    try:
        result = subprocess.run(["sysctl", "-n", "vm.swapusage", "kern.memorystatus_vm_pressure_level"],
                                capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return state
    lines = result.stdout.splitlines()
    if not result.returncode and len(lines) == 2:
        state["pressure"] = {"1": "normal", "2": "warn", "4": "critical"}.get(lines[1].strip(), "unknown")
        used = re.search(r"\bused\s*=\s*(\d+(?:\.\d+)?)\s*([KMG])\b", lines[0], re.I)
        if used:
            state["swap_used_gib"] = float(used[1]) / {"K": 1024 ** 2, "M": 1024, "G": 1}[used[2].upper()]
    return state


def text(value, maximum=4096):
    if not isinstance(value, str) or len(value) > maximum or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise RecoveryError("invalid text field")
    return value


def clean(value, maximum=4096):
    return "".join(c for c in value if c >= " " and c != "\x7f")[:maximum]


def legacy_layout(value):
    """将 tmux 3.8 的 V2 layout 转为仍被 tmux 接受的 V1 格式。"""
    if not value.startswith("{"):
        return value
    def fields(entries):
        result = dict(entries)
        if len(result) != len(entries):
            raise RecoveryError("duplicate layout field")
        return result
    try:
        layout = json.loads(text(value, 131072), object_pairs_hook=fields)
    except (ValueError, RecursionError) as exc:
        raise RecoveryError("invalid JSON layout") from exc
    if not isinstance(layout, dict) or set(layout) != {"V", "L"} or type(layout["V"]) is not int or layout["V"] != 2:
        raise RecoveryError("unsupported layout version")
    seen, count = set(), 0
    def cell(node, depth=0):
        nonlocal count
        count += 1
        if depth > 32 or count > 511 or not isinstance(node, dict):
            raise RecoveryError("invalid or oversized layout tree")
        required = {"t", "w", "h", "x", "y"}
        if not required <= set(node):
            raise RecoveryError("missing layout geometry")
        if any(type(node[k]) is not int or not 0 <= node[k] <= 10000 for k in ("w", "h", "x", "y")) or not node["w"] or not node["h"]:
            raise RecoveryError("invalid layout geometry")
        geometry = f'{node["w"]}x{node["h"]},{node["x"]},{node["y"]}'
        if node["t"] == "p":
            if set(node) - required - {"i", "I", "a", "l"} or not {"i", "I"} <= set(node):
                raise RecoveryError("invalid pane layout fields")
            identity = node["I"]
            if not isinstance(identity, str) or not re.fullmatch(r"%[0-9]{1,20}", identity) or identity in seen:
                raise RecoveryError("invalid or duplicate layout pane ID")
            if type(node["i"]) is not int or node["i"] < 0 or ("a" in node and type(node["a"]) is not bool) or ("l" in node and (type(node["l"]) is not int or node["l"] < 0)):
                raise RecoveryError("invalid layout pane index/active flag")
            seen.add(identity)
            if len(seen) > 256:
                raise RecoveryError("too many layout panes")
            return geometry + "," + identity[1:]
        if node["t"] not in ("h", "v") or set(node) != required | {"c"}:
            raise RecoveryError("invalid layout split")
        children = node["c"]
        if not isinstance(children, list) or not 2 <= len(children) <= 256:
            raise RecoveryError("invalid layout children")
        brackets = ("{", "}") if node["t"] == "h" else ("[", "]")
        return geometry + brackets[0] + ",".join(cell(child, depth + 1) for child in children) + brackets[1]
    body = cell(layout["L"])
    checksum = 0
    for byte in body.encode("ascii"):
        checksum = (((checksum >> 1) | ((checksum & 1) << 15)) + byte) & 0xffff
    return f"{checksum:04x}," + body


def session_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value):
        raise RecoveryError("invalid provider session ID")
    return value


def adapters(path=None):
    result = {key: dict(value) for key, value in BUILTINS.items()}
    if path:
        with open(path, "rb") as source:
            extra = tomllib.load(source) if str(path).endswith(".toml") else json.load(source)
        result.update(extra.get("adapters", extra))
    options = set()
    for name, entry in result.items():
        if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
            raise RecoveryError("invalid provider name")
        option = entry["option"]
        if not re.fullmatch(r"@[a-z][a-z0-9_]*", option) or option in options or option in (DOCUMENT, RESUME, "@agent_label") or option.startswith("@workmux"):
            raise RecoveryError("invalid, reserved or duplicate provider option")
        options.add(option)
        argv = entry["argv"]
        if not isinstance(argv, list) or not argv or argv.count("{session_id}") != 1:
            raise RecoveryError("adapter requires one separate {session_id} argv element")
        for arg in argv:
            text(arg)
            if not arg or "{session_id}" in arg and arg != "{session_id}":
                raise RecoveryError("adapter session ID must be a separate argv element")
    return result


def digest(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def filename(record):
    return f'{PREFIX}{record["scope"]}-{record["created_ns"]}-{record["sha256"][:12]}.json'


def read_record(path, owned=False):
    if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode) or path.stat().st_size > 16 * 1024 * 1024:
        raise RecoveryError("checkpoint must be a bounded regular file")
    record = json.loads(path.read_text())
    if not isinstance(record, dict):
        raise RecoveryError("checkpoint must be an object")
    if record.get("format") != FORMAT or record.get("version") != VERSION:
        raise RecoveryError("unsupported checkpoint format; legacy files are not migrated automatically")
    if not re.fullmatch(r"all|session-[0-9a-f]{64}", record.get("scope", "")):
        raise RecoveryError("invalid scope")
    if not isinstance(record.get("created_ns"), int) or record["created_ns"] < 0 or digest(record["payload"]) != record.get("sha256"):
        raise RecoveryError("invalid checkpoint checksum or timestamp")
    validate_payload(record["payload"])
    if owned and path.name != filename(record):
        raise RecoveryError("not an engine-owned checkpoint")
    return record


def save(directory, scope, payload, keep_newest, keep_days):
    validate_payload(payload)
    if directory.is_symlink():
        raise RecoveryError("checkpoint directory must not be a symlink")
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_fd = os.open(directory / ".public-tmux-recovery.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        records = []
        for path in directory.glob(PREFIX + "*.json"):
            try:
                records.append((path, read_record(path, owned=True)))
            except (OSError, ValueError, KeyError, TypeError):
                continue  # Unknown, malformed and legacy material is never collected.
        records.sort(key=lambda item: item[1]["created_ns"], reverse=True)
        same_scope = next((item for item in records if item[1]["scope"] == scope), None)
        checksum = digest(payload)
        changed = not same_scope or same_scope[1]["sha256"] != checksum
        if changed:
            record = {"format": FORMAT, "version": VERSION, "created_ns": time.time_ns(),
                      "scope": scope, "payload": payload, "sha256": checksum}
            path = directory / filename(record)
            with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as out:
                json.dump(record, out, ensure_ascii=False, indent=2)
                out.flush()
                os.fsync(out.fileno())
                temporary = Path(out.name)
            try:
                os.replace(temporary, path)  # NamedTemporaryFile is mode 0600.
            finally:
                temporary.unlink(missing_ok=True)
            records.insert(0, (path, record))
        else:
            path = same_scope[0]
        # A hard global cap; protect the current snapshot even if an unchanged
        # session has been idle longer than the age window. No legacy deletion.
        keep = {path}
        cutoff = time.time_ns() - keep_days * 86400 * 1_000_000_000
        for candidate, record in records:
            if len(keep) < keep_newest and record["created_ns"] >= cutoff:
                keep.add(candidate)
        removed = 0
        for candidate, _ in records:
            if candidate not in keep:
                candidate.unlink()
                removed += 1
        return {"file": str(path), "changed": changed, "pruned_owned_files": removed}


def log_run(directory, line):
    """One line per run; capped by dropping the oldest half when it grows large."""
    log = directory / "recovery.log"
    with open(log, "a") as out:
        out.write(time.strftime("%Y-%m-%dT%H:%M:%S ") + line + "\n")
    if log.stat().st_size > 256 * 1024:
        lines = log.read_text().splitlines()
        log.write_text("\n".join(lines[len(lines) // 2:]) + "\n")


def status(directory):
    """Checkpoint health: every engine-owned file is re-verified, so corruption shows before a restore needs it."""
    good, bad, newest = 0, [], None
    for path in sorted(directory.glob(PREFIX + "*.json")):
        try:
            created = read_record(path, owned=True)["created_ns"]
            good, newest = good + 1, max(newest or 0, created)
        except (OSError, ValueError, KeyError, TypeError, RecoveryError):
            bad.append(path.name)
    log = directory / "recovery.log"
    last = log.read_text().splitlines()[-1:] if log.is_file() else []
    return {"valid": good, "invalid": bad, "newest_age_seconds": int(time.time() - newest / 1e9) if newest else None, "last_run": last[0] if last else None}


def validate_session(session):
    name = text(session["name"], 255)
    if not name or "." in name or ":" in name:
        raise RecoveryError("invalid target session name")
    windows = session["windows"]
    if not 1 <= len(windows) <= 512 or sum(w["active"] is True for w in windows) != 1:
        raise RecoveryError("invalid windows or active window")
    indices = set()
    for window in windows:
        index = window["index"]
        if type(index) is not int or index < 0 or index in indices:
            raise RecoveryError("invalid or duplicate window index")
        indices.add(index)
        text(window["name"])
        if not re.fullmatch(r"[0-9a-fA-F,{}\[\]x]+", window["layout"]):
            raise RecoveryError("invalid layout")
        if not all(type(window[k]) is int and 2 <= window[k] <= 10000 for k in ("width", "height")):
            raise RecoveryError("invalid window dimensions")
        panes = window["panes"]
        if not 1 <= len(panes) <= 256 or sum(p["active"] is True for p in panes) != 1:
            raise RecoveryError("invalid panes or active pane")
        pane_indices = [p["index"] for p in panes]
        if any(type(i) is not int or i < 0 for i in pane_indices) or pane_indices != sorted(set(pane_indices)):
            raise RecoveryError("invalid pane order")
        for pane in panes:
            if not Path(text(pane["cwd"])).is_absolute():
                raise RecoveryError("checkpoint working directory is missing")
            text(pane["title"]); text(pane["label"])
            if not isinstance(pane["providers"], dict):
                raise RecoveryError("invalid providers")
            for provider, identity in pane["providers"].items():
                text(provider, 32); text(identity["option"])
                session_id(identity["session_id"])
            if pane.get("document") and not Path(text(pane["document"])).is_absolute():
                raise RecoveryError("invalid or missing document path")


def validate_payload(payload):
    try:
        sessions = payload["sessions"]
        if not isinstance(sessions, list) or not 1 <= len(sessions) <= 256:
            raise RecoveryError("invalid session count")
        for session in sessions:
            validate_session(session)
        if len({s["name"] for s in sessions}) != len(sessions):
            raise RecoveryError("duplicate target session name")
    except (KeyError, TypeError, AttributeError) as error:
        raise RecoveryError("invalid checkpoint payload structure") from error


def elapsed_seconds(value):
    days, separator, clock = value.partition("-")
    pieces = (clock if separator else days).split(":")
    if len(pieces) not in (2, 3) or not all(part.isdecimal() for part in pieces) or (separator and not days.isdecimal()):
        return None
    return (int(days) * 86400 if separator else 0) + sum(
        int(part) * scale for part, scale in zip(reversed(pieces), (1, 60, 3600)))


def process_table():
    """pid -> (ppid, cpu%, argv0 basename, args, elapsed seconds) from one ps."""
    out = subprocess.run(["ps", "-Aww", "-o", "pid=,ppid=,pcpu=,etime=,args="], capture_output=True, text=True).stdout
    table = {}
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
            args = parts[4] if len(parts) > 4 else ""
            elapsed = elapsed_seconds(parts[3]) if len(parts) > 3 else None
            table[int(parts[0])] = (int(parts[1]), float(parts[2]), os.path.basename(args.split(" ", 1)[0]), args, elapsed)
    return table


def long_scans(table, providers, pane_roots, min_minutes):
    names = {"rg", "fd", "find", "grep", "ugrep", "ag", "du", "mdfind", "locate"}
    scans = []
    for pid, (_, cpu, command, _, elapsed) in table.items():
        if command not in names or elapsed is None or elapsed < min_minutes * 60:
            continue
        ancestor, seen, agent, pane = pid, set(), None, None
        while ancestor in table and ancestor not in seen:
            seen.add(ancestor)
            if table[ancestor][2] in providers and agent is None:
                agent = ancestor
            if ancestor in pane_roots and pane is None:
                pane = pane_roots[ancestor]
            ancestor = table[ancestor][0]
        scans.append({"pid": pid, "elapsed_seconds": elapsed, "cpu": cpu, "command": command,
                      "agent_pid": agent, "pane": pane})
    return sorted(scans, key=lambda scan: (-scan["elapsed_seconds"], scan["pid"]))


def subtree(table, root):
    children = {}
    for pid, (ppid, *_rest) in table.items():
        children.setdefault(ppid, []).append(pid)
    found, stack = [], [root]
    while stack:
        pid = stack.pop()
        if pid in found:
            continue
        found.append(pid)
        stack.extend(children.get(pid, []))
    return found


def editors(table, pids):
    """(document, unsaved_buffers) per nvim; ("", None) when its server does not answer."""
    result = []
    base = os.environ.get("TMPDIR", "/tmp")
    found_nvim = False
    found_socket = False
    for pid in pids:
        found_nvim = found_nvim or table.get(pid, (0, 0, "", ""))[2] == "nvim"
        for sock in glob.glob(os.path.join(base, "nvim.*", "*", f"nvim.{pid}.0")):
            found_socket = True
            expr = "expand('%:p').\"\\t\".len(filter(getbufinfo(),'v:val.changed'))"
            try:
                query = subprocess.run(["nvim", "--server", sock, "--remote-expr", expr], capture_output=True, text=True, timeout=2, check=True)
                got = query.stdout
                document, _, unsaved = got.rpartition("\t")
                result.append((document, int(unsaved)))
            except (OSError, ValueError, subprocess.SubprocessError):
                result.append(("", None))
    if found_nvim and not found_socket:
        result.append(("", None))
    return result


def agent_states():
    """pid -> Claude Code status from its own session-state files."""
    root = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude")) / "sessions"
    states = {}
    for path in root.glob("*.json"):
        try:
            record = json.loads(path.read_text())
            states[int(record["pid"])] = str(record.get("status", ""))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return states


class Engine:
    def __init__(self, provider_map, socket=None):
        self.providers = provider_map
        self.command = ["tmux"] + (["-L", socket] if socket else [])
        self.warnings = []

    def tmux(self, *args):
        result = subprocess.run([*self.command, *map(str, args)], capture_output=True, text=True)
        if result.returncode:
            raise RecoveryError("tmux operation failed; any newly created sessions are left for inspection")
        return result.stdout.rstrip("\n")

    def field(self, target, name):
        return self.tmux("display-message", "-p", "-t", target, "#{" + name + "}")

    def exists(self, name):
        return subprocess.run([*self.command, "has-session", "-t", "=" + name], capture_output=True).returncode == 0

    def panes(self, *names):
        """Every pane in one tmux call: list of dicts keyed by the requested format names."""
        fmt = SEP.join("#{" + n + "}" for n in names)
        result = subprocess.run([*self.command, "list-panes", "-a", "-F", fmt], capture_output=True, text=True)
        if result.returncode:
            if "no server running" in result.stderr or "No such file or directory" in result.stderr:
                return []
            raise RecoveryError("cannot enumerate tmux panes")
        rows = []
        for line in result.stdout.splitlines():
            parts = line.split(SEP)
            if len(parts) == len(names):
                rows.append(dict(zip(names, parts)))
            else:
                self.warnings.append("dropped a pane row with unexpected fields")
        return rows

    def capture(self, name=None):
        options = [entry["option"] for entry in self.providers.values()]
        rows = self.panes("session_id", "session_name", "window_id", "window_index", "window_name", "window_layout",
                          "window_active", "pane_id", "pane_index", "pane_active", "pane_pid", "pane_current_path",
                          "pane_start_path", "pane_title", "@agent_label", RESUME, DOCUMENT, *options)
        table = process_table()
        sessions = {}
        for row in rows:
            if name is not None and row["session_name"] != name:
                continue
            try:
                layout = legacy_layout(row["window_layout"])
            except RecoveryError as error:
                self.warnings.append(f"dropped pane {row['pane_id']} with an unreadable layout: {error}")
                continue
            session = sessions.setdefault(row["session_id"], {"name": row["session_name"], "windows": {}})
            window = session["windows"].setdefault(row["window_id"], {
                "name": clean(row["window_name"]), "index": int(row["window_index"]), "layout": layout,
                "active": row["window_active"] == "1", "panes": []})
            providers = {}
            for provider, entry in self.providers.items():
                value = row[entry["option"]]
                if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value):
                    providers[provider] = {"option": entry["option"], "session_id": value}
                elif value:
                    self.warnings.append(f"dropped invalid {provider} id in {row['pane_id']}")
            target = row[RESUME].split(" ", 1)
            if len(target) == 2 and target[0] in self.providers and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", target[1]):
                providers.setdefault(target[0], {"option": self.providers[target[0]]["option"], "session_id": target[1]})
            elif row[RESUME]:
                self.warnings.append(f"dropped unusable resume target in {row['pane_id']}")
            # A dead pane has no current path; it still ran where it started.
            cwd = row["pane_current_path"] or row["pane_start_path"]
            pane = {"index": int(row["pane_index"]), "cwd": cwd, "title": clean(row["pane_title"]),
                    "label": clean(row["@agent_label"]), "active": row["pane_active"] == "1", "providers": providers}
            if not pane["cwd"].startswith("/") or any(ord(c) < 32 for c in pane["cwd"]):
                self.warnings.append(f"{row['pane_id']} has no usable cwd; recorded ~")
                pane["cwd"] = str(Path.home())
            tree = subtree(table, int(row["pane_pid"])) if row["pane_pid"].isdigit() else []
            document = row[DOCUMENT] or next((d for d, _ in editors(table, tree) if d), "")
            if document.startswith("/") and not any(ord(c) < 32 for c in document) and len(document) <= 4096:
                pane["document"] = document
            window["panes"].append((row["pane_id"], pane))
        result = []
        for session in sessions.values():
            windows = []
            for window in session["windows"].values():
                pane_ids = {p[1:] for p, _ in window["panes"]}
                dimensions = re.match(r"^[0-9a-f]+,(\d+)x(\d+),", window["layout"])
                if not dimensions or set(re.findall(r"\d+x\d+,\d+,\d+,(\d+)", window["layout"])) != pane_ids:
                    self.warnings.append(f"dropped window {session['name']}:{window['index']} with an unreadable layout")
                    continue
                window["width"], window["height"] = map(int, dimensions.groups())
                panes = sorted((p for _, p in window["panes"]), key=lambda p: p["index"])
                if sum(p["active"] for p in panes) != 1:
                    for p in panes:
                        p["active"] = p is panes[0]
                window["panes"] = panes
                windows.append(window)
            if windows:
                windows.sort(key=lambda w: w["index"])
                if sum(w["active"] for w in windows) != 1:
                    for w in windows:
                        w["active"] = w is windows[0]
                result.append({"name": session["name"], "windows": windows})
            else:
                self.warnings.append(f"dropped session {session['name']} with no readable window")
        kept = []
        for session in sorted(result, key=lambda s: s["name"]):
            try:
                validate_session(session)
                kept.append(session)
            except (RecoveryError, KeyError, TypeError) as error:
                self.warnings.append(f"dropped session {session['name']}: {error}")
        return {"sessions": kept}

    def restore(self, payload, apply=False, prefix=""):
        """Per session: skip existing, fall back to ~ for a missing cwd, continue past failures."""
        report = {"mode": "apply" if apply else "plan", "restored": [], "skipped": [], "failed": [], "cwd_fallbacks": 0}
        for session in payload["sessions"]:
            name = prefix + str(session.get("name"))
            try:
                validate_session(session)
                if self.exists(name):
                    report["skipped"].append({"session": name, "reason": "exists"})
                    continue
                report["cwd_fallbacks"] += sum(not Path(p["cwd"]).is_dir() for w in session["windows"] for p in w["panes"])
                if apply:
                    self.build(name, session)
                report["restored"].append(name)
            except (RecoveryError, KeyError, TypeError, OSError, RuntimeError) as error:
                report["failed"].append({"session": name, "reason": str(error)})
        return report

    def build(self, name, session):
        parked = [sys.executable, str(Path(__file__).resolve()), "_park"]
        home = str(Path.home())
        where = lambda pane: pane["cwd"] if Path(pane["cwd"]).is_dir() else home
        first = session["windows"][0]
        pid = self.tmux("new-session", "-d", "-s", name, "-n", first["name"], "-c", where(first["panes"][0]),
                        "-x", max(w["width"] for w in session["windows"]), "-y", max(w["height"] for w in session["windows"]),
                        "-P", "-F", "#{pane_id}", *parked)
        sid = self.field(pid, "session_id")
        self.tmux("set-option", "-t", sid, "renumber-windows", "off")
        first_wid = self.field(pid, "window_id")
        if int(self.field(first_wid, "window_index")) != first["index"]:
            self.tmux("move-window", "-s", first_wid, "-t", sid + ":" + str(first["index"]))
        active_window = first_wid
        for number, window in enumerate(session["windows"]):
            if number:
                pid = self.tmux("new-window", "-d", "-t", sid + ":" + str(window["index"]), "-n", window["name"],
                                "-c", where(window["panes"][0]), "-P", "-F", "#{pane_id}", *parked)
            wid = self.field(pid, "window_id")
            self.tmux("set-option", "-w", "-t", wid, "automatic-rename", "off")
            self.tmux("set-option", "-w", "-t", wid, "remain-on-exit", "on")
            self.tmux("set-option", "-w", "-t", wid, "pane-base-index", window["panes"][0]["index"])
            self.tmux("resize-window", "-t", wid, "-x", window["width"], "-y", window["height"])
            active_pane = pid
            for pindex, pane in enumerate(window["panes"]):
                if pindex:
                    pid = self.tmux("split-window", "-d", "-h", "-t", pid, "-c", where(pane), "-P", "-F", "#{pane_id}", *parked)
                    self.tmux("select-layout", "-t", wid, "tiled")
                self.tmux("select-pane", "-t", pid, "-T", pane["title"])
                self.tmux("set-option", "-p", "-t", pid, "@agent_label", pane["label"])
                if len(pane["providers"]) == 1:
                    (provider, identity), = pane["providers"].items()
                    self.tmux("set-option", "-p", "-t", pid, RESUME, provider + " " + identity["session_id"])
                if pane.get("document"):
                    self.tmux("set-option", "-p", "-t", pid, DOCUMENT, pane["document"])
                if pane["active"]:
                    active_pane = pid
            self.tmux("select-layout", "-t", wid, window["layout"])
            self.tmux("set-option", "-wu", "-t", wid, "window-size")  # resize-window pinned it to manual
            self.tmux("select-pane", "-t", active_pane)
            if window["active"]:
                active_window = wid
        self.tmux("set-option", "-u", "-t", sid, "renumber-windows")  # only held off while windows are placed
        self.tmux("select-window", "-t", active_window)

    def wait_for_shell(self, pane, shell):
        deadline = time.monotonic() + 6
        fmt = "#{pane_id}" + SEP + "#{pane_dead}" + SEP + "#{pane_current_command}"
        while time.monotonic() < deadline:
            actual, dead, command = self.tmux("display-message", "-p", "-t", pane, fmt).split(SEP)
            if actual != pane or dead == "1":
                break
            if command.lstrip("-") == Path(shell).name:
                return True
            time.sleep(0.05)
        return False

    def resume(self, everything=False, delay=5.0, current=None, max_panes=10, max_swap_gib=8.0, ignore_memory=False):
        """Start shells in parked panes and replay only declared adapter or editor commands."""
        rows = self.panes("pane_id", "pane_pid", "pane_dead", "pane_current_command", "pane_start_command", "pane_current_path",
                          "pane_start_path", RESUME, DOCUMENT, "@hibernated")
        started, shells, skipped, failed, deferred = [], [], [], [], []
        attempts, deferred_reason = 0, None
        memory = None if everything else resume_memory()
        for row in rows:
            pane = row["pane_id"]
            if not (everything or pane == current):
                continue
            if everything and row["@hibernated"]:
                skipped.append({"pane": pane, "reason": "hibernated"})
                continue
            # A dead pane ignores typed keys and has no current path, so it is respawned like a parked one.
            at_shell = row["pane_current_command"].lstrip("-") in SHELLS
            dead = row["pane_dead"] == "1"
            parked = not dead and not at_shell and re.search(r'tmux-recovery\.py"? _park"?$', row["pane_start_command"])
            respawn = dead or parked
            shell_only = not (row[RESUME] or row[DOCUMENT])
            if shell_only and not (everything and respawn):
                continue
            if not (respawn or at_shell):
                skipped.append({"pane": pane, "reason": "not at a shell prompt"})
                continue
            provider, _, sid = row[RESUME].partition(" ")
            if shell_only:
                argv = []
            elif row[RESUME] and provider in self.providers and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", sid):
                argv = [sid if a == "{session_id}" else a for a in self.providers[provider]["argv"]]
            elif row[DOCUMENT]:
                argv = ["nvim", "--", row[DOCUMENT]]
            else:
                skipped.append({"pane": pane, "reason": "no usable adapter"})
                continue
            if everything:
                if attempts >= max_panes:
                    deferred_reason = "batch cap"
                if deferred_reason is None:
                    if attempts:
                        time.sleep(delay)
                    memory = resume_memory()
                    used = memory["swap_used_gib"]
                    if not ignore_memory and (memory["pressure"] != "normal" or used is None or used >= max_swap_gib):
                        swap = "unknown" if used is None else f"{used:.2f} GiB"
                        deferred_reason = f"memory: pressure={memory['pressure']} swap_used={swap}"
                if deferred_reason is not None:
                    deferred.append({"pane": pane, "reason": deferred_reason})
                    continue
            attempts += 1
            try:
                if respawn:
                    if parked:
                        process = subprocess.run(["ps", "-ww", "-p", row["pane_pid"], "-o", "command="],
                                                 capture_output=True, text=True)
                        if process.returncode:
                            raise RecoveryError("parked process disappeared")
                        if not re.search(r'tmux-recovery\.py _park\s*$', process.stdout):
                            skipped.append({"pane": pane, "reason": "pane left recovery prompt"})
                            continue
                    cwd = row["pane_start_path"] or row["pane_current_path"] or str(Path.home())
                    shell = self.tmux("show-options", "-Aqv", "-t", pane, "default-shell")
                    self.tmux("respawn-pane", *(["-k"] if parked else []), "-t", pane, "-c", cwd, shell, "-l")
                    if not self.wait_for_shell(pane, shell):
                        failed.append({"pane": pane, "reason": "shell did not start"})
                        continue
                if argv:
                    self.tmux("send-keys", "-t", pane, "-l", shlex.join(argv))
                    self.tmux("send-keys", "-t", pane, "Enter")
                    if row["@hibernated"]:
                        self.tmux("set-option", "-pu", "-t", pane, "@hibernated")
            except RecoveryError:  # e.g. the pane closed after listing; the rest still start
                failed.append({"pane": pane, "reason": "tmux operation failed"})
                continue
            (shells if shell_only else started).append(pane)
        return {"started": started, "shells": shells, "skipped": skipped, "failed": failed,
                "deferred": deferred, "memory": memory}

    def preflight(self, bundle=None):
        """Before a reboot: fail closed on active agents and unsaved or blocked editors."""
        rows = self.panes("session_name", "window_index", "pane_id", "pane_pid", "pane_current_command", *[e["option"] for e in self.providers.values()])
        table, states = process_table(), agent_states()
        busy, unsaved, unresponsive = [], [], []
        for row in rows:
            tree = subtree(table, int(row["pane_pid"])) if row["pane_pid"].isdigit() else []
            where = f"{row['session_name']}:{row['window_index']} {row['pane_id']}"
            if any(row[e["option"]] for e in self.providers.values()) and row["pane_current_command"].lstrip("-") not in SHELLS:
                cpu = sum(table[p][1] for p in tree)
                known = [states[p] for p in tree if p in states]
                status = next((value for value in known if value in ("busy", "waiting")), known[0] if known else "cpu")
                if status in ("busy", "waiting") or (not known and cpu >= 5.0):
                    busy.append({"pane": where, "cpu": round(cpu, 1), "status": status})
            for document, count in editors(table, tree):
                if count is None:
                    unresponsive.append({"pane": where})
                elif count:
                    unsaved.append({"pane": where, "document": document, "unsaved_buffers": count})
        report = {"agents_mid_task": busy, "editors_unsaved": unsaved, "editors_unresponsive": unresponsive}
        if bundle:
            Path(bundle).mkdir(parents=True, exist_ok=True, mode=0o700)
            target = Path(bundle) / time.strftime("lag-%Y%m%dT%H%M%S.txt")
            with open(target, "w") as out:
                for title, argv in (("uptime", ["uptime"]), ("memory_pressure", ["memory_pressure", "-Q"]),
                                    ("vm_stat", ["vm_stat"]), ("swap", ["sysctl", "vm.swapusage"]),
                                    ("top by cpu", ["ps", "-Arcwwo", "pid,pcpu,pmem,rss,etime,comm"])):
                    result = subprocess.run(argv, capture_output=True, text=True)
                    body = result.stdout.splitlines()[:26 if argv[0] == "ps" else 40]
                    out.write(f"## {title}\n" + "\n".join(body) + "\n\n")
            target.chmod(0o600)
            report["bundle"] = str(target)
        return report

    def orphans(self):
        """ppid-1 processes born in a pane of this server whose pane no longer exists. Report only."""
        live = {r["pane_id"] for r in self.panes("pane_id")}
        socket = self.tmux("display-message", "-p", "#{socket_path}") if live else ""
        found = []
        out = subprocess.run(["ps", "-Aww", "-E", "-o", "pid=,ppid=,pcpu=,etime=,command="], capture_output=True, text=True).stdout
        for line in out.splitlines():
            parts = line.split(None, 4)
            if len(parts) < 5 or parts[1] != "1":
                continue
            tmux_env, pane = re.findall(r"(?:^|\s)TMUX=(\S+)", parts[4]), re.findall(r"(?:^|\s)TMUX_PANE=(%\d+)", parts[4])
            if tmux_env and pane and tmux_env[-1].split(",")[0] == socket and pane[-1] not in live:
                found.append({"pid": int(parts[0]), "cpu": float(parts[2]), "etime": parts[3], "pane": pane[-1],
                              "command": parts[4].split(" ", 1)[0]})
        return sorted(found, key=lambda o: -o["cpu"])

    def scans(self, min_minutes=10):
        panes = self.panes("pane_id", "pane_pid")
        roots = {int(row["pane_pid"]): row["pane_id"] for row in panes if row["pane_pid"].isdigit()}
        return long_scans(process_table(), set(self.providers) | BUILTINS.keys(), roots, min_minutes)


def main():
    if sys.argv[1:] == ["_park"]:
        print("Topology restored; no program replayed. Press Enter to start the default shell.", flush=True)
        input()
        # tmux exports default-shell as SHELL; that covers a server too busy to answer.
        shell = subprocess.run(["tmux", "show-options", "-gv", "default-shell"], capture_output=True, text=True).stdout.strip()
        shell = shell or os.environ.get("SHELL") or "/bin/sh"
        os.execv(shell, [shell, "-l"])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", help="tmux -L socket; defaults to current/default server")
    parser.add_argument("--adapters", type=Path)
    parser.add_argument("--output-directory", type=Path, default=Path.home() / ".local/state/tmux-agents-recovery")
    parser.add_argument("--keep-newest", type=int, default=32)
    parser.add_argument("--keep-days", type=int, default=7)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("checkpoint")
    one.add_argument("--session", required=True)
    sub.add_parser("checkpoint-all")
    restore = sub.add_parser("restore")
    restore.add_argument("file", type=Path)
    restore.add_argument("--apply", action="store_true")
    restore.add_argument("--prefix", default="")
    again = sub.add_parser("resume", help="start recorded agents/editors in idle panes: this pane, or --all staggered")
    target = again.add_mutually_exclusive_group()
    target.add_argument("--all", action="store_true")
    target.add_argument("--pane", help="resume one pane by its exact %%N ID")
    again.add_argument("--delay", type=float, default=5.0)
    again.add_argument("--max", type=int, dest="max_panes", help="bulk start cap (default: 10)")
    again.add_argument("--max-swap-gib", type=float, help="bulk swap limit (default: 8 GiB)")
    again.add_argument("--ignore-memory", action="store_true", help="override bulk memory gate for this invocation")
    ahead = sub.add_parser("preflight", help="before a reboot: busy agents, unsaved or blocked editors; exit 1 if any")
    ahead.add_argument("--bundle", type=Path, help="also write a small lag-evidence file into this directory")
    sub.add_parser("status", help="verify stored checkpoints; exit 1 if any is corrupt")
    sub.add_parser("orphans", help="processes that outlived their tmux pane (report only)")
    scans = sub.add_parser("scans", help="report long-running file walks and identify their agent ancestry")
    scans.add_argument("--min-minutes", type=int, default=10)
    args = parser.parse_args()
    try:
        if args.keep_newest < 1 or args.keep_days < 1:
            raise RecoveryError("retention limits must be positive")
        engine = Engine(adapters(args.adapters), args.socket)
        failed = False
        if args.command == "restore":
            result = engine.restore(read_record(args.file)["payload"], args.apply, args.prefix)
            failed = bool(result["failed"])
        elif args.command == "resume":
            if args.pane is not None and (
                not re.fullmatch(r"%[0-9]+", args.pane) or engine.field(args.pane, "pane_id") != args.pane
            ):
                raise RecoveryError("requested pane does not exist or is not an exact %N ID")
            if not args.all and (args.max_panes is not None or args.max_swap_gib is not None or args.ignore_memory):
                raise RecoveryError("--max, --max-swap-gib and --ignore-memory require --all")
            max_panes = 10 if args.max_panes is None else args.max_panes
            max_swap = 8.0 if args.max_swap_gib is None else args.max_swap_gib
            if max_panes < 1 or not (math.isfinite(max_swap) and max_swap > 0 and math.isfinite(args.delay) and args.delay >= 0):
                raise RecoveryError("invalid bulk limit or delay")
            result = engine.resume(args.all, args.delay, args.pane or os.getenv("TMUX_PANE"),
                                   max_panes, max_swap, args.ignore_memory)
            if args.all:
                args.output_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                log_run(args.output_directory, f"resume started={len(result['started'])} shells={len(result['shells'])} "
                        f"deferred={len(result['deferred'])} memory={result['memory']} override={args.ignore_memory}")
            failed = bool(result["failed"] or result["deferred"])
        elif args.command == "preflight":
            result = engine.preflight(args.bundle)
            failed = any(result[key] for key in ("agents_mid_task", "editors_unsaved", "editors_unresponsive"))
        elif args.command == "status":
            result = status(args.output_directory)
            failed = bool(result["invalid"])
        elif args.command == "orphans":
            result = engine.orphans()
        elif args.command == "scans":
            if args.min_minutes < 1:
                raise RecoveryError("scan age must be positive")
            result = {"scans": engine.scans(args.min_minutes)}
        else:
            name = getattr(args, "session", None)
            payload = engine.capture(name)
            if not payload["sessions"]:
                result = {"changed": False, "reason": "no sessions"}
            else:
                scope = "all" if name is None else "session-" + hashlib.sha256(name.encode()).hexdigest()
                result = save(args.output_directory, scope, payload, args.keep_newest, args.keep_days)
            counts = [len(payload["sessions"]), sum(len(s["windows"]) for s in payload["sessions"]),
                      sum(len(w["panes"]) for s in payload["sessions"] for w in s["windows"])]
            busy = [o for o in engine.orphans() if o["cpu"] >= 25.0] if name is None else []
            args.output_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            log_run(args.output_directory, f"{args.command} sessions={counts[0]} windows={counts[1]} panes={counts[2]} "
                    f"changed={result.get('changed')} warnings={len(engine.warnings)}"
                    + "".join(f" orphan={o['pid']}@{o['cpu']}%" for o in busy)
                    + (" :: " + "; ".join(engine.warnings)[:300] if engine.warnings else ""))
        for warning in engine.warnings:
            print("warning: " + warning, file=sys.stderr)
        print(json.dumps(result, ensure_ascii=False))
        if failed:
            sys.exit(1)
    except RecoveryError as error:
        parser.exit(1, f"recovery failed: {error}; existing and partial sessions are preserved\n")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        parser.exit(1, f"recovery failed: {type(error).__name__}; existing and partial sessions are preserved\n")


if __name__ == "__main__":
    main()
