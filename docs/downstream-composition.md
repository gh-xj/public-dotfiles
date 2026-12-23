# Downstream data, public implementation

A separate flake imports `public.homeModules.default` and supplies local data.
Start from `examples/downstream/flake.nix`, `host.nix` and `Taskfile.yml` (owner tasks composing the public ones) in your private owner.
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
| `encryptedMirrors.<name>` | Public engine with generic defaults; downstream supplies repository, remote and key id |
| `scratchGc.enable = false` | Public creates no scratch package/home target; private owner may claim it directly |
| `scratchGc.package` with `.enable = true` | Optional delivery of a complete downstream package, not a public scratch implementation |
| `macosSettings.extraDomains` | Downstream macOS defaults keyed by domain and setting. Each supplied value replaces the public value for that key. |

The downstream fixture claims its own hooks and scratch target to prove that
neither needs `home.file.<path>.enable = lib.mkForce false`. Real hook ownership
must retain mutable account/plugin edits. Disabling the public hook seed means
the private owner also owns merging the required public integration hooks.

When a private owner retains Claude settings and reporter/account hooks (including
a `.claude` parent symlink into its repository), set
`xj.publicDotfiles.agents.claudeSettings.seed.enable = false;` while keeping
`agents.hooks.enable = true;`. This excludes `.claude/settings.json` from generation
`mutable_targets` and pre-link detachment, without disabling
`.claude/statusline-command.sh`, `agent-pane-title`, or `agent-session`. The default is true for standalone installs. The private
owner preserves the live settings and merges required public integration itself;
do not disable all helper delivery.

## Opt in to VoiceInk Local CLI

The repository includes an optional Qwen helper for Apple Silicon. Run
`scripts/voiceink-qwen-install.sh` with VoiceInk and the Xcode Command Line
Tools installed. It builds a helper app under
`~/.local/share/voiceink-qwen/bin` and links to VoiceInk's existing RefineXPC
service. Set `VOICEINK_APP` if the app is installed elsewhere. RefineXPC is a
private interface verified with VoiceInk 2.30. Recheck the helper after a
VoiceInk upgrade.

