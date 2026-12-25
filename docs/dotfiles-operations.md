# Daily dotfiles operations

Use one configured owner from any working directory:

```sh
task -g dotfiles:doctor
task -g dotfiles:plan
task -g dotfiles:apply
task -g dotfiles:apps
```

The generated home Taskfile includes common tasks plus the owner's Taskfile.
A standalone public profile owns itself by default. A downstream profile sets
`xj.publicDotfiles.operationsTaskfile` once to its native Taskfile. The Task
include supplies the owning directory; it does not infer a private profile or
execute a second activation framework. `task apply` runs the standalone Home
Manager switch.

## Read the plan before applying

`plan` builds without activation or sudo. It summarizes managed home entries,
package source/version drift, and app reloads. It does not simulate arbitrary
activation hooks or promise that GUI caches have reloaded. `--json` emits one
machine-readable report.

The standalone bootstrap plans its working tree. Composed owners can choose a
stricter source policy; the private owner uses committed public/private HEADs.
The plan prints that policy and warns about pending edits. Hand-edited config is
repo-linked and can already reflect edits; generated artifacts still follow the
selected committed source.

`apply` activates the owning Home Manager generation and user-level macOS
settings without sudo. `apps` applies the Brewfile without cleanup and installs
the locked mise toolset. The public `Brewfile` is the baseline every Mac needs;
each entry names its public consumer or baseline role, and check rejects taps
and App Store apps there. An overlay keeps personal or work apps in its own
ledger and passes it as `task --dir <public> apps EXTRA_BREWFILE=<file>` (same
for `doctor`, which checks both ledgers and audits their formulae). Doctor also
fails on any installed formula, cask, App Store or Setapp app that no ledger
declares, and on an app installed from two channels; Setapp has no CLI, so an
overlay declares its apps as `# setapp "Name"` comments. Rebuilds do not update lock files;
dependency updates are a separate reviewed change. The configured owner retains
responsibility for its host selection and private data.

In `config/macos/settings.json`, a value starting with `~/` is expanded for
apply and compared against the same path in live settings. Capture preserves
the portable spelling when the paths match. For settings that store a JSON
object or array in plist Data, the comparison ignores object-key order and
formatting while preserving array order. Capture keeps the declared bytes
when the JSON values match.

## zsh vi mode

Interactive zsh uses `zsh-vi-mode` by default. Run
`XJ_ZSH_VI_IMPL=native zsh -i` to try zsh's built-in vi mode in one shell.
It uses a 10 ms timeout for ambiguous key sequences, keeps Atuin search and
async suggestions, and sends DECSCUSR block and beam cursor sequences when the
keymap changes. Cursor shape depends on terminal support.
Run `XJ_ZSH_VI_IMPL=plugin zsh -i` to start a shell with the default plugin,
or exit the trial shell to return to the parent shell.

## Package and app updates

Update Nix packages and mise tools through reviewed pin changes. Homebrew
formulae and casks without their own updater are upgraded by the operator.
Self-updating apps often finish installing after a full quit. Read
`CFBundleShortVersionString` from the app's `Contents/Info.plist` when its
installed version differs from the Brewfile receipt. Use the app's updater
first, with a targeted Homebrew upgrade available for repair.
`brew outdated` and `brew upgrade` skip casks marked `auto_updates true`
because `~/.config/homebrew/brew.env` says so (Homebrew 7 upgrades them by
default). `--greedy`, or naming the cask, still upgrades them, and so does
`brew bundle` without `--no-upgrade`. So the receipt lags and the app's updater owns
them. Sparkle and Squirrel stage an update and install it on a real quit
(Cmd-Q, not closing the window); menu-bar and always-open apps keep the old
build until then. macOS updates follow a root-owned policy that agents never
change; a background OS-update download is a known stall trigger on a Mac
short of memory.

`task doctor` prints an info-only count from `brew outdated --quiet` (local
cache, auto-update off, never a failure). Upgrades stay human-owned: no
scheduled `brew upgrade`, no autoupdate tap, and no `brew bundle cleanup --force`.

## Author a LaunchAgent

