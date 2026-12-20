#!/usr/bin/env python3
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("voiceink-qwen-cli.py")
spec = importlib.util.spec_from_file_location("voiceink_qwen_cli", SCRIPT)
cli = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(cli)


class VoiceInkQwenTest(unittest.TestCase):
    def test_transcript_extraction(self):
        self.assertEqual(cli.extract_transcript(
            "<TRANSCRIPT>old</TRANSCRIPT>"
            "<custom_vocabulary><TRANSCRIPT>ignore</TRANSCRIPT></custom_vocabulary>"
            "<TRANSCRIPT> 你好 &lt;x&gt; &amp; &amp;lt; </TRANSCRIPT>"),
            "你好 <x> & &lt;")
        self.assertEqual(cli.extract_transcript(
            "<custom_vocabulary>names</custom_vocabulary> plain <T>"), "plain <T>")
        self.assertEqual(cli.extract_transcript(
            "<SYSTEM_MESSAGE>instructions</SYSTEM_MESSAGE>"
            "<USER_MESSAGE_PAYLOAD>plain speech</USER_MESSAGE_PAYLOAD>"), "plain speech")
        self.assertEqual(cli.extract_transcript("<custom_vocabulary>no transcript"), "")
        self.assertEqual(cli.extract_transcript("   "), "")

    def test_cli_io(self):
        # Keep the test independent of VoiceInk, Swift and model files.
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="vi-qwen-") as temporary:
            base = Path(temporary)
            env = {key: value for key, value in os.environ.items() if not key.startswith("VOICEINK_")}
            env.update(VOICEINK_QWEN_HOME=str(base), VOICEINK_SYSTEM_PROMPT="instructions")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(str(base / "daemon.sock"))
                server.listen()
                server.settimeout(5)
                for response, code, stdout in (
                    ({"output": "清理文本"}, 0, "清理文本"),
                    ({"error": "model failed"}, 1, ""),
                    ({"output": " "}, 1, ""),
                ):
                    env["VOICEINK_USER_PROMPT"] = "<custom_vocabulary>skip</custom_vocabulary><TRANSCRIPT>语音</TRANSCRIPT>"
                    env["VOICEINK_FULL_PROMPT"] = "full prompt"
                    with subprocess.Popen([sys.executable, SCRIPT], env=env, stdin=subprocess.PIPE,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
                        process.stdin.write(env["VOICEINK_FULL_PROMPT"])
                        process.stdin.close()
                        with server.accept()[0] as client, client.makefile("rb") as stream:
                            client.settimeout(5)
                            self.assertEqual(json.loads(stream.readline()),
                                             {"transcript": "语音", "systemPrompt": "instructions"})
                            client.sendall(json.dumps(response).encode() + b"\n")
                        self.assertEqual(process.wait(timeout=5), code)
                        self.assertEqual(process.stdout.read(), stdout)
                        self.assertEqual(bool(process.stderr.read()), bool(code))

            env.pop("VOICEINK_USER_PROMPT")
            env.pop("VOICEINK_FULL_PROMPT")
            result = subprocess.run([sys.executable, SCRIPT], input=" ", env=env,
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
