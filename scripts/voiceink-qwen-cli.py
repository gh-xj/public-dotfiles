#!/usr/bin/env python3
"""Send VoiceInk's transcript to the local Qwen daemon."""

import errno
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import time


MAX_FRAME = 2_000_000


def extract_transcript(message):
    message = re.sub(r"<custom_vocabulary\b[^>]*>.*?(?:</custom_vocabulary>|\Z)",
                     "", message, flags=re.DOTALL | re.IGNORECASE)
    blocks = re.findall(r"<TRANSCRIPT>(.*?)</TRANSCRIPT>", message, flags=re.DOTALL)
    user_payload = re.search(r"<USER_MESSAGE_PAYLOAD>(.*?)</USER_MESSAGE_PAYLOAD>",
                             message, flags=re.DOTALL)
    if blocks:
        text = blocks[-1]
    else:
        text = user_payload[1] if user_payload else message
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&").strip()


def connect(path, timeout):
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        client.settimeout(timeout)
        client.connect(str(path))
        return client
    except OSError:
        client.close()
        raise


def connect_or_start(base, deadline):
    path = base / "daemon.sock"
    if len(os.fsencode(path)) >= 104:
        raise ValueError("socket path exceeds the macOS limit; set a shorter VOICEINK_QWEN_HOME")
    directory = base.stat()
    if directory.st_uid != os.getuid() or stat.S_IMODE(directory.st_mode) & 0o077:
        raise ValueError("helper directory must belong to this user and have mode 0700")

    def try_connect():
        try:
            return connect(path, max(0.01, deadline - time.monotonic()))
        except OSError as error:
            if error.errno not in (errno.ENOENT, errno.ECONNREFUSED):
                raise
            return None

    client = try_connect()
    if client is not None:
        return client
    with (base / "daemon.lock").open("a") as lock:
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("another Qwen startup has not finished")
                time.sleep(0.1)
        client = try_connect()
        if client is not None:
            return client
        model = Path(os.environ.get("VOICEINK_QWEN_MODEL", base / "models/qwen3.5-9b-4bit")).expanduser().resolve()
        if not (model / "config.json").is_file() or not any(model.glob("*.safetensors")):
            raise ValueError(f"missing local MLX model files in {model}")
        daemon = base / "bin/QwenDaemon.app/Contents/MacOS/QwenDaemon"
        if time.monotonic() >= deadline:
            raise TimeoutError("Qwen startup deadline expired")
        # A daemon killed during inference can leave a socket behind.
        # A failed connect under the startup lock distinguishes it from our live listener.
        try:
            if stat.S_ISSOCK(path.lstat().st_mode):
                path.unlink()
            else:
                raise ValueError(f"expected a Unix socket at {path}")
        except FileNotFoundError:
            pass
        with (base / "daemon.log").open("a") as log:
            process = subprocess.Popen(
                [str(daemon), str(model), str(base / "prompt.txt"), str(path)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log,
                start_new_session=True,
            )
        try:
            while time.monotonic() < deadline:
                code = process.poll()
                if code is not None:
                    raise RuntimeError(f"Qwen daemon exited with status {code}; see {base / 'daemon.log'}")
                client = try_connect()
                if client is not None:
                    return client
                time.sleep(0.1)
            raise TimeoutError(f"Qwen model startup timed out; see {base / 'daemon.log'}")
        except BaseException:
            # Only this process owns the child it just started.
            if process.poll() is None:
                process.kill()
            process.wait()
            raise


def enhance(base, transcript, system_prompt):
    request = json.dumps({"transcript": transcript, "systemPrompt": system_prompt},
                         ensure_ascii=False).encode("utf-8") + b"\n"
    if len(request) > MAX_FRAME:
        raise ValueError("transcript and prompt exceed the local request limit")
    deadline = time.monotonic() + 56
    with connect_or_start(base, deadline) as client:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Qwen request deadline expired")
        client.settimeout(remaining)
        client.sendall(request)
        client.settimeout(max(0.01, deadline - time.monotonic()))
        with client.makefile("rb") as stream:
            response = stream.readline(MAX_FRAME + 1)
    if len(response) > MAX_FRAME or not response.endswith(b"\n"):
        raise ValueError("incomplete or oversized Qwen response")
    result = json.loads(response)
    if result.get("error"):
        raise RuntimeError(result["error"])
    output = result.get("output")
    if not isinstance(output, str) or not output.strip():
        raise ValueError("Qwen returned empty output")
    return output.strip()


def main():
    full_prompt = os.environ.get("VOICEINK_FULL_PROMPT")
    message = os.environ.get("VOICEINK_USER_PROMPT") or full_prompt
    if not sys.stdin.isatty() and (full_prompt is not None or message is None):
        # VoiceInk writes the full prompt to its pipe before it starts waiting.
        stdin_prompt = sys.stdin.read(MAX_FRAME + 1)
        if message is None:
            message = stdin_prompt
    transcript = extract_transcript(message or "")
    if not transcript:
        print("No VoiceInk transcript found.", file=sys.stderr)
        return 2
    bin_dir = Path(__file__).resolve().parent
    default_base = bin_dir.parent if bin_dir.name == "bin" else "~/.local/share/voiceink-qwen"
    base = Path(os.environ.get("VOICEINK_QWEN_HOME", default_base)).expanduser().resolve()
    try:
        output = enhance(base, transcript, os.environ.get("VOICEINK_SYSTEM_PROMPT") or None)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Qwen cleanup failed: {error}", file=sys.stderr)
        return 1
    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