Pick `StartCalendarInterval` for a wall-clock job that must catch up after
sleep and `StartInterval` for periodic checks. Resident daemons use `RunAtLoad`
with `KeepAlive` and a `ThrottleInterval`. Background jobs set `Nice` and
`LowPriorityIO`. Set an explicit `PATH` in `EnvironmentVariables`, and send
`StandardOutPath` and `StandardErrorPath` to
`~/.local/state/launchd/<label>.log` rather than `~/Library/Logs`. A singleton
daemon can be kept awake with `caffeinate -s -w <pid>`. Record the rollback
(`launchctl bootout gui/$UID/<label>` and remove the plist) next to the agent.
Never install or enable a sample agent by default; labels are
downstream-provided.
[Homebrew manpage](https://docs.brew.sh/Manpage.html)

## Workstation state

`encryptedMirrors.<name>` (`repository`, `remote`, `gpgKey` from downstream)
installs `encrypted-mirror-<name>` and a daily launchd push of commits only,
encrypted by git-remote-gcrypt. It pushes only when gpg-agent already holds the
key and never prompts (`--pinentry-mode=error`); otherwise it records the failure,
notifies and exits non-zero, and the first push after a failure notifies too. Restore
drill: `encrypted-mirror-<name> drill` clones the mirror and compares every
branch/tag SHA and the HEAD file count.

The first unlock is interactive. Home Manager installs `pinentry-mac` on every
Mac and seeds `~/.gnupg/gpg-agent.conf` when none exists; an existing file is
left alone and must name a pinentry itself. A hand-written one that points at
`/opt/homebrew/bin/pinentry-mac` should switch `pinentry-program` to
`~/.local/state/nix/profiles/home-manager/home-path/bin/pinentry-mac` (written as
an absolute path) after `task apply`. Verify that path exists, reload with
`gpg-connect-agent reloadagent /bye` (a reload also flushes cached passphrases),
then `brew uninstall pinentry-mac`. When a mirror reads as not ready, separate the
causes: `grep pinentry-program ~/.gnupg/gpg-agent.conf` (nothing to prompt with),
then `gpg-connect-agent 'keyinfo --list' /bye` (agent cold, sign anything once).
A passphrase saved through the dialog's "Save in Keychain" sits under service
`GnuPG` (`security find-generic-password -s GnuPG`); no module can create it, and
the readiness check does not consult it, because `--pinentry-mode=error` never
launches pinentry. `unattendedPinentry = true` on that mirror lets it, and a
readiness probe still gives up after 20 seconds; any mirror operation stops after
an hour. A dialog already drawn stays until dismissed, because gpg-agent owns it,
so set `pinentry-timeout` in `gpg-agent.conf` as well. An unlock lasts only as long as the agent's cache (gpg-agent's
defaults: 10 minutes idle, 2 hours at most; a restart clears it), far shorter than
the daily schedule. A key with a passphrase therefore reads as not ready on most
scheduled runs, and each one fails and notifies, unless the machine sets longer
`default-cache-ttl` and `max-cache-ttl`, the key has no passphrase, or a Keychain
entry answers through `unattendedPinentry`.

Each mirror must use an existing named Git remote (`remoteName`, defaulting to
the attribute name) whose push URL is `gcrypt::<remote>` and whose
`remote.<name>.gcrypt-id` is already recorded. This is the adoption identity;
the scheduled tool refuses to initialize a URL-form replacement. Before every
explicit gcrypt force-push it fetches into `refs/encrypted-mirrors/<name>/`,
rejects remote-only or diverged branches and mismatched tags, then fetches back
and proves every local branch/tag was mirrored. `signingKey` defaults to
`gpgKey`; participant publication stays disabled.

`task doctor` shows `jobs` (last mirror push and drill: ok, failed
or stale).

`workstation-pressure --sample 10 --text` measures swap paging over ten
seconds. Doctor uses `--sample 0` for a quick snapshot. The default high
threshold is absolute swap use equivalent to 25% of physical memory.

`--notify` posts at most one macOS notification per `--cooldown-hours` (24) when
the verdict is not ok, and records `~/.local/state/public-dotfiles/jobs/workstation-pressure.json`
so doctor reports a stale probe. A failed notification is recorded, not fatal.
Set `xj.publicDotfiles.pressure.enable = true` (off by default; `interval`,
`swapRamPercent`, `uptimeDays`, `cooldownHours`) to schedule it hourly.

`health-snapshot [--json] [--diff OLD.json] [--watch]` prints a versioned,
sorted snapshot (uptime days, 1-minute load, free percent of the home volume,
and the pressure verdict) with an ok/attention/failing triage. It never prints
argv, environment values, process names, ports, or socket paths; every probe has
a timeout and stdin from /dev/null. `--watch` is opt-in: it notifies after three
consecutive non-ok runs, then once per cooldown. It never terminates a process.

