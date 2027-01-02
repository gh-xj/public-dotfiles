#!/usr/bin/env python3
"""Hand a human-only command to xj through a floating Rex layer (or a split pane with --split), and report back when it has run.

The pane prints why above an editable, pre-filled prompt. xj reads it and presses Enter; the exit
status then lands in a status file. Run with --wait in the background and the harness re-invokes the
agent when the command has finished, was closed, or timed out. State in the result JSON:
ran; cancelled or abandoned (never started); interrupted (Enter pressed, pane closed mid-run: it may
have run in part); running (still going at --timeout, pane left open); timeout (never started).

Put every step a program can do into one script, so the human presses Enter only once.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time

# zsh -f ignores user startup files, so the pane only has the Rex server's PATH; add the fixed
# tool directories (never the agent's PATH). $1 banner, $2 prefilled line, $3 cwd, $4 status file,
# $5 base64 --why, reported to Rex (OSC 7501) so the pane shows as blocked while it waits for xj.
PANE = r'''
print -r -- "$1"; print
line=$2
printf '\e]7501;state=blocked:kind=permission:app=agent-handoff:msg=%s\e\\' "$5"
vared -p '%# ' line; typed=$?
printf '\e]7501;state=clear\e\\'
(( typed == 0 )) || { print -r -- '{"exit": null, "state": "cancelled"}' > "$4.tmp"; mv "$4.tmp" "$4"; exit 0 }
if [[ -z ${line//[[:space:]]/} ]]; then print -r -- '{"exit": null, "state": "cancelled"}' > "$4.tmp"; mv "$4.tmp" "$4"; exit 0; fi
: > "$4.started"  # from here on, a closed pane means the command may have run in part
[[ -n $3 ]] && cd -- "$3"
export PATH="$PATH:$HOME/.local/bin:$HOME/.local/state/nix/profiles/home-manager/home-path/bin:/opt/homebrew/bin:$HOME/.local/share/mise/shims:/nix/var/nix/profiles/default/bin"
eval "$line"
rc=$?
python3 -I -c 'import json,sys; print(json.dumps({"state": "ran", "exit": int(sys.argv[1]), "command": sys.argv[2]}))' "$rc" "$line" > "$4.tmp"
mv "$4.tmp" "$4"
print; print -r -- "已完成，exit=$rc，结果已回传。按任意键关闭。"
read -k1
'''


def rex(*args):
    return subprocess.run(["rex", *args], capture_output=True, text=True)


def banner(why, context, impact, cwd):
    lines = ["# 需要你确认并执行（agent 不能代做这一步）", "#", "# 原因: " + why]
    if context:
        lines.append("# 背景: " + context)
    if impact:
        lines.append("# 影响: " + impact)
    if cwd:
        lines.append("# 目录: " + cwd)
    lines += ["#", "# 命令已预填、可编辑：确认后按 Enter 执行，Ctrl-C 放弃。"]
    return "\n".join(lines)


def status_dir():
    root = Path(os.getenv("XDG_RUNTIME_DIR", str(Path.home() / ".cache"))) / "agent-handoff"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def started_marker(status):
    return Path(str(status) + ".started")


def wait(status, block, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if status.exists():
            return json.loads(status.read_text())
        if rex("block", "inspect", block, "--json").returncode:  # pane closed without running
            if status.exists():
                return json.loads(status.read_text())
            return {"state": "interrupted" if started_marker(status).exists() else "abandoned", "exit": None}
        time.sleep(1)
    return {"state": "running" if started_marker(status).exists() else "timeout", "exit": None}


def float_pane(anchor, command, label, focus):
    """Open command in a floating layer over the agent's own window; None if Rex refuses."""
    shown = rex("block", "inspect", anchor, "--json")
    if shown.returncode:
        return None
    info = json.loads(shown.stdout)
    request = {"session_id": info["session_id"], "window_id": info["block"]["window_id"], "focus": focus,
               "bounds": [0.08, 0.2, 0.84, 0.6],
               "layout": {"block": {"flavor": "com.superlogical.terminal.shell", "label": label,
                                    "options": {"shell": "none", "command": command}}}}
    made = rex("api", "call", "-s", info["session_id"], "session.new_layer", json.dumps(request))
    if made.returncode:
        return None
    result = json.loads(made.stdout)
    return result["block_ids"][0], result["layer_id"]


