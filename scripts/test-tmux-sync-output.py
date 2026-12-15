#!/usr/bin/env python3
"""Assert that an isolated tmux client sees completed synchronized frames."""
import errno
import fcntl
import os
from pathlib import Path
import pty
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time

FRAMES = 8

with tempfile.TemporaryDirectory(prefix="tmux-sync-", dir="/tmp") as tmp:
    root = Path(tmp)
    signal_file = root / "start"
    writer = root / "frames.py"
    writer.write_text(rf"""
import os
from pathlib import Path
import time
while not Path({str(signal_file)!r}).exists():
    time.sleep(0.01)
for row in range(1, {FRAMES + 1}):
    position = f"\x1b[{{row}};1H"
    os.write(1, ("\x1b[?2026h" + position + f"interim_frame_{{row:02d}}").encode())
    time.sleep(0.08)
    os.write(1, (position + f"finished_frame_{{row:02d}}" + "\x1b[?2026l").encode())
    time.sleep(0.08)
time.sleep(10)
""")
    tmux = [sys.argv[1] if len(sys.argv) > 1 else "tmux", "-S", str(root / "socket")]
    env = {**os.environ, "HOME": tmp, "TERM": "xterm-256color"}
    env.pop("TMUX", None)
    env.pop("TMUX_PANE", None)
    client = None
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    output = bytearray()

    def command(*args):
        return subprocess.run([*tmux, *args], env=env, check=True, capture_output=True, text=True)

    def pump(deadline):
        while time.monotonic() < deadline:
            if select.select([master], [], [], 0.05)[0]:
                try:
                    output.extend(os.read(master, 65536))
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    return

    try:
        command("-f", "/dev/null", "new-session", "-d", "-s", "sync", sys.executable, str(writer))
        command("set-option", "-g", "status", "off")
        client = subprocess.Popen([*tmux, "attach-session", "-t", "sync"],
                                  env=env, stdin=slave, stdout=slave, stderr=slave)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and not command("list-clients").stdout:
            pump(time.monotonic() + 0.05)
        assert command("list-clients").stdout, "fixture client did not attach"
        signal_file.touch()
        pump(time.monotonic() + 2)
        received = [row for row in range(1, FRAMES + 1) if f"finished_frame_{row:02d}".encode() in output]
        assert received == list(range(1, FRAMES + 1)), f"missing finished frames: received {received}"
        assert b"interim_frame_" not in output, "tmux rendered a frame before synchronized output ended"
        print(f"{command('-V').stdout.strip()}: {len(received)} synchronized frames rendered without interim output")
    finally:
        subprocess.run([*tmux, "kill-server"], env=env, capture_output=True)
        if client is not None:
            if client.poll() is None:
                client.terminate()
            client.wait(timeout=3)
        os.close(master)
        os.close(slave)