Use `apfs-size PATH...` before deleting APFS-heavy trees. It prints ordinary
allocated bytes beside `ATTR_CMNEXT_PRIVATESIZE` bytes and counts hardlinks
once. A tree made entirely of clones of itself can report near-zero private
bytes even though deleting every copy eventually frees one shared allocation;
confirm the actual reclaim with `df`.

`vm.swapusage` used/total reads 90% or more on a calm Mac because swap files
grow on demand, and `memory_pressure -Q` can report free memory while GiB are
swapped. Judge absolute swap against RAM and the paging sample instead.

## Diagnosing a stall

Measure before killing: `workstation-pressure --sample 10 --text` separates
parked swap from active paging.

- Which pane: `ps -Ao pid,%cpu,rss,comm -r`, then
  `ps -Eww -o command= -p PID | grep -o 'REX_BLOCK=block:[0-9a-f-]\{36\}'` and look
  that ID up in `rex block ls -A --short=false`. Without `-A` only one session
  is listed. An ID missing from that list means the process outlived its pane.
- Report another session's process to its owner. To halt the damage first,
  `kill -STOP PID` is reversible (`kill -CONT`); save
  `ps -o pid,ppid,etime,command -p PID` before any kill. A stopped process
  keeps its locks (Git index, Nix store).

Recurring triggers:

- WindowServer pegged after a display change: a nonzero
  `timeout 60 log show --last 15m --style compact --predicate 'process == "WindowServer"' | grep -c kCGSDisplayDidReconfigure2`
  points to apps, often swapped out, timing out on the reconfigure. The storm
  ends by itself; memory headroom is the fix.
- `softwareupdated` downloading an OS update, in disk wait. Plain
  `softwareupdate -l` can hang under this load.
- OrbStack: forgotten containers (`docker ps`), and built-in Kubernetes costs
  CPU and GiB even when idle (`orb config show`; `k8s.enable` applies after an
  OrbStack restart).
- Chrome "won't open": a leftover headless instance holds its LaunchServices
  entry. If the PID from `lsappinfo info -only pid "Google Chrome"` has
  `--headless` in its arguments, end that instance, then
  `open -a "Google Chrome"`.

## Account for disk space

Start with `df -h "$HOME"` and list APFS snapshots with
`diskutil apfs listSnapshots /`. Compare space before and after a single
operation. Open-but-unlinked files can retain blocks until the process exits.
`lsof +L1` reports their owners.

| Consumer | Read-only check |
| --- | --- |
| Spotlight | `mdutil -s /` and CPU use of indexing processes |
| Go build cache | `go env GOCACHE`, then `apfs-size` on that directory |
| OrbStack | Check virtual disk use in the app and the Linux guest separately |
| npm and pnpm | `npm config get cache`, `pnpm store path`, then size each directory |
| Pending app or system updates | `softwareupdate --list --no-scan`, `tmutil listlocalsnapshots /`, and the APFS snapshot list |
| Spotlight | Also `du -shx /.Spotlight-V100` as root; exclude source roots and caches in Search Privacy |

Measurements are dated and go stale: an npm `_cacache` read 16 GB (2026-09)
against a 3-4 GB estimate, and a `_npx` directory read 9.7 GB. Go build cache
grows with the number of worktrees because paths enter action IDs. pnpm
clones files on APFS, so `du` overcounts and a per-worktree
`pnpm install --offline` is nearly free; never symlink `node_modules` between
worktrees. A launchd job with an unowned stdout log can grow it to GBs. `du
-sxh -- * .[!.]*` can silently omit entries; size directories explicitly.
Count open-but-unlinked bytes with `lsof -nP +L1`, once per inode, and restart
the holder to reclaim them. Read `diskutil apfs list` "Not Allocated" before
and after each deletion. Run `go clean -cache` only when no Go build runs.
Judge a repo as cold by its HEAD commit time or reflog, not `.git/index` mtime,
which agents refresh; skip repos with extra worktrees or a process whose cwd is
inside (`lsof -d cwd`).

