# Bootstrap a fresh Mac with the public baseline

This is the canonical public-only sequence. Run all commands
as the logged-in user unless a step says **human only**; this public flow has no
sudo step.

## Migration checklist

- [ ] Install Command Line Tools, Determinate Nix, and Homebrew
- [ ] Clone `public-dotfiles`
- [ ] Build and check before activation
- [ ] Apply Home Manager and start a clean shell
- [ ] Install Brewfile apps and locked mise tools
- [ ] Run final checks and complete interactive setup
- [ ] Record the rollback boundary

## 1. Install prerequisites — human only

Install Apple's Command Line Tools from the prompt, then install Determinate
Nix and Homebrew from their official installers:

```bash
xcode-select --install
curl --proto '=https' --tlsv1.2 -sSf -L \
  https://install.determinate.systems/nix | sh -s -- install
/bin/bash -c "$(curl -fsSL \
  https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
if [[ -x /opt/homebrew/bin/brew ]]; then
  eval "$(/opt/homebrew/bin/brew shellenv)"
else
  eval "$(/usr/local/bin/brew shellenv)"
fi
```

Open a new Terminal after the Nix installer finishes. Verify:

```bash
xcode-select -p
/nix/var/nix/profiles/default/bin/nix --version
brew --version
```

Expected: a Developer directory, `nix (Nix) ...`, and `Homebrew ...`. Stop if
any prerequisite is missing.

## 2. Clone the public repository — human or agent

```bash
git clone https://github.com/gh-xj/public-dotfiles.git ~/public-dotfiles
cd ~/public-dotfiles
git status --short --branch
```

Expected: `## main...origin/main` with no changed paths.

## 3. Build and check before activation — human or agent

`task` and `gitleaks` are not installed yet, so use a temporary Nix shell:

```bash
cd ~/public-dotfiles
nix shell nixpkgs#go-task nixpkgs#gitleaks -c task check
nix shell nixpkgs#go-task nixpkgs#gitleaks -c task plan
```

Expected: `public dotfiles check passed`; the plan prints a `/nix/store/...`
generation and a home change report. Neither command activates it.

## 4. Apply Home Manager — human only

```bash
cd ~/public-dotfiles
nix shell nixpkgs#go-task -c task apply
```

Expected: `Home Manager and macOS settings apply complete`. The script creates
the machine-local flake below `~/.local/state/public-dotfiles/bootstrap/` and
switches only the user profile.

Rex blocks run the declared `/bin/zsh`, but the account's login shell stays
machine state outside Rex: check `dscl . -read "/Users/$USER" UserShell`, and run
`chsh -s /bin/zsh` if it is anything else.

Already-open shells and agents still carry the old `PATH` and possibly the old
nix-darwin `NIX_SSL_CERT_FILE`. Open a new shell. For an agent, use an empty
environment:

```bash
env -i HOME="$HOME" USER="$USER" /bin/zsh -lc \
  'command -v task; print -r -- ${NIX_SSL_CERT_FILE-unset}'
```

Expected: `~/.local/state/nix/profiles/home-manager/home-path/bin/task` followed
by `unset`.

## 5. Install apps and runtimes — human only

```bash
cd ~/public-dotfiles
task apps
HOMEBREW_NO_AUTO_UPDATE=1 brew bundle check --file Brewfile --no-upgrade
mise ls --current
```

Expected: Brew reports dependencies satisfied, and mise lists the versions locked in
`config/mise/mise.lock`. `task apps` runs `brew bundle --no-upgrade` and `mise
install --locked`; it never runs cleanup.

The public `Brewfile` declares no third-party taps; review any tap prompt
instead of blindly accepting it. The repo config and `.zshenv` trust
`~/.config/mise/config.toml`; if mise still prompts after checking that exact
path, run:

```bash
mise trust ~/.config/mise/config.toml
mise trust --show ~/.config/mise/config.toml
```

