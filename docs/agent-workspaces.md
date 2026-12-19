# Agent workspaces and recovery

Use a clean Git worktree for concurrent changes. Keep durable work in Git and
review explicit paths before commits. The requested `github.com/gh-xj/wt`
repository was not publicly retrievable (HTTP 404 at implementation time), so
the public baseline does not install it or require its commands. Until a public
release is available, use `git worktree add`, `git worktree list`, and
`git worktree remove` after reviewing uncommitted work.

## Acceptance limits

Block rename behavior is verified with documented Claude statusline fixtures. A live authenticated Claude `/rename` GUI session and Ghostty
Agent Teams split-pane smoke test are not automated; Teams remains in-process.

The Codex policy forbids `rm -rf /` and prompts for the prefixes `git push --force`,
`git push -f`, `git reset --hard`, and `git clean -fd`. Options placed later in
the Git command and commands wrapped by scripts can fall outside these prefixes.
Run `python3 scripts/probe-codex-rules.py --record` after a Codex upgrade (about
a minute; it is not part of `task check`). `task doctor` shows `codex_rules` as
proven, stale or unproven by comparing the recorded version with the installed
one. The probe checks the
declared prefixes and exercises both decisions against inert executables via a
loopback server, including when approvals are set to `never` or shell sandboxing
is bypassed.