When archiving a cold checkout, include a manifest and validate a sample restore
before reclaiming its checkout. Pack with a per-file `shasum -a 256` manifest
and `tar | zstd -T0`, extract fully and run `shasum -c` before deleting the
source, and leave a restore note. Do not recompress `.zst` files. For a restic
copy, run `restic check --read-data`, diff snapshot paths and sizes against the
tree, and drill a restore before deleting; `check` holds an exclusive lock, so
list with `--no-lock`. Check the actual object store and local refs
before assuming a Git remote or restic snapshot contains every branch.

`scripts/restic-freshness.py` is a check-only freshness verifier: `status` reads
the last recorded state, `verify` validates the JSON config
(`~/.config/public-dotfiles/restic-freshness.json`: `repository`, `env`,
`max_age_hours`, optional `check_subset`, `remote_df`, `preflight` argv), and
`tick` runs `restic snapshots --json --no-lock`, an optional
`restic check --read-data-subset=...` and a remote `df`. It only ever invokes
`snapshots` and `check` (never backup, forget, prune or unlock), passes an
allowlisted environment, records state atomically under `~/.local/state`, and
redacts stderr unless `--show-stderr`. Use `--json` for typed problems.

## Per-service SSH identity and remote attach

`scripts/ssh-identity.py add SERVICE HOST [--user U] [--hostname H] [--dry-run]`
creates one ed25519 key (`~/.ssh/id_ed25519_SERVICE_HOST`, no passphrase captured,
key material never printed) and appends a managed block to `~/.ssh/config`:

```
# BEGIN public-dotfiles ssh-identity SERVICE-HOST
Host SERVICE-HOST
  HostName HOST
  IdentityFile ~/.ssh/id_ed25519_SERVICE_HOST
  IdentitiesOnly yes
  AddKeysToAgent yes
# END public-dotfiles ssh-identity SERVICE-HOST
```

An existing key pair is reused, never overwritten (a private key without `.pub` is
refused). A managed block that differs from the desired one, or an unmanaged
`Host SERVICE-HOST` entry, is refused with exit 2; rerunning with identical
arguments is a no-op. `remove SERVICE HOST` deletes only that managed block and
keeps the key unless `--delete-key`. Tests use a temporary `HOME` only.

`scripts/remote-attach.py [--check "CMD ARGS"] [--timeout SEC] -- ATTACH...` is the
interactive-only attach contract: refuse without a TTY, run the credential check
(ticket or agent, exit 0 = valid) under the timeout, then `exec` the attach command.
Only the check is time-limited; the attach session is not wrapped.

## SSH transport

Two key kinds, by who is at the keyboard. `ssh-identity.py` keys (above) are for
interactive per-service logins: they join the agent. Scheduled and agent-run jobs
use a `*_unattended` key as below, which `ssh-identity.py` does not create.

An unattended job must not depend on something an interactive session provides:
a per-session agent socket (it disappears with its owner and `ssh` silently
falls back to key files), or a passphrase-protected key without a live agent.
Both fail as `Permission denied (publickey)`, which looks like a server problem
and is not.

Give each automated path its own passphrase-less key, named `~/.ssh/<host>_unattended`,
listed first for that host. Restrict it on the server with `from="<overlay range>"`;
keep it off any agent and out of git. Add `ControlMaster auto`, `ControlPath
~/.ssh/cm/%C` (mode 700) and `ControlPersist 12h` under `Host *` as mitigation.
Tailscale SSH is not an option for a node shared in from another tailnet:
shared nodes are quarantined and their policy belongs to the owning tailnet.

`task doctor` reports `ssh_transport`: whether `SSH_AUTH_SOCK` is live, which
`*_unattended` keys exist, and a `warn` verdict when the socket is dangling and
no unattended key exists. Host names and addresses belong in the private overlay.

## Check what actually runs

The active provider order is the Claude cursor-shape wrapper
(`~/.local/share/claude-shape/claude`, see `docs/cjk-input.md`), user-local tools, mise shims, the standalone Home
Manager profile, Determinate Nix, Homebrew, then macOS. Login and non-login zsh
use the same PATH; language runtimes do not leak in from ecosystem-specific
global bin directories.

When a gate starts failing after a tool upgrade, check `type -a TOOL` before
debugging the source diff. Put project runtime pins in that project's mise
file. On AC power, `caffeinate -s -w PID` can keep the Mac awake until an
owned process exits. A keeper LaunchAgent with `RunAtLoad` and `KeepAlive`
starts the daemon, reads its pid file (parse JSON pid files properly), then
runs `exec caffeinate -s -w "$pid"`. On battery `-s` changes nothing.