When Homebrew reports a trust error, identify the exact formula or cask.
`task doctor` uses installed keg receipts for command inventory and disables
Homebrew auto-update. An installation dry run may still change trust state.
Grant trust per formula or cask (`brew trust --formula`), never per tap, and
use `brew unlink --formula` so a same-named tap cask is not matched.
Undo a dry-run trust entry with `brew untrust --formula ...` (verify the
subcommand against your Homebrew version). An interrupted `brew bundle` can
re-link unlinked kegs, so re-run `task doctor` after `task apps`.
[Homebrew trust options](https://docs.brew.sh/Manpage.html#trust-options-target)

Expected: mise reports the file as trusted.

## 6. Verify and finish first-run setup — human or agent

Use a clean shell so provenance is not measured against stale environment:

```bash
env -i HOME="$HOME" USER="$USER" /bin/zsh -lc '
  cd "$HOME/public-dotfiles" && task check && task doctor
'
```

Expected: `public dotfiles check passed`, `command provenance: ... 0 issue(s)`,
and no drift failures. `task doctor` also prints one informational line from a
read-only dependency check. It compares installed Homebrew runtime dependency
metadata with all supplied Brewfiles to flag formulae outside the declared graph.
The app ledger audit only compares requested installs, so it cannot see these.
The line never changes the exit status. Also verify the intentional providers:

```bash
env -i HOME="$HOME" USER="$USER" /bin/zsh -lc '
  command -v docker
'
```

Expected: Docker resolves below `~/.orbstack/bin`.

Complete these interactive items manually: app sign-ins, macOS TCC grants,
Raycast Cloud Sync (hotkeys and extensions), and any application first-run
dialogs. Home Manager cannot reproduce those permissions or sessions.

## Rollback boundary

Before the first successful activation, the rollback boundary is the clean Git
checkout; no Home Manager generation exists yet. After two or more successful
generations, roll the user profile back with:

```bash
cd ~/public-dotfiles
task rollback
readlink ~/.local/state/nix/profiles/home-manager
```

Expected: the profile link moves to the previous `home-manager-*-link` and its
activation completes. This does not uninstall apps. Remove extras individually
and without `--zap`, which can trash a data dir that another channel's build of
the same app still uses; never use `brew bundle cleanup`.

## Package and config ownership after bootstrap

Run `task doctor` whenever a command resolves from more than one provider.
Common legacy locations are Homebrew formulae, `npm -g`, `~/go/bin`,
`~/.cargo/bin`, `~/.bun/bin`, and an old npm-global prefix. Before removing one,
search tracked config for hard-coded executable paths:

```bash
git -C ~/public-dotfiles grep -n '/opt/homebrew/bin/' -- . || true
type -a gh node go cargo bun
```

Uninstall the extra owner, or use `brew unlink <formula>` when the formula is
only a dependency. If shell startup mentions a binary that was removed, clear
the path-keyed generated init files with `rm -f ~/.cache/*-init.zsh(N)`, then
open a new shell.

Hand-edited config is delivered as a live repo link; agent settings stay writable and
re-merge declared keys on each apply. Config-only edits therefore do not need
`task apply`. Reload Rex with `Ctrl-s r`; use
Ghostty's Reload Configuration action. Package or Nix module changes still need
`task apply`.

An improvement found on this Mac that every Mac would want goes to
`~/public-dotfiles/.upstream/` as a proposal for the lead session, not as a
local commit: see [upstream proposals](downstream-composition.md#upstream-proposals).

## Linux hosts (x86_64, standalone Home Manager)

`scripts/bootstrap.sh` detects the platform (Darwin/arm64, Darwin/x86_64,
Linux/x86_64) and requires `zsh` only off Linux. The flake exposes
`homeConfigurations.example-linux` (from `hosts/example-linux.nix`) and
`checks.x86_64-linux.example-home`; `task check` evaluates it without a Linux
builder and fails if a Darwin-only delivery (amethyst, karabiner, raycast,
ghostty) leaks into it. Darwin-only modules (`apfs-size`, `macos-settings`,
`default-openers`, Ghostty, app config trees) are guarded by
`pkgs.stdenv.isDarwin`; there is no nix-darwin and no Brewfile step on Linux.
Machine-local data goes in an optional `~/.config/public-dotfiles/host.nix`,
which bootstrap copies into the generated flake.

Use `task plan`, `apply`, `rollback` and `doctor` on Linux. `doctor` prints
`skip (darwin only)` for macOS settings, Homebrew ledgers and command
provenance. `task apps` and `task capture` are darwin only; runtimes come from
the host's Nix, so `mise.lock` carries no Linux entries. `task check` is gated
on a Mac and is not expected to pass on Linux.

Bootstrap already declares all of `packageSets`, and a list in `host.nix` is
appended to it. To install a subset, override it:

```nix
{ lib, ... }:
{ xj.publicDotfiles.packageSets = lib.mkForce [ "shell" "dev" ]; }
```

The login shell stays manual machine state: set zsh as the account's login shell
yourself, or the delivered zsh configuration is not loaded at login.

Verified on 2026-12-25 in an emulated x86_64 Debian 12 machine (OrbStack on
Apple silicon): the full build, plan, apply, rollback, zsh startup, the UTF-8
locale, and `task doctor`, including that it fails on a drifted file. A bare
host first needs `git`, `python3` and Nix, plus a C compiler for Neovim's
treesitter parsers. Under emulation Nix also needs `filter-syscalls = false`.

Still unverified: a physical host, the SSH/OSC 52 clipboard path, and old-glibc
hosts. The two lazygit copy commands call `pbcopy`, which Linux does not have.
Record such targets as unverified.
