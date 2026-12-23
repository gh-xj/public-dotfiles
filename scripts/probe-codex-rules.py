#!/usr/bin/env python3
"""Probe Codex exec-policy dispatch through loopback and an inert marker executable.

`--record` stores the outcome as the `codex-rule-proof` job record
("<version> <n>/<n>"); `task doctor` reports the rules as proven only while the
installed codex version matches it. A full run takes over a minute, so run it
after a Codex upgrade rather than from `task check`.
"""
import importlib.util
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading

CODEX = str(Path(shutil.which("codex")).resolve())
RULES = Path(__file__).resolve().parents[1] / ".codex/rules/default.rules"
CASES = (
    (("rm", "-rf", "/"), "forbidden"),
    (("git", "push", "--force"), "prompt"),
    (("git", "push", "-f"), "prompt"),
    (("git", "reset", "--hard"), "prompt"),
    (("git", "clean", "-fd"), "prompt"),
    (("find", "/", "-name", "fixture"), "forbidden"),
    (("find", "~", "-name", "fixture"), "forbidden"),
)


class MockResponses(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"object":"list","data":[]}')

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests += 1
        number = self.server.requests
        response = {"id": f"resp_{number}", "model": "fixture", "status": "completed",
                    "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}}
        if number == 1:
            tools = {tool.get("name") for tool in request.get("tools", [])}
            name = next(iter(tools & {"exec_command", "shell_command"}), None)
            if name is None:
                self.server.unexpected = sorted(name for name in tools if name)
                self.send_error(400)
                return
            arguments = {"cmd" if name == "exec_command" else "command": shlex.join(self.server.command)}
            item = {"id": "fc_fixture", "type": "function_call", "call_id": "call_fixture", "name": name,
                    "arguments": json.dumps(arguments), "status": "completed"}
        else:
            item = {"id": "msg_done", "type": "message", "role": "assistant", "status": "completed",
                    "content": [{"type": "output_text", "text": "fixture done", "annotations": []}]}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for kind, value in (
            ("response.created", {"response": response}),
            ("response.output_item.added", {"output_index": 0, "item": item}),
            ("response.output_item.done", {"output_index": 0, "item": item}),
            ("response.completed", {"response": response}),
        ):
            self.wfile.write(("data: " + json.dumps({"type": kind, **value}) + "\n\n").encode())


def verify(label, tokens, decision, bypass):
    with tempfile.TemporaryDirectory(prefix="codex-policy-") as directory:
        root = Path(directory).resolve()
        marker = root / "ran"
        fake = root / "marker"
        fake.write_text('#!/bin/sh\n: > "$(dirname "$0")/ran"\n')
        fake.chmod(0o700)
        codex_home = root / "config"
        rules = codex_home / "rules"
        rules.mkdir(parents=True)
        command = [str(fake), *tokens]
        (rules / "default.rules").write_text(f'prefix_rule(pattern={json.dumps(command)}, decision="{decision}")\n')
        with ThreadingHTTPServer(("127.0.0.1", 0), MockResponses) as server:
            server.command, server.requests = command, 0
            (codex_home / "config.toml").write_text(f'''
model = "fixture"
model_provider = "fixture"
approval_policy = "never"
sandbox_mode = "danger-full-access"
[model_providers.fixture]
name = "fixture"
base_url = "http://127.0.0.1:{server.server_port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
''')
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                args = [CODEX, "exec", "--json", "--ephemeral", "--skip-git-repo-check"]
                if bypass:
                    args.append("--dangerously-bypass-approvals-and-sandbox")
                node = shutil.which("node")  # a node-script codex needs it; codex exec also reads an open stdin
                child_path = ":".join(filter(None, [node and str(Path(node).resolve().parent),
                                                    "/usr/bin:/bin:/usr/sbin:/sbin"]))
                result = subprocess.run(
                    [*args, "offline fixture"], cwd=root, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20,
                    env={"HOME": str(root), "CODEX_HOME": str(codex_home), "PATH": child_path,
                         "NO_PROXY": "127.0.0.1", "HTTPS_PROXY": "http://127.0.0.1:1", "HTTP_PROXY": "http://127.0.0.1:1"},
                )
            finally:
                server.shutdown()
        executed = marker.exists()
        events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
        outputs = [event.get("item", {}).get("aggregated_output", "") for event in events]
        if server.requests < 2 or result.returncode:
            print(result.stderr[-1700:], getattr(server, "unexpected", None))
            raise SystemExit(1)
        assert executed == (decision == "allow"), outputs
        print(f"{label}: {decision}, {'bypass' if bypass else 'never'}, "
              f"{'marker written' if executed else 'marker blocked'}", flush=True)


def record(detail):
    spec = importlib.util.spec_from_file_location("agent_job", Path(__file__).with_name("agent-job.py"))
    job = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(job)
    job.record("codex-rule-proof", True, 90 * 86400, detail)


def main():
    version = subprocess.check_output([CODEX, "--version"], text=True).strip()
    print(version)
    for command, expected in (*CASES, (("git", "push", "--force-with-lease"), None), (("git", "status"), None),
                              (("find", ".", "-name", "fixture"), None)):
        result = subprocess.check_output([CODEX, "execpolicy", "check", "--rules", RULES, "--", *command], text=True)
        assert json.loads(result).get("decision") == expected, (command, result)
    passed = 0
    for bypass in (False, True):
        for command, expected in CASES:
            for decision in ("allow", expected):
                verify(shlex.join(command), command[1:], decision, bypass)
                passed += 1
    if "--record" in sys.argv[1:]:
        record(f"{version.split()[-1]} {passed}/{passed}")


if __name__ == "__main__":
    main()
