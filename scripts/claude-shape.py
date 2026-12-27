#!/usr/bin/env python3
"""Transparent `claude` wrapper that mirrors Claude Code's vim mode in the terminal cursor.

Claude Code vim mode hides the terminal cursor and never emits DECSCUSR, so the
cursor shape cannot show INSERT versus NORMAL. Inside a Rex pane this wrapper
runs the real binary on a PTY with CLAUDE_CODE_NATIVE_CURSOR=1 and injects a
bar (CSI 6 q) for INSERT or a block (CSI 2 q) for NORMAL.

Both launch paths default to terminal images and full-screen rendering when
TERM_PROGRAM=rex. Existing Claude environment values take precedence.

Resuming without --model remaps a retired transcript model to its replacement, read as a JSON object
{old: new} from CLAUDE_SHAPE_RETIRED_MODELS or ~/.config/claude-shape/retired-models.json.

Environment: CLAUDE_CURSOR_SHAPE=0 disables cursor shaping; CLAUDE_CURSOR_SHAPE_DEBUG=FILE
appends a log; CLAUDE_CURSOR_SHAPE_REAL_BIN overrides the real binary.
"""
import errno
import fcntl
import glob
import json
import os
import pty
import queue
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
import tty

BAR, BLOCK, RESET = b"\x1b[6 q", b"\x1b[2 q", b"\x1b[0 q"
ALT_SCREEN = b"\x1b[?1049h"
SUBCOMMANDS = frozenset(
    "accept-program agents attach auth auto-mode doctor gateway import install logs mcp plugin plugins "
    "purge respawn rm setup-token stop kill ultrareview update upgrade".split())
PASSTHROUGH_FLAGS = frozenset({"-p", "--print", "--version", "--help", "-h", "--bg", "--background"})
OSC_LIKE = (ord("]"), ord("P"), ord("^"), ord("_"))  # OSC, DCS, PM, APC introducers
SETTLE = 0.015  # seconds of output silence before asking Rex for the screen


def debug(message):
    path = os.environ.get("CLAUDE_CURSOR_SHAPE_DEBUG")
    if path:
        try:
            with open(path, "a") as log:
                log.write(f"{time.time():.3f} [{os.getpid()}] {message}\n")
        except OSError:
            pass


def real_binary():
    """The first executable `claude` that is not this wrapper."""
    here = os.path.realpath(__file__)
    versions = os.path.expanduser("~/.local/share/claude/versions")
    candidates = [os.environ.get("CLAUDE_CURSOR_SHAPE_REAL_BIN"), os.path.expanduser("~/.local/bin/claude")]
    try:
        found = []
        for name in os.listdir(versions):
            match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", name)
            if match:
                found.append((tuple(map(int, match.groups())), os.path.join(versions, name)))
        candidates += [path for _, path in sorted(found, reverse=True)]
    except OSError:
        pass
    for candidate in candidates:
        if candidate and os.path.exists(candidate):
            resolved = os.path.realpath(candidate)
            if resolved != here and os.path.isfile(resolved) and os.access(resolved, os.X_OK):
                return resolved
    return None


def retired_models():
    """{old: new} model ids; a missing or malformed file maps nothing."""
    path = os.environ.get("CLAUDE_SHAPE_RETIRED_MODELS") or os.path.expanduser(
        "~/.config/claude-shape/retired-models.json")
    try:
        with open(path) as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or not all(isinstance(new, str) and new for new in data.values()):
        return {}
    return data


def options(args):
    """The arguments before `--`; everything after it is prompt text."""
    return args[:args.index("--")] if "--" in args else args


def has_model_flag(args):
    return any(arg == "--model" or arg.startswith("--model=") for arg in options(args))


def resume_session(args):
    """The session id being resumed, or None."""
    head = options(args)
    for i, arg in enumerate(head):
        if arg in ("--resume", "-r"):
            value = head[i + 1] if i + 1 < len(head) else ""
        elif arg.startswith("--resume="):
            value = arg.partition("=")[2]
        else:
            continue
        return value if re.fullmatch(r"[0-9a-fA-F-]{36}", value) else None
    return None


def transcript_model(session):
    """The model of the last assistant message in a session transcript, or None."""
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    model = None
    for path in glob.glob(os.path.join(glob.escape(config), "projects", "*", f"{session}.jsonl")):
        try:
            with open(path, errors="replace") as transcript:
                for line in transcript:
                    if '"assistant"' not in line:
                        continue
                    try:
                        entry = json.loads(line)
                        found = entry["message"]["model"] if entry["type"] == "assistant" else None
                    except (ValueError, KeyError, TypeError):
                        continue
                    if isinstance(found, str) and not found.startswith("<"):
                        model = found
        except OSError:
            continue
    return f"{model}[1m]" if model and model.endswith("-max") else model


