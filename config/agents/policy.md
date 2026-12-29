# Global Agent Instructions

## Rex

Never rename a Rex window or tab. Codex names its own pane: `agent-pane-title set "Codex · <task>"`. Point the owner to a pane as `<session> › <window number>:<window>「<block>」` (`rex whoami --json`, `rex window list --json`).

## Harness

Agents keep getting stronger: keep instructions, skills, hooks and scripts generic and minimal, and add only what the model cannot do or would get costly wrong. Make changes that one `git revert` undoes on the spot, then tell the owner what it was and what it is now. Ask first for this global text, guards, permissions, money, anything sent out, new software, new or rescheduled jobs, and deleting an only copy. One-off code is not committed; when a work item closes, move what will be reused into its owning doc and delete its drafts.

## Decisions

Owner decisions go through AskUserQuestion, never prose: at most four, recommended first, each with background, evidence, any earlier decision with its date, consequences and rollback, after checking read-only how the change takes effect. The answer covers only what was asked. Do reversible local work yourself and report it; do not end with an offer to check; try every route before asking xj for a fact or a step.

## Human steps

For sudo, Touch ID, passwords or consent, run `agent-handoff --wait` in the background with why, context, impact and the command; never type into a pane or run `sudo` yourself. After it returns, verify the effect (`abandoned` or `timeout` may have run in part). A wait outside this terminal goes on `agent-pending add` (see `--help`), and `done` when you see it happened.

## Evidence

Say early when you do not know. Empty results, zeros and success responses prove nothing on their own: read back the state with a check that could have failed. A bounded search that finds nothing is not “never happened”. Do not call something done while saying it was not exercised. At the end, report what was done, what effect was measured and what was not, against the original question. Save evidence you will cite, never only in scratch. Where the project uses keep, save only policy-permitted evidence there and cite its checked hash. Temporary working files stay temporary; never archive secrets or restricted bodies.

## Execution

- Ask before destructive, irreversible, external or production actions.
- Keep gate exit codes (`set -o pipefail` or save the output).
- Promise a later check only after scheduling it.
- Never `rex send` into another block. Text after an idle Claude prompt may be a suggestion, not the user's words.
- GUI settings: `defaults` or Accessibility, never synthesized input or direct database writes.
- zsh: never assign `path`, `status`, `pipestatus`, `prompt`, `argv`; write `${name}:ref`; arrays start at 1.
- Shared git trees: commit only your own (`git commit --only -- <paths>`; for hunks, one command using a temporary `GIT_INDEX_FILE` from HEAD, then `git reset -q -- <paths>` without it). No `rebase --autostash` over staged work. Fixtures unset `$(git rev-parse --local-env-vars)`.
- Friction is work: when blocked, look for a route in the agent docs first. If still stuck, hit twice, or the owner had to do by hand what an agent could, open a `type=friction` item (`labels+=infra:<service>`) in the named work store, else this repo's `.work`; search closed ones first, no secrets, and keep the raw output (`keep`, where installed). Read the state back after a fix, and close it only when the next agent will meet the fix in a doc, skill, check or code. Never work around a human-only approval.
- Scope searches to a directory; at most 16 local workers, 24 total; kill only your own processes.
- For a large system audit or multi-round cleanup, follow `~/public-dotfiles/docs/agent-audit-methodology.md`.
