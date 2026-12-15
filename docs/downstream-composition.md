# Downstream data, public implementation

A separate flake imports `public.homeModules.default` and supplies local data.
Start from `examples/downstream/flake.nix` and `host.nix` in your private owner.
Existing nix-darwin consumers should follow
[the standalone migration](migrate-work-mac.md).
The fixture deliberately uses only synthetic identities; do not put a real
host or provider command back into this repo.
Pin public in the downstream lock, then update that pin explicitly after rebase.
Build with `nix build .#homeConfigurations.<profile>.activationPackage`; activate
through the downstream's normal switch.

| Input under `xj.publicDotfiles` | Ownership / behavior |
| --- | --- |
| `repoRoot` | Local checkout path; username/home remain normal Home Manager fields |
| `agents.policy.extraText` | Private policy appended to the one shared Claude/Codex policy artifact |
| `agents.codexHooks.seed.enable = false` | Public does not install, seed, detach, assert ownership of or otherwise claim Codex hooks |
| `agents.claudeSettings.seed.enable = false` | Public does not seed, migrate, detach or claim mutable Claude settings; public statusline and helper delivery remains enabled |
| `agents.codexRules.extraText` | Genuinely downstream-only rules; generic proven rules belong in main |
| `workmux.agent`, `workmux.extraAgents.<name>.argv`, `.type` | Provider selection and trusted argv; no source-file patch required |
| `workmux.extraConfig` | Additional YAML-compatible configuration; `status_format` remains false |
| `tmuxRecovery.*` | Opt-in public engine, retention and optional schedule; trusted adapter file remains downstream |
| `encryptedMirrors.<name>` | Public engine with generic defaults; downstream supplies repository, remote and key id |
| `scratchGc.enable = false` | Public creates no scratch package/home target; private owner may claim it directly |
| `scratchGc.package` with `.enable = true` | Optional delivery of a complete downstream package, not a public scratch implementation |

The public Workmux base remains `.config/workmux/config.yaml`, expressed as JSON
(valid YAML) so Nix can read it without an extra parser or duplicated defaults.
Home Manager renders that base plus typed overrides to a store-backed config.
Provider argv is shell-quoted by the public module. Keep credentials out of argv
and settings literals; a private provider adapter should obtain them at runtime.

The downstream fixture claims its own hooks and scratch target to prove that
neither needs `home.file.<path>.enable = lib.mkForce false`. Real hook ownership
must retain mutable account/plugin edits. Disabling the public hook seed means
the private owner also owns merging the required public integration hooks.

When a private owner retains Claude settings and reporter/account hooks (including
a `.claude` parent symlink into its repository), set
`xj.publicDotfiles.agents.claudeSettings.seed.enable = false;` while keeping
`agents.hooks.enable = true;`. This excludes `.claude/settings.json` from generation
`mutable_targets` and pre-link detachment, without disabling
`.claude/statusline-command.sh`, `agent-pane-title`, `agent-session`, or
`agent-workmux-status`. The default is true for standalone installs. The private
owner preserves the live settings and merges required public integration itself;
do not disable all helper delivery.

## Upstream proposals

An overlay is where a machine unblocks itself, not where generic ideas live.
When an overlay change would suit any Mac (no company, account, host, or private
path), keep the overlay copy, tag it with a comment `upstream-pending: <slug>`,
and write `~/public-dotfiles/.upstream/<slug>.md` (git-ignored; `<slug>` is
`YYYY-MM-DD-topic`). Write it as a prompt for the public lead session:

```markdown
# <one-line change>
Priority: P0 | P1 | P2
Why: <problem seen and why every Mac benefits>
Evidence: <commands run here and what they showed>
Suggested change: <public files/options and the shape of the edit>
Overlay copy: <overlay file to delete once this lands, or `none`>
```

`Priority` is what the lead triages by: P0 blocks a documented path on any Mac,
P1 silently skips declared work or strands a feature's own recovery path, P2 is
a correctness or ergonomics gap that has a workaround.