def resume_model_args(args):
    """Add --model when a resumed transcript's model is retired. An explicit --model always wins."""
    session = resume_session(args)
    if not session or has_model_flag(args):
        return args
    mapping = retired_models()
    new = mapping.get(transcript_model(session)) if mapping else None
    if not new:
        return args
    end = len(options(args))
    return [*args[:end], "--model", new, *args[end:]]


def should_wrap(args, env=None, interactive=None):
    """Wrap only interactive sessions inside Rex; everything else goes to the real binary."""
    env = os.environ if env is None else env
    if interactive is None:
        interactive = os.isatty(0) and os.isatty(1)
    if env.get("CLAUDE_CURSOR_SHAPE", "").lower() in ("0", "off", "false", "no"):
        return False
    if not interactive or not env.get("REX_BLOCK"):
        return False
    if any(arg in PASSTHROUGH_FLAGS for arg in args):
        return False
    return not (args and not args[0].startswith("-") and args[0] in SUBCOMMANDS)


def declared_path(env):
    """PATH as .zshenv declares it, or "" when zsh cannot say."""
    clean = {key: env[key] for key in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME") if key in env}
    try:
        done = subprocess.run(["/bin/zsh", "-c", "print -rn -- $PATH"], env=clean, capture_output=True,
                              text=True, timeout=5)
    except Exception as error:
        debug(f"path error: {error}")
        return ""
    return done.stdout if done.returncode == 0 else ""


def allow_downloads():
    """Let claude and its shells read online-only (Dropbox) files.

    Rex starts processes with downloads off, so the read fails with "Resource deadlock avoided";
    the policy is inherited by children. getiopolicy/setiopolicy (3, 0): materialize dataless files.
    """
    if sys.platform != "darwin":
        return
    try:
        import ctypes
        ctypes.CDLL(None).setiopolicy_np(3, 0, 2)
    except (OSError, AttributeError) as error:
        debug(f"iopolicy error: {error}")


def claude_environment():
    env = os.environ.copy()
    # Rex resumes a session from its server's own PATH (system directories only), and Claude Code hands
    # that PATH to every agent shell, over what .zshenv sets.
    current = env.get("PATH", "")
    if current and "/profiles/home-manager/home-path/bin" not in current:
        declared = declared_path(env)
        if declared:
            env["PATH"] = ":".join(dict.fromkeys([*declared.split(":"), *filter(None, current.split(":"))]))
    if env.get("TERM_PROGRAM", "").lower() == "rex":
        env.setdefault("CLAUDE_CODE_FORCE_TERMINAL_IMAGES", "1")
        env.setdefault("CLAUDE_CODE_NO_FLICKER", "1")
    return env


class OutputState:
    """Tracks escape sequences and UTF-8 characters, so injection never splits either."""

    def __init__(self):
        self.state = 0  # 0 ground, 1 ESC, 2 CSI, 3 string body, 4 ESC inside string
        self.need = 0  # continuation bytes still owed by the current character

    def feed(self, data):
        for byte in data:
            if self.state == 0:
                if self.need and 0x80 <= byte < 0xC0:
                    self.need -= 1
                else:
                    self.need = 3 if 0xF0 <= byte < 0xF8 else 2 if 0xE0 <= byte < 0xF0 else 1 if 0xC0 <= byte < 0xE0 else 0
                self.state = 1 if byte == 27 else 0
            elif self.state == 1:
                if byte == 91:
                    self.state = 2
                elif byte in OSC_LIKE:
                    self.state = 3
                else:
                    self.state = 1 if byte == 27 else 0
            elif self.state == 2:
                self.state = 0 if 64 <= byte <= 126 else 2
            elif self.state == 3:
                self.state = 0 if byte == 7 else 4 if byte == 27 else 3
            else:
                self.state = 0 if byte == 92 else 4 if byte == 27 else 3
        return self.state == 0 and not self.need


def scan_input(data):
    """Return (escape_seen, ctrl_c_seen) for a chunk of terminal input.

    The kitty keyboard protocol sends Esc as CSI 27 u and Ctrl+C as CSI 99;5 u.
    Arrows, SS3 keys, and escape sequences that do not end the chunk are not Esc;
    a lone trailing ESC and Alt+key (ESC then a byte) count as Esc.
    """
    escape = ctrl_c = False
    i, n = 0, len(data)
    while i < n:
        byte = data[i]
        if byte == 27:
            if i + 1 >= n:
                escape = True
                break
            nxt = data[i + 1]
            if nxt == 91:  # CSI
                j = i + 2
                while j < n and not 64 <= data[j] <= 126:
                    j += 1
                if j >= n:
                    break  # split sequence: wait for the rest
                if data[j] == ord("u"):
                    key, mods = parse_csi_u(data[i + 2:j])
                    escape = escape or key == 27 or (key == 91 and bool(mods & 4))
                    ctrl_c = ctrl_c or (key == 99 and bool(mods & 4))
                i = j + 1
            elif nxt in OSC_LIKE:
                j = i + 2
                while j < n and data[j] != 7 and not (data[j] == 27 and data[j + 1:j + 2] == b"\\"):
                    j += 1
                if j >= n:
                    break
                i = j + (1 if data[j] == 7 else 2)
            elif nxt == 79:  # SS3 (application-mode arrows)
                i += 3
            else:
                escape = True
                i += 1
            continue
        if byte == 3:
            ctrl_c = True
        i += 1
    return escape, ctrl_c


def parse_csi_u(body):
    try:
        fields = body.decode("ascii").split(";")
        key = int(fields[0].split(":")[0] or 0)
        mods = int(fields[1].split(":")[0]) - 1 if len(fields) > 1 else 0
        return key, mods
    except (ValueError, UnicodeDecodeError):
        return 0, 0


def parse_mode(screen):
    """Mode shown by the last non-empty screen line, or None when it says nothing."""
    lines = [line for line in screen.splitlines() if line.strip()]
    last = lines[-1] if lines else ""
    if "-- INSERT --" in last:
        return "insert"
    if "-- NORMAL --" in last:
        return "normal"
    if any(hint in last for hint in ("▸▸", "shift+tab", "? for shortcuts")):
        return "normal"
    return None


def query_mode(rex, block):
    try:
        done = subprocess.run([rex, "capture", "-b", block, "--trim"], capture_output=True, text=True, timeout=2)
    except Exception as error:
        debug(f"verify error: {error}")
        return None
    if done.returncode:
        debug(f"verify failed rc={done.returncode}: {done.stderr.strip()[:120]}")
        return None
    return parse_mode(done.stdout)


def terminal_size():
    try:
        size = os.get_terminal_size(1)
        return size.lines, size.columns
    except OSError:
        return 24, 80


def set_winsize(fd, rows, cols):
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    except OSError:
        pass


def write_all(fd, data):
    view = memoryview(data)
    while view:
        try:
            view = view[os.write(fd, view):]
        except InterruptedError:
            continue
        except OSError as error:
            if error.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                select.select([], [fd], [], 0.05)
                continue
            raise


def spawn(real, args, slave):
    pid = os.fork()
    if pid:
        return pid
    try:
        os.setsid()
        fcntl.ioctl(slave, termios.TIOCSCTTY, 0)
        for fd in (0, 1, 2):
            os.dup2(slave, fd)
        if slave > 2:
            os.close(slave)
        env = claude_environment()
        env["CLAUDE_CODE_NATIVE_CURSOR"] = "1"
        os.execve(real, ["claude", *args], env)
    except BaseException as error:
        try:
            os.write(2, f"claude-shape: exec failed: {error}\n".encode())
        except OSError:
            pass
    os._exit(127)


def reap(pid):
    deadline = time.monotonic() + 0.5
    while True:
        try:
            done, status = os.waitpid(pid, os.WNOHANG)
        except ChildProcessError:
            return 0
        if done:
            break
        if time.monotonic() > deadline:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
            _, status = os.waitpid(pid, 0)
            break
        time.sleep(0.02)
    if os.WIFEXITED(status):
        return os.WEXITSTATUS(status)
    return 128 + os.WTERMSIG(status) if os.WIFSIGNALED(status) else 0


class Shape:
    """Current mode and the pending cursor-shape escape to inject."""

    def __init__(self):
        self.mode, self.pending, self.tail = "insert", BAR, b""

    def set(self, mode, why):
        if mode != self.mode:
            self.mode, self.pending = mode, BAR if mode == "insert" else BLOCK
            debug(f"mode -> {mode} ({why})")

    def watch(self, data):
        """Queue the shape again when output enters the alternate screen, which may split across reads."""
        seen = self.tail + data
        self.tail = seen[1 - len(ALT_SCREEN):]
        if ALT_SCREEN in seen:
            self.pending = BAR if self.mode == "insert" else BLOCK


def proxy(real, args):
    rex = shutil.which("rex") or os.path.expanduser("~/.local/bin/rex")
    block = os.environ.get("REX_BLOCK", "")
    rows, cols = terminal_size()
    master, slave = pty.openpty()
    set_winsize(slave, rows, cols)
    pid = spawn(real, args, slave)
    os.close(slave)
    saved = None
    try:
        saved = termios.tcgetattr(0)
        tty.setraw(0)
    except termios.error:
        saved = None

    shape, output, results = Shape(), OutputState(), queue.Queue()
    between = True  # output stands between sequences and characters
    verify = {"wanted": True, "running": False, "again": False}
    flags = {"stop": False}
    last_output = 0.0
    # Signals and the verify thread write here, so select() can block while idle.
    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_r, False)
    os.set_blocking(wake_w, False)

    def want_verify():
        verify["again" if verify["running"] else "wanted"] = True

    def start_verify():
        verify["wanted"], verify["running"], verify["again"] = False, True, False
        threading.Thread(target=run_verify, daemon=True).start()

    def run_verify():
        results.put(query_mode(rex, block))
        try:
            os.write(wake_w, b"\0")
        except OSError:  # full pipe already wakes the loop; closed pipe means it has ended
            pass

    def on_term(sig, *_):
        try:
            os.kill(pid, sig)
        except OSError:
            pass
        flags["stop"] = True

    def on_winch(*_):
        set_winsize(master, *terminal_size())
        try:
            os.kill(pid, signal.SIGWINCH)
        except OSError:
            pass
        want_verify()

    previous_wakeup = signal.set_wakeup_fd(wake_w, warn_on_full_buffer=False)
    signal.signal(signal.SIGWINCH, on_winch)
    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGHUP, on_term)
    stdin_open, status = True, 0
    try:
        while not flags["stop"]:
            timeout = None  # a pending shape waits for more output, which wakes select()
            if verify["wanted"] and not verify["running"]:
                timeout = max(0.0, SETTLE - (time.monotonic() - last_output))
            try:
                ready, _, _ = select.select([master, wake_r] + ([0] if stdin_open else []), [], [], timeout)
            except (InterruptedError, OSError):
                ready = []
            if wake_r in ready:
                try:
                    os.read(wake_r, 4096)
                except BlockingIOError:
                    pass
            if 0 in ready:
                try:
                    data = os.read(0, 65536)
                except OSError:
                    data = b""
                if not data:
                    stdin_open = False
                else:
                    escape, ctrl_c = scan_input(data)
                    debug(f"input {len(data)}B esc={escape} ctrl_c={ctrl_c}")
                    if escape:
                        shape.set("normal", "Esc")
                    if escape or ctrl_c:
                        want_verify()
                    try:
                        write_all(master, data)
                    except OSError:
                        pass
            if master in ready:
                try:
                    data = os.read(master, 65536)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    data = b""
                if not data:
                    break
                last_output = time.monotonic()
                if b"-- INSERT --" in data:
                    shape.set("insert", "output INSERT")
                    want_verify()
                elif b"-- NORMAL --" in data:
                    shape.set("normal", "output NORMAL")
                    want_verify()
                write_all(1, data)
                between = output.feed(data)
                shape.watch(data)
            while True:
                try:
                    mode = results.get_nowait()
                except queue.Empty:
                    break
                verify["running"] = False
                if mode:
                    shape.set(mode, "verify")
                if verify["again"]:
                    want_verify()
            if verify["wanted"] and not verify["running"] and time.monotonic() - last_output >= SETTLE:
                start_verify()
            if shape.pending and between:
                try:
                    write_all(1, shape.pending)
                except OSError:
                    pass
                shape.pending = None
    finally:
        try:
            write_all(1, RESET)
        except OSError:
            pass
        if saved is not None:
            try:
                termios.tcsetattr(0, termios.TCSADRAIN, saved)
            except termios.error:
                pass
        status = reap(pid)
        signal.set_wakeup_fd(previous_wakeup)
        for fd in (master, wake_r, wake_w):
            try:
                os.close(fd)
            except OSError:
                pass
    return status


def main():
    real, args = real_binary(), sys.argv[1:]
    if real is None:
        sys.stderr.write("claude-shape: cannot find the real claude binary\n")
        return 127
    allow_downloads()
    args = resume_model_args(args)
    if not should_wrap(args):
        os.execve(real, ["claude", *args], claude_environment())
    return proxy(real, args)


if __name__ == "__main__":
    sys.exit(main())
