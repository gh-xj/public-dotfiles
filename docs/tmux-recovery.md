# Tmux topology recovery

Recovery is a public engine with private runtime state and optional provider
data. Both installation and scheduling are off by default. The downstream host
with 126 existing checkpoints and a scheduler opts in with
`tmuxRecovery.enable = true`; standalone public profiles remain off. It never
reads agent databases, captures scrollback or records arbitrary foreground commands.

One principle: a bad pane, session or directory never costs the rest.

```sh
tmux-recovery checkpoint-all                  # or: checkpoint --session NAME
tmux-recovery restore FILE [--apply] [--prefix recovered-]
tmux-recovery resume [--pane %N | --all [--max 10] [--delay 5]]
tmux-recovery preflight [--bundle DIR]        # before a planned reboot
tmux-recovery orphans                         # processes that outlived their pane
tmux-recovery scans [--min-minutes 10]        # report long-running file searches
tmux-recovery status                          # re-verify every stored checkpoint (exit 1 if corrupt)
```

Neovim configuration changes do not affect already-running processes; run
`:restart` (Neovim 0.12+) in each editor after `task apply`.

Checkpoint-all is one consistent file of all sessions from a single
`list-panes -a` plus one `ps`; a failed capture leaves the previous checkpoint
intact. Odd data is dropped per pane with a warning (invalid ids, control
characters, unreadable layouts), never the checkpoint, and each run appends one
line to `recovery.log` in the state directory (counts, warnings, and busy
orphans). Files have a version, ownership marker and payload checksum, are
written atomically at mode 0600, and unchanged snapshots are reused. Existing
checkpoints stay restorable; no legacy file is read, converted or removed.

The default directory is `~/.local/state/tmux-agents-recovery`. Retention only
considers this engine's verified `public-tmux-v1-*.json` files: keep at most 32
globally and discard history older than seven days. The current snapshot is
protected within the same cap. Bad, unknown, symlinked and legacy files are
outside the collector's ownership.

Editors are found anywhere in a pane's process tree by asking the editor's own
server (nvim) for its file, so wrapper-launched editors are recorded as the
pane document; `@recovery_document` still wins when set. Agents are identified by
the pane option `@resume_target` (`<provider> <session_id>`) written by
`agent-session`, never by process name, and prompt hooks do not clear it.

## Restore contract

Default restore prints a plan. `--apply` works per session: an existing session
is skipped, a missing directory falls back to `~`, a session that fails is
reported and the next one still runs (exit status 1 if any failed). It creates
**new detached sessions** under the original names (or `--prefix`), preserving
window indices/names, layout, pane order/cwd, active window/pane, title, label
and resume target. Existing clients are never selected or switched, partial
sessions stay for inspection, and **nothing is started**: panes show a parked
prompt (Enter starts the default shell).

`resume` starts programs in the current pane or the exact pane specified by
`--pane`. Parked or dead panes start a login shell in their original
directory. Agents resume through their adapter and documents open with
`nvim -- <path>`. When either exits, the login shell stays open. With `--all`,
parked or dead panes without a recording start a shell and appear in `shells`.
Busy panes are skipped. Failed starts are listed and return exit 1.

Bulk resume staggers attempts by `--delay` and tries at most `--max` panes.
Before each attempt it checks for normal memory pressure and swap below
`--max-swap-gib` (8 GiB by default). The report lists deferred panes and
returns exit 1 when the cap, pressure, or an unreadable probe blocks a start.
`--ignore-memory` overrides the probe for the invocation and is recorded in
`recovery.log`. Bulk resume skips panes held with `@hibernated`. An explicit
single-pane resume can wake a held pane and clears the marker after dispatch.

`preflight` reads Claude Code's own session state when available and falls back
to the 5% process-tree CPU heuristic for other providers. It exits nonzero for
busy/waiting agents and unsaved or unresponsive editors. `--bundle DIR` adds a
small `lag-*.txt` (uptime, memory pressure, vm_stat, swap, top processes).
`orphans` reports processes with ppid 1 whose `TMUX` socket is this
server and whose `TMUX_PANE` no longer exists; it only reports (busy ones are
also noted in `recovery.log`), and killing stays with the human.

