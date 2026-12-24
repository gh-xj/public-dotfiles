# Agent Config Baseline

`public-dotfiles` owns the reusable, publishable agent baseline for Claude and
Codex.

## Codex ownership

Keep each Codex layer single-owned:

| Layer | Owner |
| --- | --- |
| CLI executable | Official standalone installer; `~/.local/bin/codex` points into `~/.codex/packages/standalone` |
| Desktop app | Homebrew cask `chatgpt` (the deprecated `codex-app` merged into it); its bundled executable is app-internal, not the shell CLI |
| Public policy/defaults | This repo: `config/agents/policy.md`, `.codex/rules`, `config/codex/config.toml`, and `config/codex/hooks.json` |
| Private skills and account-specific declarations | `private-config` |
| Auth, sessions, trust, plugin registries, caches, and mutable config | Live real directory `~/.codex`; never a repo parent symlink |

Install or update the shell CLI with the official standalone installer:

```bash
curl -fsSL https://chatgpt.com/codex/install.sh | sh
```

Do not add `pkgs.codex`, `@openai/codex`, or another Homebrew CLI package. The
desktop cask and standalone CLI are separate surfaces.

## Public paths

Live paths owned by Home Manager:

- `~/AGENTS.md`
- `~/.claude/CLAUDE.md`
- `~/.claude/statusline-command.sh`
- `~/.codex/AGENTS.md`
- `~/.codex/rules/default.rules`
- `~/.local/bin/agent-*` hook helpers

