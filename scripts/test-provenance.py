#!/usr/bin/env python3
"""Fixture tests for managed command provenance."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.dont_write_bytecode = True
root = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("provenance", root / "scripts/provenance.py")
provenance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(provenance)

with tempfile.TemporaryDirectory(prefix="provenance-") as tmp:
    base = Path(tmp)
    home, profile, brew = base / "home", base / "profile", base / "brew"
    shims = home / ".local/share/mise/shims"
    installed_node = home / ".local/share/mise/installs/node/1/bin"
    for directory in (profile / "home-path/bin", shims, installed_node, brew / "bin"):
        directory.mkdir(parents=True)
    def executable(path):
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
    executable(profile / "home-path/bin/task")
    for command in ("node", "npm", "npx", "corepack"):
        executable(shims / command)
        executable(installed_node / command)
    mise_binary = profile / "home-path/bin/mise"
    mise_binary.write_text("#!/bin/sh\n"
                           '[ "$1 $2" = "which --quiet" ] && [ "$MISE_OFFLINE" = 1 ] && '
                           '[ "$MISE_NOT_FOUND_AUTO_INSTALL" = 0 ] || exit 2\n'
                           f'target="{installed_node}/$3"\n'
                           '[ -x "$target" ] || { echo "not currently active" >&2; exit 1; }\n'
                           'printf "%s\\n" "$target"\n')
    mise_binary.chmod(0o755)
    executable(brew / "bin/task")
    brewfile = base / "Brewfile"
    brewfile.write_text("")
    mise = base / "mise.toml"
    mise.write_text('[tools]\nnode = "1"\n')
    path = os.pathsep.join((str(profile / "home-path/bin"), str(home / ".local/share/mise/shims")))
    declared, issues, notices = provenance.audit(home, profile, [brewfile], mise, path)
    assert "task" in declared and "node" in declared and not issues
    duplicate = path + os.pathsep + str(brew / "bin")
    assert any(f.label.startswith("task ") and f.state == "duplicate"
               for f in provenance.audit(home, profile, [brewfile], mise, duplicate)[1])
    assert provenance.Finding("node [mise]", "missing") in provenance.audit(
        home, profile, [brewfile], mise, str(profile / "home-path/bin"))[1]
    assert not provenance.audit(home, profile, [brewfile], mise, path + os.pathsep + str(installed_node))[1]
    for command in ("node", "npm", "npx", "corepack"):
        executable(brew / "bin" / command)
    original_label = provenance.label
    def fixture_label(directory, fixture_home, fixture_profile):
        return "homebrew" if directory == brew / "bin" else original_label(directory, fixture_home, fixture_profile)
    with patch.object(provenance, "label", side_effect=fixture_label):
        wrong_path = os.pathsep.join((str(profile / "home-path/bin"), str(brew / "bin")))
        mismatches = provenance.audit(home, profile, [brewfile], mise, wrong_path)[1]
        assert all(provenance.Finding(command + " [mise]", "owner mismatch", ("homebrew",))
                   in mismatches for command in ("node", "npm", "npx", "corepack"))
        overlaps = {"node": {"providers": ["mise", "homebrew"], "first": "mise", "reason": "test fixture"}}
        _, overlap_issues, overlap_notices = provenance.audit(home, profile, [brewfile], mise, duplicate, overlaps)
        assert not any(f.label == "node [mise]" for f in overlap_issues)
        assert provenance.Finding("node [mise]", "declared coexistence", ("mise", "homebrew")) in overlap_notices
        reversed_path = wrong_path + os.pathsep + str(shims)
        assert provenance.Finding("node [mise]", "duplicate", ("homebrew", "mise")) in provenance.audit(
            home, profile, [brewfile], mise, reversed_path, overlaps)[1]
        (installed_node / "node").unlink()
        _, ahead, notices = provenance.audit(home, profile, [brewfile], mise, duplicate, overlaps)
        assert provenance.Finding("node [mise]", "shadowed-by-inactive-shim", ("homebrew",)) in ahead
        _, behind, notices = provenance.audit(home, profile, [brewfile], mise, reversed_path, overlaps)
        assert provenance.Finding("node [mise]", "owner mismatch", ("homebrew",)) in behind
        assert provenance.Finding("node [mise]", "inactive-shim", ("mise",)) in notices
    cargo_bin = home / ".cargo/bin"
    cargo_bin.mkdir(parents=True)
    executable(cargo_bin / "rustc")
    rust = base / "rust.toml"
    rust.write_text('[tools]\nrust = "1"\n')
    def rust_findings():
        found = provenance.audit(home, profile, [brewfile], rust,
                                 os.pathsep.join((str(cargo_bin), str(profile / "home-path/bin"))))[1]
        return [f for f in found if f.label == "rustc [mise]"]
    mise_script = mise_binary.read_text()
    assert rust_findings() == [provenance.Finding("rustc [mise]", "owner mismatch", ("legacy-ecosystem",))]
    mise_binary.write_text(mise_script.replace(f'target="{installed_node}/$3"', f'target="{cargo_bin}/$3"'))
    assert not rust_findings()
    mise_binary.write_text(mise_script)
    local = home / ".local/bin"
    local.mkdir(parents=True)
    executable(local / "task")
    assert provenance.Finding("task [nix]", "owner mismatch", ("user-local",)) in provenance.audit(
        home, profile, [brewfile], mise, str(local))[1]
    overlay = base / "Brewfile.overlay"
    overlay.write_text('brew "mosh"\n')
    brewfile.write_text('brew "duti"\n')
    assert provenance.brew_commands([brewfile, overlay], None) == (set(), [provenance.Finding("brew", "missing")])

    cellar = brew / "Cellar"
    keg = cellar / "duti/1.0"
    (keg / "bin").mkdir(parents=True)
    (keg / "INSTALL_RECEIPT.json").write_text(json.dumps({"source": {"tap": "example/tap"}}))
    executable(keg / "bin/duti-helper")
    brew_probe = brew / "bin/brew"
    brew_probe.write_text(f'#!/bin/sh\n[ "$*" = --cellar ] || exit 2\nprintf "%s\\n" "{cellar}"\n')
    brew_probe.chmod(0o755)
    brewfile.write_text('brew "example/tap/duti"\nbrew "example/tap/duti"\nbrew "other/tap/duti"\n')
    assert provenance.brew_commands([brewfile, overlay], str(brew_probe)) == (
        {"duti-helper"},
        [provenance.Finding("brew:mosh", "missing"), provenance.Finding("brew:other/tap/duti", "missing")],
    )
    (keg / "INSTALL_RECEIPT.json").write_text("{")
    assert provenance.brew_commands([brewfile], str(brew_probe))[1][0].state == "lookup-error"
    brew_probe.write_text('#!/bin/sh\necho "Permission denied" >&2\nexit 1\n')
    assert provenance.brew_commands([brewfile], str(brew_probe))[1] == [
        provenance.Finding("brew inventory", "lookup-blocked")]
    brewfile.write_text('brew "duti"\n')

    overlay.write_text('brew "steipete/tap/imsg"\ncask "zed" if true # editor\n'
                       'mas "WhatsApp Messenger", id: 310633997\n# setapp "Timing" # time tracking\n# CleanShot X note\n')
    ledger = provenance.app_ledger([brewfile, overlay])
    assert ledger == {"brew": {"duti", "imsg"}, "cask": {"zed"}, "mas": {"310633997"}, "setapp": {"Timing"}}
    installed = {"brew": {"duti": "duti", "imsg": "steipete/tap/imsg", "libmtp": "libmtp"},
                 "cask": {"zed": "zed", "timing": "timing"}, "mas": {"310633997": "WhatsApp", "409201541": "Pages"},
                 "setapp": {"Yoink": "Yoink"}}
    assert provenance.audit_apps(ledger, installed, [], []) == [
        "undeclared brew: libmtp", "undeclared cask: timing", "undeclared mas: 409201541 (Pages)",
        "undeclared setapp: Yoink", "missing setapp: Timing"]
    assert provenance.audit_apps(ledger, {}, [("mas", "list failed")], []) == ["mas inventory: list failed"]

    apps, setapp_apps = base / "Applications", base / "Applications/Setapp"
    def app(directory, name, bundle):
        (directory / f"{name}.app/Contents").mkdir(parents=True)
        (directory / f"{name}.app/Contents/Info.plist").write_bytes(provenance.plistlib.dumps({"CFBundleIdentifier": bundle}))
    app(apps, "Timing", "info.eurocomp.Timing2")
    app(setapp_apps, "Timing", "info.eurocomp.Timing-setapp")
    app(apps, "Yoink Helper", "at.EternalStorms.Yoink")
    app(setapp_apps, "Yoink", "at.EternalStorms.Yoink-setapp")
    app(apps, "Zed", "dev.zed.Zed")
    assert provenance.duplicate_apps([apps, setapp_apps, base / "missing"]) == sorted([
        tuple(sorted((str(apps / "Timing.app"), str(setapp_apps / "Timing.app")))),
        tuple(sorted((str(apps / "Yoink Helper.app"), str(setapp_apps / "Yoink.app"))))])

    def formula(name, *, tap="homebrew/core", aliases=(), dependencies=()):
        full_name = name if tap == "homebrew/core" else f"{tap}/{name}"
        return {"name": name, "full_name": full_name, "tap": tap, "aliases": aliases, "oldnames": [],
                "installed": [{"runtime_dependencies": [{"full_name": dep} for dep in dependencies]}]}

    brewfile.write_text('brew "example/tap/duti-old"\ncask "zed"\n')
    inventory = {
        "formulae": [
            formula("duti", tap="example/tap", aliases=["duti-old"], dependencies=["libassuan"]),
            formula("duti", tap="other/tap"),
            formula("libassuan", dependencies=["libgpg-error"]),
            formula("libgpg-error"),
            formula("libmtp"),
            formula("imsg", tap="steipete/tap"),
            formula("zed-runtime"),
        ],
        "casks": [
            {"token": "zed", "full_token": "zed", "tap": "homebrew/cask",
             "old_tokens": [], "depends_on": {"cask": ["zed-helper"]}},
            {"token": "zed-helper", "full_token": "zed-helper", "tap": "homebrew/cask",
             "old_tokens": [], "depends_on": {"formula": ["zed-runtime"]}},
        ],
    }
    with patch.object(provenance, "query", return_value=provenance.subprocess.CompletedProcess(
            [], 0, json.dumps(inventory), "")) as probe:
        assert provenance.dependency_leftovers("/fake/brew", [brewfile, overlay]) == (
            ["libmtp", "other/tap/duti"], None)
        probe.assert_called_once()
        assert probe.call_args.args == (["/fake/brew", "info", "--json=v2", "--installed"],)
        assert probe.call_args.kwargs["env"]["HOMEBREW_NO_AUTO_UPDATE"] == "1"
    with patch.object(provenance, "query", return_value=provenance.subprocess.CompletedProcess(
            [], 0, "{}", "")):
        assert provenance.dependency_leftovers("/fake/brew", [brewfile, overlay]) == (
            [], "could not read installed Homebrew dependency metadata")
print("managed command and app provenance fixtures passed")