`scans` reports the executable name, PID, elapsed time, and agent ancestry
of long-running file searches. The pane ID appears when the process belongs
to this tmux server. Give the PID and duration to the process owner.

## Diagnose a stall

1. Run `workstation-pressure --sample 10 --text`. Compare absolute swap use
   and swap-outs to distinguish allocated swap from active paging. Read
   `uptime` alongside the probe when tracking a prolonged stall.
2. Use `tmux-recovery scans` for long searches and `tmux-recovery orphans` for
   processes that outlived their panes. Check the PID, owner and elapsed time
   before acting. A process name alone does not establish ownership.
   High load with low per-process CPU is I/O wait: `iostat -w 1 -c 2`.
   Sort `ps -Ao pid,%cpu,rss,comm -r` and sum RSS per command name.
   A PID's pane is `ps -Eww -o command= -p PID | grep -o
   'TMUX_PANE=%[0-9][0-9]*'`, or walk `ps -o ppid=` up to a `#{pane_pid}` from
   `tmux list-panes -a -F '#{pane_pid} #{pane_id}'`. Record
   `ps -o pid,ppid,etime,command -p PID` and tell the owner; do not stop a
   process that holds a lock others wait on (Git index, Nix store).
3. Run `tmux-recovery preflight --bundle DIR` to collect a local diagnostic
   bundle. Resolve the reported unsaved buffers and active workloads first.
4. Known triggers: WindowServer over 100% CPU after a display change
   (`timeout 20 log show --last 15m --style compact --predicate 'process ==
   "WindowServer"' | grep -c kCGSDisplayDidReconfigure2`; it ends on its own);
   `softwareupdated` downloading in disk wait (`softwareupdate -l` hangs
   meanwhile); an idle OrbStack Kubernetes cluster or forgotten container
   (`docker ps`); and a leftover headless Chrome that owns the LaunchServices
   entry (compare `lsappinfo info -only pid "Google Chrome"` with `pgrep -f --
   --headless`). Slow new panes under load are the load, not shell startup.
5. For a planned reboot, run `checkpoint-all` after preflight is clear.
   After restart, run `restore FILE` for a preview, then `restore FILE --apply`.
   Resume a single pane by ID or use the memory gate and cap in `resume --all`.

## Trusted provider adapters

Built-ins use `claude --resume <id>` and `codex resume <id>`, without approval or
sandbox bypass flags. `--adapters /path/to/adapters.json` or `.toml` loads a local
map, allowing overrides of built-ins and additional providers:

```json
{"codex":{"option":"@codex_sid","argv":["custom-cli","resume","{session_id}"]}}
```

Equivalent TOML:

```toml
[adapters.codex]
option = "@codex_sid"
argv = ["custom-cli", "resume", "{session_id}"]
```

Provider/option names and IDs are validated. `{session_id}` must be exactly one
separate argv element. Checkpoints contain IDs and option names, not adapter
argv, credentials or provider settings. Restore requires the trusted map to
match recorded options. Resume argv is shell-quoted for the configured shell,
so normal shell launch adapters work; no shell text is taken from checkpoints.
Private providers/wrappers belong in downstream data; Cmd+Shift+T reopen uses this map.
`agent-session <provider> start|end` accepts any provider name (`@<provider>_sid`); a start clears every other `*_sid` on the pane.

## Home Manager

```nix
xj.publicDotfiles.tmuxRecovery = {
  enable = true;
  schedule.enable = true;
  schedule.interval = 300;
  keepNewest = 32;
  keepDays = 7;
  # outputDirectory and adaptersFile may be set by the private host.
};
```

The launchd job invokes the installed `~/.local/bin/tmux-recovery checkpoint-all`
with a private umask. Disabling the engine removes its package, home link and
job, even if the scheduling option remains true. It does not delete saved state.
Changing Git branches never activates or enables scheduling by itself.