`~/AGENTS.md`, `~/.claude/CLAUDE.md`, and `~/.codex/AGENTS.md` are all
generated from the same public policy source, `config/agents/policy.md` (plus a
downstream overlay's `agents.policy.extraText`), which
stays outside `.claude/` so Claude does not load it twice in this repo. The home
root file exists so Codex sees the same baseline when it walks ancestor
directories outside a repo.

Template path owned by the public repo:

- `config/codex/config.toml`
- `config/claude/settings.json`

Claude settings and `config/codex/hooks.json` are merged, not seeded: every
activation three-way merges the declaration into the writable live file
(`scripts/merge-settings.jq`). Declared keys follow the repo, keys removed from
the repo disappear, runtime-only keys and array additions (such as permissions)
survive. Changing a declared key in the app is reverted on the next apply; change
it in the repo instead. Doctor's `settings_merge` names pending keys. `settings_undeclared` lists live-only keys, hooks and permissions (counts and names only) and fails doctor when a hook command points at a program or script that does not exist. Hooks call installed `agent-session` and `agent-pane-title` helpers.
The statusline synchronizes documented Claude names into Rex block names; see
`docs/rex.md`.

Claude's native edit-deny rules protect `.env`, `.env.local`, key and PEM
files, and files under `secrets/`. Use `.env.example` for shared templates.

In non-interactive `zsh -c` tool commands, the Claude or Codex environment
marker lets unmatched globs and words starting with `=` pass as literals.
Interactive shells and script files keep their usual zsh options.
The shared pre-tool guard asks for `pipefail` when a recognized verification
command pipes into an output filter.

The public Codex template stores reusable baseline settings such as
personality and TUI defaults. Bootstrap copies it to `~/.codex/config.toml` only when that live file
is missing or still points at an old read-only public Home Manager generation. Home Manager must not own the live Codex config because
Codex writes project trust and other runtime state there.
Keep the project-local reserved `.codex/config.toml` path empty so Codex does
not parse the seed template as repo config.

For the general public config ownership and delivery classes used across Home
Manager modules, see `docs/config-delivery-model.md`.

Project-local public skills may live in this repo when they operate this repo
itself. The canonical source for those skills is `.claude/skills/`, with
`.agents/skills/` reserved for Codex discovery adapters when needed. These are
not global home skill trees and are not linked into `~/.claude/skills` or
`~/.codex/skills` by the public Home Manager module.
Org-neutral personal skills belong in a separate portable skills source that
an owner installs (Decision 2026-10-08); this repo's skill budget stays for
skills that operate this repo, so none are moved here.

### Local skill discovery

Keep one source directory per portable skill under `~/.agents/skills`. Use an
individual symlink in `~/.claude/skills` when Claude also needs that skill.
Codex already reads `~/.agents/skills`, so avoid linking the Claude tree into
`~/.codex/skills`. Use `disable-model-invocation: true` for Claude skills
intended for direct invocation.

Doctor counts unique local descriptions and reports aliases, cycles, broken
links and descriptions over 200 characters. Treat 8,000 characters across
local Codex skills as a review threshold. Check the rendered prompt after an
edit to see the descriptions the installed release actually loads.
[OpenAI skill description guidance](https://developers.openai.com/blog/rethinking-skills-and-prompts-for-gpt-6-astra)

## Diagnose effective settings

- Run `codex debug prompt-input "probe"` in a fresh shell to see loaded policy
  and skills. Inspect a running session's turn context for its actual model,
  effort and permissions. `codex debug models` shows the available catalog.
- Long-lived agents and daemons retain the binary and PATH from startup.
  Compare `type -a TOOL`, the running daemon's version, and `ps -o lstart=`
  before retiring an old provider.
- If a macOS binary dies at launch with exit 137, run `codesign --verify BIN`.
  An invalid signature is one possible cause. Rebuild from the owning source
  when the signature check fails. Do not commit Mach-O binaries.
- `sudo` from an agent shell or Claude Code's `!` prefix has no TTY, so the
  password prompt fails and `2>/dev/null` hides it. Ask the user to run it in a
  terminal with output redirected to a file, then read that file.
- Use a session's final cumulative token total or sum its per-turn deltas.
  Adding successive cumulative totals counts the same tokens repeatedly.
- An idle Claude pane can show an auto-generated prompt suggestion. Confirm
  it came from the user before treating captured text as an instruction.

## Codex usage report

`python3 scripts/codex-usage-report.py [--sessions PATH] [--since 7d|24h|DATE]
[--top N] [--format table|json]` aggregates `~/.codex/sessions/**/*.jsonl` per
session, day, project (`cwd`) and tool. It reads only `session_meta`,
`turn_context`, tool names from `response_item`, `task_complete` and
`token_count`; message text and tool arguments never reach the output. Tokens
(input, cached, output, reasoning, total) are the sum of `last_token_usage`
deltas, never of cumulative totals, so repeated updates are not double-counted.
Malformed lines and missing fields are skipped. Session ids and `cwd` paths are
printed, so review `--format json` before sharing it.

## SendMessage guard

Claude-only and opt-in. `scripts/agent-sendmessage-guard.py` is installed as
`agent-sendmessage-guard` and wired in `config/claude/settings.json`: a
`PreToolUse` hook (matcher `SendMessage`) refuses with exit 2 a repeat of the
last message to the same recipient within 6 hours (whitespace and clock times
normalized) and pure acknowledgements. Messages mentioning failure, approval,
urgency or the owner always pass. A message starting `FYI:` is queued in
`$XDG_STATE_HOME/agent-sendmessage/` and delivered as `additionalContext` by the
`UserPromptSubmit` `drain` hook on the receiver's next prompt (12000 characters
per turn, then rotated to `.read.jsonl`), only when that receiver has run
`drain`. Optional `$XDG_CONFIG_HOME/agent-sendmessage/config.json` sets
`ttl_hours`, `ack_patterns`, `exempt_patterns` and a `receivers` alias map.
Errors and malformed input fail open; `AGENT_SENDMESSAGE_DEDUP=off` disables it.

## What stays private

Keep these in `private-config` or as live runtime state:

- `~/.claude/settings.local.json`
- `~/.claude/plugins/`
- `~/.claude/skills/`
- `~/.codex/skills/`
- `~/.codex/auth.json`
- mutable `~/.codex/config.toml` runtime sections
- per-project trust lists
- custom provider endpoints
- sessions, history, caches, logs, and telemetry

## Intent

The public repo should expose stable behavior and baseline ergonomics, not
account-specific state. If a setting names a private endpoint, hard-codes a
personal workspace list, or depends on local auth material, it does not belong
here.

## Bootstrap Sequence

Bootstrap steps (`nix build .#`, `task apply`) live in `docs/bootstrap.md`.
Private overlays import this public baseline and add only private state (local
settings, plugins, auth, trust lists, provider overrides); see
`docs/downstream-composition.md`.

## Verification

Run this gate after changing Codex config policy:

```bash
task check
```

## Read-only command guard and heartbeats

`scripts/readonly-command-guard.py` answers whether an argv is read-only: exit 0
allowed, 2 blocked with a reason. It is a conservative token-level policy check,
not a shell parser or a sandbox. Unknown commands are blocked unless allowlisted,
shell composition and redirection tokens are blocked, and write flags such as
`find -delete` or `sed -i` are denied. Point `--config` (or
`READONLY_GUARD_CONFIG`) at a JSON allowlist to replace the small default; keep
it narrow and review additions. `--self-test` runs from `task check`.

Resident daemons that cannot run under `agent-job` write
`~/.local/state/<task>/heartbeat.json` (`at`, `ok`, `interval_secs`, `note`).
`scripts/heartbeat-monitor.py` reports FRESH, STALE (older than three
intervals, 7200 s without one) or BAD, exiting 0 healthy, 1 stale or bad, 2
missing or invalid. Scheduled jobs use `agent-job` records instead.