`task doctor` lists `upstream_proposals.pending`. The owner pastes them into
the lead session, which re-implements on current `main`. After pulling the
change, delete the proposal and the overlay copy together; doctor reports any
overlay marker left without its proposal as `stale_overlay_markers`, and one
that is not a dated slug as `malformed_overlay_markers`. Overlays
pass `OVERLAY_DIR=<overlay repo>` to the public doctor to enable that check.

An overlay that implements the change itself instead of waiting - a machine that
cannot reach `origin`, or one that needs the fix now - records each slug as an
`Upstream-Migration: <slug>` trailer on the overlay commit and deletes the
proposal. The trailer is then what upstream is still owed, so it has to be
readable as a list:

```sh
git log --format='%h %s %(trailers:key=Upstream-Migration,valueonly,separator=%x2C)' main..HEAD
```

Those commits are offered to the lead as patches, not re-described as prompts:
they already carry the evidence, the regression assertions and the budget entry
that a prompt would ask the lead to reconstruct.

## Review an overlay update in a separate worktree

Fetch the upstream branch with a bounded timeout. Compare the old base and
the upstream tip with `git log --left-right` before selecting bridge commits
for replay. Keep a recovery ref pointing to the existing overlay tip.

Create a detached review worktree with `git worktree add --detach PATH REF`.
Replay the selected bridge commits there and use `git range-diff` to check
the resulting series. Run the overlay's check and preview the changed
generation. Only a clean live checkout can move to the reviewed tip. Use a
fast-forward if possible and coordinate a divergent branch move with its
owner. Live links can expose conflict markers as soon as a checkout changes.

Never run `git pull` or `git rebase` in the live checkout; a global
`pull.rebase = true` makes a plain pull rebase in place. Before replaying,
compare `git rev-list --count origin/main..BRANCH` with the expected overlay
commit count. A much larger number means upstream rewrote history: transplant
only the overlay commits with `git rebase --onto origin/main BRANCH~N BRANCH`
and re-pin the downstream lock. Move the live checkout with
`git reset --keep NEW_SHA` after `git status --porcelain` is empty. Do not use
`--autostash`, which turns staged changes into unstaged ones; use
`stash push --include-untracked`, `stash apply --index`, then check
`git diff --cached --stat`. `git branch -f B` fails while B is checked out
elsewhere; use `git -C THAT_WORKTREE merge --ff-only`. After the move, update
the downstream lock and `nix eval` load-bearing `xj.publicDotfiles` options,
since an upstream default flip does not conflict. Keep a bridge commit until
`origin/main` contains the change, and let one session own the overlay branch.

## Migration checklist

1. Move the local host into the private flake; import the public module rather
   than adding a home configuration to the public flake. Keep local install/check
   wrappers in that owner, not as public Taskfile patches.
2. Move provider commands into Workmux data, policy into `extraText`, and provider
   resume commands into the JSON/TOML recovery adapter file. Built-in overrides
   and extra provider names are supported without editing the recovery engine.
3. Disable public Codex-hook seeding if a private owner manages it. Remove the
   old `home.file` disabling override. Keep required identity/status hooks when
   merging private hooks; retain app hook trust review.
4. Keep scratch ownership disabled unless deliberately supplying a full private
   package. No public scratch policy requires a machine-specific CLI.
5. Set `tmuxRecovery.enable = true`, enable its schedule and interval 300 only when ready
   to replace the old scheduler. Disable the old private job explicitly in its
   owner to avoid duplicate scheduling. Keep the legacy checkpoint archive:
   new retention never claims it, and old formats need explicit migration.
6. Drop downstream patches to `config/agents/policy.md`, `.codex/rules/default.rules`,
   `.config/workmux/config.yaml`, `global/Taskfile.yml`, the public `Taskfile.yml`,
   `flake.nix`, `scripts/tmux-recovery.py`,
   `modules/home/recovery.nix`, `modules/home/composition.nix`, the agent modules,
   `modules/home/control.nix`, `modules/home/config-files.nix`, and recovery docs.
   These files remain in main; remove the overlay patches, not the upstream files.

The public check builds the standalone example without activation. A downstream
owner verifies its composed profile through its own canonical check.
