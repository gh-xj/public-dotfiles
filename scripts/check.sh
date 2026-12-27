#!/usr/bin/env bash
set -euo pipefail

[ "$#" -eq 0 ] || { printf 'usage: %s\n' "$0" >&2; exit 2; }
repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"

# Fail early and readably when a tool the gate shells out to is absent.
missing=0
for tool in git python3 nix task gitleaks zsh; do
  command -v "$tool" >/dev/null 2>&1 || { printf 'missing required tool: %s (install via nix shell nixpkgs#%s)\n' "$tool" "$tool" >&2; missing=1; }
done
[ "$missing" -eq 0 ] || exit 1

nix_cmd() {
  nix --extra-experimental-features "nix-command flakes" "$@"
}

gitleaks protect --staged --source . --redact --no-banner
./scripts/verify-denylist.sh
# Git hooks export repository and index settings. Generation checks
# and their temporary repositories must discover their own Git state.
local_git_names="$(git rev-parse --local-env-vars)"
while IFS= read -r name; do
  unset "$name"
done <<< "$local_git_names"
python3 scripts/verify-public-tree.py
nix_cmd flake check --no-write-lock-file
# Linux has no builder here: evaluate only, and require the Darwin-only deliveries to be absent.
nix_cmd eval --no-write-lock-file .#homeConfigurations.example-linux.activationPackage.drvPath >/dev/null
linux_files="$(nix_cmd eval --no-write-lock-file --json .#homeConfigurations.example-linux.config.xdg.configFile --apply builtins.attrNames)"
case "$linux_files" in *amethyst*|*karabiner*|*raycast*|*ghostty*) printf 'Darwin-only config leaked into Linux home: %s\n' "$linux_files" >&2; exit 1 ;; esac
linux_stub="$(nix_cmd eval --no-write-lock-file --raw '.#homeConfigurations.example-linux.config.xdg.configFile."xj/zsh/home-manager.generated.zsh".text')"
case "$linux_stub" in *'source "$XDG_STATE_HOME/nix/profiles/home-manager/home-path/etc/profile.d/hm-session-vars.sh"'*) ;; *) printf 'Linux zsh stub does not source hm-session-vars.sh\n' >&2; exit 1 ;; esac
generation="$(nix_cmd build --no-link --print-out-paths .#)"
check_python="$(nix_cmd eval --raw --impure --expr '(builtins.getFlake (toString ./.)).inputs.nixpkgs.legacyPackages.${builtins.currentSystem}.python3.outPath')/bin/python3"
python3 scripts/verify-generated-links.py "$generation" \
  --map "/Users/example/public-dotfiles=$repo_root"
python3 scripts/test-agent-guard.py
python3 scripts/test-codex-usage-report.py
python3 scripts/readonly-command-guard.py --self-test >/dev/null
python3 scripts/heartbeat-monitor.py --self-test >/dev/null
python3 scripts/test-agent-status.py
python3 scripts/test-agent-handoff.py
PATH="$generation/home-path/bin:$PATH" python3 scripts/test-agent-pending.py
python3 scripts/test-claude-shape.py
python3 scripts/test-shell-startup-probe.py
python3 scripts/test-apfs-size.py
python3 scripts/test-lulu-firewall.py
python3 scripts/test-workstation-pressure.py
python3 scripts/test-restic-freshness.py
python3 scripts/test-health-snapshot.py
python3 scripts/test-ssh-identity.py >/dev/null
python3 scripts/test-render-snippet.py >/dev/null
python3 scripts/test-home-drift-nested.py >/dev/null
python3 scripts/test-verify-home-drift.py
python3 scripts/test-rex-resume-hook.py
python3 scripts/test-macos-settings.py
python3 scripts/test-karabiner.py
python3 scripts/test-provenance.py
python3 scripts/test-source-app.py
python3 scripts/test-public-control.py "$generation"
python3 scripts/test-check-guards.py
python3 scripts/test-gitleaks-hook.py
python3 scripts/test-paste-bundle.py
python3 scripts/test-skill-sync.py
python3 scripts/test-downstream-overlay.py
python3 scripts/test-live-manifest.py
"$check_python" scripts/test-activation-guards.py "$generation"
PATH="$generation/home-path/bin:$PATH" zsh -f scripts/test-zsh-startup.zsh
PATH="$generation/home-path/bin:$PATH" zsh -f scripts/test-zsh-widget-setup.zsh "$generation/home-files/.config/xj/zsh/plugin-paths.zsh"
PATH="$generation/home-path/bin:$PATH" nvim --clean --headless -i NONE -l scripts/test-nvim-config.lua
task --taskfile global/Taskfile.yml --list-all >/dev/null

printf 'public dotfiles check passed\n'
