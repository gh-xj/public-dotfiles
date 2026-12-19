# Daily Git Workflow

The canonical flow for routine work in `public-dotfiles` and `private-config`.
`private-config` keeps a short companion doc for the deltas that only apply
there; everything below is shared.

## Before Editing

1. Resolve ownership before changing config:
   - public-safe app, shell, editor, terminal, CLI, and agent defaults:
     `~/public-dotfiles`
   - private, machine-local, account-specific, or secret-bearing state:
     `~/private-config`
2. Inspect the worktree, and both worktrees when the task may cross the
   boundary:
   - `git -C ~/public-dotfiles status --short`
   - `git -C ~/private-config status --short`
3. If unrelated files are dirty, leave them alone and stage only the paths you
   intentionally changed.
4. Run git steps sequentially. Do not overlap `git add`, `git rm`,
   `git commit`, or adjacent git reads in parallel; transient `index.lock`
   races are easy to trigger in this workflow.

## Shared worktrees

`git commit --only -- path` preserves other staged paths and uses the entire
working-tree content of each named file. Use it only when all changes in each
named file are yours. If another session has edited the same file, coordinate
with its owner or use a separate worktree. Keep rebases out of shared worktrees
with staged changes.

Before using Git from a hook to inspect another checkout or create a fixture,
clear the names listed by `git rev-parse --local-env-vars` in that subprocess.
Give fixture commits their identity through command options or environment.

Stashes and `git worktree prune` apply across the repository. For shared work,
prefer a checkpoint commit on your own branch. Use absolute paths for
`git -C … worktree add` because relative paths resolve against that checkout.
An unmatched pathspec aborts the entire `git add`. Before aligning a checkout
to another ref, run `git cherry` for commits that would be lost, and prefer
`git reset --keep` to `--hard`: it refuses to discard local edits.

A local `core.hooksPath` replaces the global Git hook path. Check its source
with `git config --show-origin --get core.hooksPath`. In a linked worktree,
`git rev-parse --git-path hooks` locates the normal hook directory. A hook that
chains to the global one needs `git config --global --path core.hooksPath`
(expands `~`), a guard against double chaining, and `|| exit $?`.

Fetches must never hang. Probe SSH with
`timeout 20 ssh -o BatchMode=yes -o ConnectTimeout=10 -T git@HOST </dev/null`
and fetch with
`timeout 90 git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=30 fetch ...`.
On timeout, fall back from the SSH URL to the HTTPS URL.

To probe a `core.hooksPath` secret guard, use a GitHub-token, PEM or
Slack-token shape; gitleaks 8.30 did not flag a bare AWS-style key.

## Secret-scan hook

`.githooks/pre-commit` runs `gitleaks protect --staged --redact` and fails
closed when `gitleaks` is missing. Enable it per clone with
`git config core.hooksPath .githooks`, or chain it from an existing hooks
directory (`exec .githooks/pre-commit "$@"`). `.gitleaks.toml` extends the
default rules and allowlists only SHAs adjacent to the word `commit`, Go `h1:`
checksums and one placeholder stopword; never widen it to hide a real secret.
`scripts/check.sh` preflights required tools (`missing required tool: <name>`),
and `scripts/test-gitleaks-hook.py` proves the hook with a fake binary under an
isolated `HOME`/`XDG_*`/`TMPDIR`. Whole-tree scanning stays in
`scripts/verify-public-tree.py`.

## Before Commit

1. Stage explicit paths only:
   `git add -- path/to/file ...`
2. If a new file is consumed by flake evaluation, stage it before any `nix` or
   `task` verification step. Untracked files are invisible to flake evaluation.
3. Inspect exactly what will be committed:
   `git diff --cached`
4. Run the central verification surface, including staged secret risk:
   `task check`
   It scans Git-visible working-tree files as well. Set `PUBLIC_DENYLIST_FILE`
   to opt into a private pattern file. Keep the gate's exit status when
   truncating its output with a pipeline.
5. Commit one behavior at a time:
   `git commit -m "Set git init default branch to main"`
6. Do not leave an accepted atomic operation uncommitted by default. If the
   commit is deferred, the final report must say exactly why.

## Atomic Commit Split

Use separate commits when changes can be understood or reverted separately:

- package tracking versus app behavior
- public config versus private config
- agent policy versus implementation
- docs that describe an operator workflow versus code that implements it

Combining is acceptable only when splitting would leave one commit broken, such
as adding a config that directly requires a newly tracked binary.

An accepted atomic operation is complete only after the owning repo has a
commit for it, unless the user explicitly asked to stop before committing or a
blocker was reported. This closes the gap in the older rule text: it described
how to shape commits, but did not say that verified completed work must be
committed.

## After Commit

1. Confirm the hash:
   `git log -1 --oneline --decorate`
2. Push only the intended branch:
   `git push origin main`
3. Report the atomic operation with repo, hash, files, and checks.

## LazyGit Notes

Lazygit is fine for review and focused staging, but the same rule applies:
stage only the intended paths and keep unrelated dirty files out of the commit.
