#!/usr/bin/env python3
"""Check the CJK input contract without loading a live Karabiner profile."""
import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / ".config/karabiner"
ASSETS = ROOT / "assets/complex_modifications"
KEY_EVENTS = {"key_code", "pointing_button", "consumer_key_code"}


def nodes(data):
    if isinstance(data, dict):
        yield data
        for value in data.values():
            yield from nodes(value)
    elif isinstance(data, list):
        for value in data:
            yield from nodes(value)


def cjk_rules(rules):
    return {rule["description"]: rule for rule in rules
            if rule["description"].startswith("[xj]") and any("select_input_source" in node for node in nodes(rule))}


def verify(profile, catalog):
    profile_rules = profile.get("complex_modifications", {}).get("rules", [])
    mirror = cjk_rules(profile_rules)
    assert len(mirror) == 3 and mirror == cjk_rules(catalog), "CJK rules must match the asset catalog"
    escape_remapped = any(item.get("from", {}).get("key_code") == "escape"
                          for item in profile.get("simple_modifications", []))
    if escape_remapped:
        assert all(manipulator.get("from", {}).get("key_code") != "escape"
                   for rule in profile_rules for manipulator in rule["manipulators"]), "physical Esc is remapped before complex rules"
    for rule in profile_rules + catalog:
        for node in nodes(rule):
            assert "shell_command" not in node, rule["description"]
            if node.get("key_code") == "spacebar" and isinstance(node.get("modifiers"), list):
                mods = {modifier.removeprefix("left_").removeprefix("right_") for modifier in node["modifiers"]}
                assert not {"control", "option"} <= mods, rule["description"]
        for item in rule["manipulators"]:
            direct = item.get("to", [])
            alone = item.get("to_if_alone", [])
            if any("select_input_source" in event for event in direct):
                assert any(KEY_EVENTS & event.keys() for event in direct), rule["description"]
            if any("select_input_source" in event for event in alone):
                assert KEY_EVENTS & alone[-1].keys(), rule["description"]


def main():
    profiles = json.loads((ROOT / "karabiner.json").read_text())["profiles"]
    assets = {path.name: json.loads(path.read_text())["rules"] for path in ASSETS.glob("*.json")}
    catalog = assets["xjm-rules.json"]
    for profile in profiles:
        verify(profile, catalog)
    for rules in assets.values():
        assert not any("shell_command" in node for node in nodes(rules))

    for replacement in (None, {"shell_command": "true"}, {"key_code": "spacebar", "modifiers": ["left_control", "right_option"]}):
        profile, mirror = copy.deepcopy((profiles[0], catalog))
        for rules in (profile["complex_modifications"]["rules"], mirror):
            shift = next(item["to_if_alone"] for rule in cjk_rules(rules).values()
                         for item in rule["manipulators"] if "to_if_alone" in item)
            shift.pop()
            if replacement:
                shift.append(replacement)
        try:
            verify(profile, mirror)
        except AssertionError:
            continue
        raise AssertionError("invalid input-source action passed")
    profile = copy.deepcopy(profiles[0])
    next(iter(cjk_rules(profile["complex_modifications"]["rules"]).values()))["manipulators"].append({})
    try:
        verify(profile, catalog)
    except AssertionError:
        print("Karabiner CJK mirror and input-source action fixtures passed")
    else:
        raise AssertionError("divergent CJK mirror passed")


if __name__ == "__main__":
    main()