Atuin's current default config uses Enter to run the selected history item
and Tab to edit it. Use `atuin config get enter_accept --resolved` to check
the setting for an existing profile.
[Atuin key binding reference](https://docs.atuin.sh/cli/configuration/key-binding/)

`doctor` compares the live home with its active generation, checks macOS and
Brewfile drift with Homebrew auto-update disabled, and audits every command
declared by Home Manager, Brewfile, or mise. Missing, duplicate or wrongly
owned managed providers are failures.

The command audit checks installed Homebrew kegs and resolves mise shims in
the current directory. An inactive shim ahead of a valid provider is reported
as shadowing. To allow a known overlap, set `PUBLIC_DOTFILES_PROVIDER_OVERLAPS`
to a local JSON file keyed by command. Each entry needs a `providers` list,
a `first` provider, and a `reason`. Provider names include `homebrew`, `mise`,
and `home-manager`. The overlap must match the observed providers and order.

Generation comparison reads generated output and uses the destination of
out-of-store links as their identity. An unavailable or over-limit fingerprint
leaves the comparison unknown and the live checks still run.
The `public_checkout` report lists changed and untracked shell and app
configuration paths. Local PATH additions belong in the machine's
`private.zshenv`.

After a package change, start a new shell or `rehash`; restart running programs
that still hold old code. For app configuration, follow the plan's reload
suggestions. Mutable agent settings remain app-owned and need explicit merge
review; they are not overwritten to make a plan look clean.

## Local entrypoints and checks

The same task names work in either owning repo. Public standalone bootstrap
retains its guard against applying over an adjacent composed private profile.
On an already configured machine, prefer the global owner rather than trying
to bootstrap another profile.

`task check` is the only verification surface. Plan and doctor are read-only;
they answer generation-change and live-drift questions respectively.

## Shell startup profiler

`scripts/shell-startup-probe.py` is a manual, stdlib-only profiler; nothing
schedules it. `capture -n 5` starts zsh as a login interactive shell with a
temporary HOME, ZDOTDIR and XDG_* directories. Probe files timestamp `.zshenv`,
`.zprofile` and `.zshrc` (sourced from `--source`, default `$ZDOTDIR` or the
home directory) and the first prompt, giving four segments: `env`, `profile`,
`rc` and `prompt` (end of rc to first prompt). `--keep-home` gives the shell the
real HOME for configuration that needs it. Run it from a terminal, for example
`python3 scripts/shell-startup-probe.py capture`.

Samples append to `$XDG_STATE_HOME/shell-startup-probe/samples.jsonl` (override
the directory with `SHELL_STARTUP_PROBE_STATE`), capped at 720 records and
replaced atomically under a lock. A record holds `time`, `load_before`,
`load_after`, `segments` (ms per segment, null when a marker is missing),
`total_ms` and `complete`; environment values are never stored. `summary`
prints median, min and max per segment.

`baseline save` stores the medians of the latest samples in `baseline.json`;
`baseline check` and `capture` then classify a run, first match wins:

| Verdict | Meaning |
| --- | --- |
| `incomplete` | a marker is missing or the shell timed out |
| `load-confounded` | 1-minute load above `--max-load` (default 4) before or after |
| `baseline-unset` | no baseline saved yet |
| `regression` | median total exceeds the baseline by more than `--threshold` percent (default 25) |
| `within-baseline` | otherwise |

Baselines are machine-specific. Re-capture one after an intentional config
change. `scripts/test-shell-startup-probe.py` exercises every verdict on a
synthetic fixture.

## Home audit and evidence snippets

- `scripts/verify-home-drift.sh` (run by `task doctor`) recurses below directory
  links: a broken nested link fails; files that exist live but are neither
  tracked nor ignored are listed as `untracked in owned directory`, and ignored
  ones as `ignored in owned directory` (report only: a new Mac will not have them,
  so whatever needs one must create it).
- `scripts/render-snippet.py` renders a titled monospace snippet to PNG with line
  highlights, wrapping and CJK fallback. It needs Pillow
  (`uv run --with pillow scripts/render-snippet.py in.txt out.png --highlight 2,4-5`).
- `brew uninstall` revokes that formula's trust entry, so a later reinstall
  refusal is not evidence of broken trust.
- `.upstream/` drafts live only on the machine that wrote them; hand them over
  by a channel both machines can read.
