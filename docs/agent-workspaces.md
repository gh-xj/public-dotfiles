# Agent workspaces and recovery

Use a clean Git worktree for concurrent changes. Keep durable work in Git and
review explicit paths before commits. The requested `github.com/gh-xj/wt`
repository was not publicly retrievable (HTTP 404 at implementation time), so
the public baseline does not install it or require its commands. Until a public
release is available, use `git worktree add`, `git worktree list`, and
`git worktree remove` after reviewing uncommitted work.

## Acceptance limits

Pane/rename behavior is verified with documented Claude statusline fixtures and
real tmux/Workmux. A live authenticated Claude `/rename` GUI session and Ghostty
Agent Teams split-pane smoke test are not automated; Teams remains in-process.

The Codex policy forbids `rm -rf /` and prompts for the prefixes `git push --force`,
`git push -f`, `git reset --hard`, and `git clean -fd`. Options placed later in
the Git command and commands wrapped by scripts can fall outside these prefixes.
Run `python3 scripts/probe-codex-rules.py` after a Codex upgrade. It checks the
declared prefixes and exercises both decisions against inert executables via a
loopback server, including when approvals are set to `never` or shell sandboxing
is bypassed.
