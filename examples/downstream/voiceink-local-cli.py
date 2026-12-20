#!/usr/bin/env python3
"""Generate a downstream macosSettings.extraDomains value for VoiceInk Local CLI."""

import argparse
import base64
import json
from pathlib import Path
import re
import shlex


DOMAIN = "com.prakashjoshipax.VoiceInk"
BASELINE = Path(__file__).resolve().parents[2] / "config/macos/settings.json"
PROMPT_ID = "A9F3C2D1-7B4E-4C8A-9D10-5E6F7A8B9C01"
MODE_ID = "C4D5E6F7-8091-4A2B-8C3D-4E5F60718293"
PROMPT_FILE = BASELINE.parents[1] / "voiceink-qwen/prompt.txt"
DEFAULT_WRAPPER = "~/.local/share/voiceink-qwen/bin/voiceink-qwen-cli"


def json_data(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    return {"$data": base64.b64encode(raw).decode()}


def command_template(wrapper):
    if re.fullmatch(r"~/[A-Za-z0-9_./-]+", wrapper):
        return wrapper
    if Path(wrapper).is_absolute():
        return shlex.quote(wrapper)
    raise ValueError("--wrapper must be an absolute path or a shell-safe ~/... path")


def voiceink_extension(baseline, wrapper):
    modes = json.loads(base64.b64decode(baseline["modeConfigurationsV2"]["$data"]))
    right_command = [mode for mode in modes if mode.get("name") == "right command"]
    if len(right_command) != 1:
        raise ValueError("expected one right command mode in the public VoiceInk ledger")
    prompts = json.loads(base64.b64decode(baseline["customPrompts"]["$data"])) if "customPrompts" in baseline else []
    enhancement = {"isAIEnhancementEnabled": True, "selectedAIProvider": "Local CLI", "selectedPrompt": PROMPT_ID}
    right_command[0].update(enhancement)
    qwen_mode = dict(right_command[0], id=MODE_ID, name="Qwen 中文清理", isDefault=False,
                     icon={"value": "sparkles", "kind": "symbol"})
    qwen_prompt = {"id": PROMPT_ID, "title": "Qwen3.5-9B 中文清理", "useSystemInstructions": False,
                   "promptText": PROMPT_FILE.read_text(encoding="utf-8")}
    return {
        "localCLICommandTemplate": command_template(wrapper),
        "localCLITimeoutSeconds": 60.0,
        "modeConfigurationsV2": json_data([mode for mode in modes if mode.get("id") != MODE_ID] + [qwen_mode]),
        "customPrompts": json_data([prompt for prompt in prompts if prompt.get("id") != PROMPT_ID] + [qwen_prompt]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wrapper", default=DEFAULT_WRAPPER,
                        help="absolute path or shell-safe ~/... path to the Local CLI executable")
    parser.add_argument("--data", type=Path, default=BASELINE, help="public macOS settings ledger")
    args = parser.parse_args()
    ledger = json.loads(args.data.read_text(encoding="utf-8"))
    try:
        extension = voiceink_extension(ledger["domains"][DOMAIN], args.wrapper)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps({DOMAIN: extension}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