def close_layer(anchor, layer_id):
    shown = rex("block", "inspect", anchor, "--json")
    if shown.returncode == 0:
        rex("api", "call", "-s", json.loads(shown.stdout)["session_id"], "session.close_layer",
            json.dumps({"layer_id": layer_id}))


def main():
    p = argparse.ArgumentParser(prog="agent-handoff", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--why", required=True, help="why a human must run it (one line)")
    p.add_argument("--context", default="", help="what led here: the task and the evidence so far")
    p.add_argument("--impact", default="", help="what the command changes and how to roll back")
    p.add_argument("--cwd", default="", help="directory the command runs in")
    p.add_argument("--label", default="Handoff", help="Rex block label")
    p.add_argument("--no-focus", action="store_true", help="leave focus on the agent pane")
    p.add_argument("--split", action="store_true", help="use a split pane instead of a floating layer")
    p.add_argument("--wait", action="store_true", help="block until the command has run; print the result JSON")
    p.add_argument("--timeout", type=int, default=1800, help="seconds --wait allows xj (default 1800)")
    p.add_argument("command", nargs=argparse.REMAINDER, help="-- COMMAND [ARG...] (shell-quoted into one line)")
    args = p.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        p.error("a command after -- is required")
    if any("\n" in part or "\r" in part for part in command):
        p.error("command parts must be single-line; put multi-step work in a script")
    anchor = os.getenv("REX_BLOCK", "")
    if not anchor:
        raise SystemExit("REX_BLOCK is unset: not inside a Rex pane; give xj the command in prose instead")

    line = shlex.join(command)
    fd, name = tempfile.mkstemp(prefix="h-", suffix=".json", dir=status_dir())
    os.close(fd)
    status = Path(name)
    status.unlink()  # absent means "not finished yet"
    pane_cmd = ["zsh", "-f", "-c", PANE, "zsh", banner(args.why, args.context, args.impact, args.cwd), line,
                args.cwd, str(status), base64.b64encode(args.why.encode()[:2000]).decode()]
    layer = None if args.split else float_pane(anchor, pane_cmd, args.label, not args.no_focus)
    if layer:
        block, layer_id = layer
    else:  # Floating layers need Rex's API; fall back to a split below the agent pane.
        layer_id = None
        made = rex("split", "-b", anchor, "--split=below", "--ratio", "40", "--label", args.label, "--json",
                   "--focus=" + ("false" if args.no_focus else "true"), "--shell=none", "--", *pane_cmd)
        if made.returncode:
            raise SystemExit("rex split failed: " + made.stderr.strip())
        block = json.loads(made.stdout)["block_ids"][0]
    info = {"block": block, "layer": layer_id, "command": line, "status_file": str(status)}
    # Also list it, so it can be found again; the list drops it once the status file exists.
    listed = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "agent-pending.py"), "add",
                             "在 handoff pane 里确认并回车: " + args.label, "--why", args.why, "--block", block,
                             "--done-file", str(status), "--no-float"], capture_output=True, text=True)
    if listed.returncode:
        print("agent-pending add failed: " + listed.stderr.strip()[-200:], file=sys.stderr)
    if not args.wait:
        print(json.dumps(info))
        print("已预填，等 xj 回车。用 --wait（后台运行）可在执行完成时被唤醒。", file=sys.stderr)
        return
    print(json.dumps({**info, "waiting": True}), flush=True)
    result = wait(status, block, args.timeout)
    # A ran pane closes itself on keypress and a running one must not be killed; others would linger.
    if layer_id and result["state"] not in ("ran", "running"):
        close_layer(anchor, layer_id)
    if result["state"] != "running":
        started_marker(status).unlink(missing_ok=True)
    print(json.dumps({**info, **result}))
    if result["state"] == "ran" and result["exit"] == 0:
        return
    raise SystemExit(1)


if __name__ == "__main__":
    main()