Place the complete [Qwen3.5-9B MLX 4-bit model](https://huggingface.co/mlx-community/Qwen3.5-9B-4bit/tree/8b2b98c00a6b4d291155e4890773ca8f769aee53)
in `~/.local/share/voiceink-qwen/models/qwen3.5-9b-4bit`. The model is about
5.95 GB. The installer and Home Manager leave model acquisition to the
operator. The first dictation starts the helper, subsequent dictations
reuse it, and it exits after 15 idle minutes. The wrapper removes the
vocabulary block from the enhancement input. VoiceInk still performs its
dictionary correction before enhancement.

Test the installed helper with a synthetic transcript before composing the
preferences:

```sh
VOICEINK_USER_PROMPT='<TRANSCRIPT>呃我们明天下午三点开会，不是，四点开会。</TRANSCRIPT>' \
  ~/.local/share/voiceink-qwen/bin/voiceink-qwen-cli
```

The helper's stdout contains only the cleaned text. Startup failures are
recorded in `~/.local/share/voiceink-qwen/daemon.log`. To test or install in a
separate private directory, set `VOICEINK_QWEN_HOME` during installation and
use the resulting absolute path to the wrapper. Shut down a running helper
before reinstalling if you want the new build to take effect immediately:

```sh
printf '%s\n' '{"cmd":"shutdown"}' | nc -U ~/.local/share/voiceink-qwen/daemon.sock
```

With VoiceInk closed, back up its preferences before assigning ownership of
the command, timeout, modes, and custom prompts. Generate the downstream
declaration from the pinned public checkout. It defaults to the helper's
portable `~/` path. Pass `--wrapper "$VOICEINK_LOCAL_CLI"` to use another
executable, or to supply an absolute path when the home directory contains
spaces.

```sh
test -x ~/.local/share/voiceink-qwen/bin/voiceink-qwen-cli &&
  voiceink_settings_tmp=$(mktemp ./voiceink-local-cli.XXXXXXXX) &&
  python3 "$PUBLIC_DOTFILES/examples/downstream/voiceink-local-cli.py" \
    > "$voiceink_settings_tmp" &&
  mv "$voiceink_settings_tmp" voiceink-local-cli.json
```

```nix
xj.publicDotfiles.macosSettings.extraDomains =
  builtins.fromJSON (builtins.readFile ./voiceink-local-cli.json);
```

The declaration adds a 60-second timeout, enables Local CLI enhancement in the
existing `right command` mode, and adds `Qwen 中文清理` with a Chinese transcript
cleanup prompt shared with the helper. The generator preserves the other public
modes and any custom prompts already in its input ledger. Regenerate against
the new public ledger when updating its modes. Store the generated file with the downstream profile
and keep credentials outside it.

After the downstream profile switches, the installed `macos-settings diff`
compares the composed ledger. Standalone `task doctor` and `task capture` still
use the public ledger. Capture a composed configuration only into an explicit
writable ledger with `macos-settings --data FILE capture`. To roll back, remove
the downstream declaration and switch with VoiceInk closed. The public modes
are then restored. Restore the backed-up values for the command, timeout, and
custom prompts if you also want to undo those keys, which the public baseline
leaves app-owned.

## Extension layer for a public Python script

A documented pattern, not a stable API: public internal function names may change, so each overlay re-runs its tests
against the pinned public revision. Prefer an upstream option or hook when the behavior is generic; use this only for
downstream-specific behavior, and propose a stable hook if more than one downstream overrides the same function.

- Inject the public script path (argument or env, never a hardcoded store hash), load it with `importlib`, override
  a few functions, then call its `main`. See `examples/downstream/script-overlay.py`.
- Test by copying the public script to a temporary path, loading the overlay against that copy, and asserting the
  override; `skipUnless` the public source exists. See `scripts/test-downstream-overlay.py`.
- Keep gateway names, model tiers and private markers out of the public example.

Remote agent-lane probes worth reusing downstream (the supervisor itself stays downstream):

- Memory: read container cgroup limits when set, else `/proc/meminfo`; do not depend on `free`.
- Stalled pane: hash the screen and flag a stall when the digest is unchanged across ticks and a configurable
  waiting-prompt regex matches; an idle prompt is not a stall.
- Health freshness: pair a healthy endpoint with a "last refresh" timestamp.
- Tick contract: atomic queue/metrics writes (temp file + rename), exit codes ok/attention/error, bounded timeout.

## Manifest-driven live links

`publicDotfilesDelivery.mkRepoFilesFromManifest` is a convenience over
`mkRepoFile`, not a separate activation path: it turns a manifest into one
`home.file` entry per line (`mkOutOfStoreSymlink` into `repoRoot`). Pass a
repo-relative string, or a Nix path from a downstream flake.

```nix
home.file = publicDotfilesDelivery.mkRepoFilesFromManifest ./live-paths.txt;
```

```text
# $HOME-relative path, which is also the repo-relative source path
.config/example/app.conf
.local/bin/example-tool
```

Blank lines and `#` lines are ignored. Absolute paths, `..` components and
duplicates fail evaluation. A missing source stays a dangling link, which
`scripts/verify-home-drift.sh` reports as an unavailable declared target.
`mkRepoFile` and `mkRepoTree` remain for explicit entries.

## Vendor CLI skills and paste transport

`scripts/skill-sync.py status|sync --config FILE` keeps an installed vendor
CLI's skills current. The config (template: `config/skill-sync/example.json`)
names the source (installed package dir, or git URL plus tag), the skills, and
regex `edits`, each with a required `why`. Only skills already installed locally
sync; local-only skills are untouched. `sync` is a dry run that prints a diff
stat; `--apply` writes and records a baseline, and refuses skills hand-edited
since that baseline unless `--force`. Keep real registries in the downstream.

`scripts/paste-bundle.py encode|decode` moves files across a chat paste limit as
split, checksummed text parts (`--max-chars`, default 20000).

## Upstream proposals

An overlay is where a machine unblocks itself, not where generic ideas live.
When an overlay change would suit any Mac (no company, account, host, or private
path), keep the overlay copy, tag it with a comment `upstream-pending: <slug>`,
and write `~/public-dotfiles/.upstream/<slug>.md` (git-ignored; `<slug>` is
`YYYY-MM-DD-topic`). Write it as a prompt for the public lead session:

```markdown
# <one-line change>
Priority: P0 | P1 | P2
Status: pending (optional; see below)
Why: <problem seen and why every Mac benefits>
Evidence: <commands run here and what they showed>
Suggested change: <public files/options and the shape of the edit>
Overlay copy: <overlay file to delete once this lands, or `none`>
```

`Priority` is what the lead triages by: P0 blocks a documented path on any Mac,
P1 silently skips declared work or strands a feature's own recovery path, P2 is
a correctness or ergonomics gap that has a workaround.

Style: compressed Markdown (headings, short bullets, tables, inline code; no prose
paragraph over 3 lines, no repeated context, no verbatim logs - summarize the
command and the observed result). Keep the same information: facts, commands,
constants, invariants, paths, test cases, overlay copy; never drop detail just to
shorten. No line or byte limit. Keep reference code or a diff together in one
fenced block when the lead needs the implementation; never omit, split or
truncate it. Minified code is allowed if runnable and logically identical; label
it minified, and the reader reimplements it readably from the behavior. Use
`Reference: <path>` only when the lead can already reach the file.

`Status:` is optional (default `pending`; case-insensitive, bold and trailing
notes allowed). Active: `pending`, `partially-landed`. Inactive: `stale`,
`deferred`, `private-owned`, `landed`, `superseded`.

`task doctor` lists the active proposals as `upstream_proposals.pending` and
filenames that are not `YYYY-MM-DD-topic.md` as `malformed_proposals`. The owner pastes them into
the lead session, which re-implements on current `main`. After pulling the
change, move the proposal to `.upstream/archive/` with a line in its
`INDEX.txt` and delete the overlay copy together; doctor reports any
overlay marker left without its proposal, or whose proposal is `stale`, `landed`,
`superseded` or `private-owned` (`deferred` stays valid), as `stale_overlay_markers`, and one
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
they already carry the evidence and the regression assertions that a prompt
would ask the lead to reconstruct.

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

## Move an overlay branch offline

Run `git bundle create FILE BRANCH main` so the bundle carries the base the
overlay sits on. On the target, `git bundle verify FILE`, then
`git fetch FILE BRANCH:refs/remotes/bundle/BRANCH` and fast-forward the target
branch from that ref, then re-pin the downstream lock. A bundle can contain
local commits: treat it as a private channel and never commit it or its history
to this repo. Keep overlay branches short-lived; this is a transport, not a
reason to hold local commits.

## Temporary build-time patch of a public script

Use this only as a temporary unblock; still file the change as an upstream
proposal. In the downstream build, copy the public script into a build
directory (take it with `builtins.path` or an explicit path into the public
source), apply a small reviewed patch with `patch --batch --fuzz=0` so stale
context fails the build, then run isolated tests against the patched file
(`python3 -I`, fake binaries, temporary `HOME` and state directories, failure
paths as well as success). The patched script is the build output. Remove the
patch and its tests together once upstream contains the behavior.

```diff
--- a/scripts/example.py
+++ b/scripts/example.py
@@ -1,3 +1,3 @@
-GREETING = "hello"
+GREETING = "hello, overlay"
```

## Linux hosts and remote-host mode

Keep one shared base Home Manager module (packages, shell, editor, agent
policy) and make each host file a thin delta of machine-specific overrides, for
example a cache directory:

```nix
{ ... }: {
  imports = [ ./base.nix ];
  home.sessionVariables.GOCACHE = "/tmp/go-cache";
}
```

Write Git identity through `xdg.configFile."git/config"` instead of replacing
`~/.gitconfig`. Use `home.sessionVariables` for non-interactive shells. On
old-glibc hosts provide runtimes through Nix and disable the matching mise
tools. Use public fixtures with synthetic host names only.

Remote-host mode (contract for a downstream tool; host list and paths are
parameters):

1. Preflight: SSH reachability, Nix daemon, clean remote checkout, `/` 0755 and
   `/tmp` 1777, with distinct exit codes. A preflight failure stops before any
   upload or activation.
2. Transfer a git bundle of the public branch, generate the bootstrap flake on
   the host, and build with the public input overridden to the transferred path.
3. Apply a dry-run preview first, then activate with a backup extension and
   report the generation and rollback command.
4. Check the remote source revision, Home Manager generation and daemon state;
   the digest ignores machine-local and gitignored outputs.

## Migration checklist

1. Move the local host into the private flake; import the public module rather
   than adding a home configuration to the public flake. Keep local install/check
   wrappers in that owner, not as public Taskfile patches.
2. Move policy into `extraText`.
3. Disable public Codex-hook seeding if a private owner manages it. Remove the
   old `home.file` disabling override. Keep required identity/status hooks when
   merging private hooks; retain app hook trust review.
4. Keep scratch ownership disabled unless deliberately supplying a full private
   package. No public scratch policy requires a machine-specific CLI.
5. Drop downstream patches to `config/agents/policy.md`, `.codex/rules/default.rules`,
   `global/Taskfile.yml`, the public `Taskfile.yml`,
   `flake.nix`, `modules/home/composition.nix`, the agent modules,
   `modules/home/control.nix`, and `modules/home/config-files.nix`.
   These files remain in main; remove the overlay patches, not the upstream files.

The public check builds the standalone example without activation. A downstream
owner verifies its composed profile through its own canonical check.
