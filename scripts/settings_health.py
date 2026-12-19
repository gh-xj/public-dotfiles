"""Live Claude settings health for doctor: undeclared entries and hook commands that cannot run."""
import json
import os
from pathlib import Path
import re
import shutil

MUTABLE = (".claude/settings.json", ".codex/config.toml", ".codex/hooks.json")


def read_json(path):
    try:
        value = json.loads(path.read_text()) if path.stat().st_size <= 4 * 1024 * 1024 else {}
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def hook_commands(settings):
    """Yield (event, command) for every command hook in a settings dict."""
    hooks = settings.get("hooks")
    for event, groups in (hooks.items() if isinstance(hooks, dict) else ()):
        for group in groups if isinstance(groups, list) else ():
            for hook in group.get("hooks", []) if isinstance(group, dict) else ():
                if isinstance(hook, dict) and isinstance(hook.get("command"), str):
                    yield event, hook["command"]


def hook_executable(command, home):
    """The leading program of a hook command when it is a plain path or name; None for shell snippets."""
    token = command.split(None, 1)[0] if command.strip() else ""
    if not re.fullmatch(r"[A-Za-z0-9_./~$-]+(\{HOME\})?", token.replace("${HOME}", "$HOME")):
        return None
    return token.replace("${HOME}", str(home)).replace("$HOME", str(home)).replace("~", str(home), 1)


def settings_undeclared(home, repo, targets=MUTABLE):
    """Live Claude settings the repo does not declare, plus hook commands that cannot run.
    Names and counts only: command text is never reported except a missing script path or program name."""
    relative = ".claude/settings.json"
    if relative not in targets:
        return {}
    live, declared = read_json(home / relative), read_json(repo / "config/claude/settings.json")
    if not (home / relative).exists():
        return {relative: {"state": "missing"}}
    declared_commands = {command for _, command in hook_commands(declared)}
    undeclared_hooks, missing = {}, []
    for event, command in hook_commands(live):
        if command not in declared_commands:
            undeclared_hooks[event] = undeclared_hooks.get(event, 0) + 1
        program = hook_executable(command, home)
        if program and not (shutil.which(program) if "/" not in program else os.access(program, os.X_OK)):
            missing.append(f"{event}: {program.replace(str(home), '~')}")
    permissions = {kind: sum(1 for entry in (live.get("permissions") or {}).get(kind, [])
                             if entry not in (declared.get("permissions") or {}).get(kind, []))
                   for kind in ("allow", "deny")}
    return {relative: {"undeclared_keys": sorted(set(live) - set(declared)),
                       "undeclared_hooks": undeclared_hooks,
                       "undeclared_permissions": {kind: count for kind, count in permissions.items() if count},
                       "missing_hook_commands": sorted(set(missing))}}
