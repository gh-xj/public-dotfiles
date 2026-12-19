#!/usr/bin/env python3
"""Evaluate the manifest-driven live-link helper against a synthetic manifest."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
NIX = ["nix", "--extra-experimental-features", "nix-command flakes"]
FLAKE = f'(builtins.getFlake "{root}")'
LIB = f"{FLAKE}.inputs.nixpkgs.lib"


def parse(text):
    expr = f'import {root}/modules/home/live-manifest.nix {{ lib = {LIB}; }} (builtins.readFile {text})'
    return subprocess.run(NIX + ["eval", "--impure", "--json", "--expr", expr], capture_output=True, text=True)


with tempfile.TemporaryDirectory(prefix="live-manifest-") as tmp:
    base = Path(tmp)

    def manifest(name, body):
        path = base / name
        path.write_text(body)
        return path

    good = manifest("good", "# synthetic\n\n  .config/example/app.conf  \n.local/bin/example-tool\n# trailing\n")
    result = parse(good)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == [".config/example/app.conf", ".local/bin/example-tool"]
    for name, body, message in (
        ("abs", "/etc/example\n", "repo-relative"),
        ("up", ".config/../../x\n", "'..'"),
        ("dup", "a/b\n# c\na/b\n", "duplicate"),
    ):
        result = parse(manifest(name, body))
        assert result.returncode != 0 and message in result.stderr, (name, result.stderr)

    # Through Home Manager: entries are out-of-store links into repoRoot.
    host = base / "host.nix"
    host.write_text(f'''{{ publicDotfilesDelivery, ... }}: {{
  home = {{ username = "example"; homeDirectory = "/Users/example"; stateVersion = "25.11"; }};
  xj.publicDotfiles = {{ enable = true; repoRoot = "/Users/example/overlay"; }};
  home.file = publicDotfilesDelivery.mkRepoFilesFromManifest {good};
}}''')
    expr = f'''let f = {FLAKE}; pkgs = import f.inputs.nixpkgs {{ system = builtins.currentSystem; }};
  in (f.inputs.home-manager.lib.homeManagerConfiguration {{ inherit pkgs; modules = [ f.homeModules.default {host} ]; }}).config.home.file'''
    names = subprocess.run(NIX + ["eval", "--impure", "--json", "--expr", f"builtins.attrNames ({expr})"],
                           capture_output=True, text=True)
    assert names.returncode == 0, names.stderr
    assert {".config/example/app.conf", ".local/bin/example-tool"} <= set(json.loads(names.stdout))
    out = subprocess.run(NIX + ["build", "--impure", "--no-link", "--print-out-paths", "--expr",
                                f'({expr}).".local/bin/example-tool".source'], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert os.readlink(out.stdout.strip()) == "/Users/example/overlay/.local/bin/example-tool", out.stdout
print("live manifest: parse, rejection and out-of-store link tests passed")
