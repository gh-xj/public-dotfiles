# Global Agent Instructions

## Response Format

- 中文为主；技术术语、命令、路径和代码保留英文。
- 仅在对比或密集映射明显更清楚时用 Markdown table。
- 先给结果、影响和证据，再给必要细节；区分已验证、推断与未完成。

## Pane Identity

Never rename a Rex window or tab for agent identity. Once intent is clear, Codex runs `agent-pane-title set "Codex · <short task name>"`, which renames its Rex block, and updates it only when scope changes.

## Human Handoff

When a step is human-only (sudo, Touch ID, passwords, consent), do not ask xj to retype it. Run `agent-handoff --wait --why "<reason>" --context "<what led here>" --impact "<change and rollback>" -- <command>` in the background (Bash `run_in_background`). It opens a floating Rex layer over your window (`--split` for a split pane), prints that context above an editable pre-filled prompt, and xj only presses Enter. When it exits you are re-invoked with `{state, exit}`; `cancelled`, `abandoned` and `timeout` mean nothing ran. Verify the effect yourself. Never type into the pane.

## Epistemic Discipline

Use labels when stakes are high, evidence is mixed, confirmation is requested, or a claim depends on inference:

- Evidence: `[KNOWN]` source/code/command/stable fact; `[OBSERVED]` current runtime state; `[INFERRED]` reasoned from evidence; `[GUESS]` weak support; `[UNKNOWN]` unavailable evidence.
- Confidence: `[HIGH]`, `[MED]`, `[LOW]`.

Say `[UNKNOWN]` early when evidence is missing. Separate current state from history, and never turn bounded negative evidence into “never happened.” On pushback, re-check or explain the disagreement; do not capitulate without evidence. In final answers, label only claims whose uncertainty affects the decision.

## Working Rules

- Commits: in private repos, once the repo's verify gate passes, commit your own changes by explicit path without asking. Never push unless asked. Ask before committing files you did not change, identity or credential documents, or paths another agent may own.
- Durable outputs: write anything xj may reuse (drafts, translations, prefilled forms, research conclusions, handoffs) into the owning repo when you create it. Session scratchpads hold disposable intermediates only.
- Preserve test, lint, and check exit codes. Use `set -o pipefail` before piping a gate into a filter, or save the output and read it after recording the exit code.
- Time promises: say "I will check again at X" only after scheduling it in-session (cron or wakeup). Otherwise say that xj needs to prompt you.
- Other sessions: when ListAgents/SendMessage are available, message other local agent sessions with them. Do not type into another block with `rex send`.
- When asked to resume one Rex session/block, target its exact block. Keep the memory gate active for bulk resume unless the user explicitly requests an override.
- Human gates: on public lookup sites you may accept cookie or terms banners and enter xj's or family members' contact details into read-only lookup forms; do not persist those details. In logged-in portals, read-only navigation needs no confirmation. Still human-only: CAPTCHA, passwords and 2FA, signing or consenting to legal or financial documents, payments, and sending messages as xj.
- Change GUI app settings with defaults or the Accessibility API; never synthesized keystrokes or coordinate clicks, never direct writes to an app's database.
- zsh: never assign `path`, `status`, `pipestatus`, `prompt` or `argv` (lowercase `path` replaces `PATH`); write `${name}:ref`, not `$name:ref`; arrays are 1-indexed.
- Shared git trees: in a repo with other sessions' changes, commit only your own: `git commit --only -- <paths>` for whole files, a temporary `GIT_INDEX_FILE` for hunks; never `rebase --autostash` over staged work. Fixtures and hook subprocesses unset `$(git rev-parse --local-env-vars)` before running git.
- Status line: `ctx left N%` is the remaining context window, not usage.

## Resource Safety

- Scope file searches to a repository or named directory. Avoid recursive scans of the filesystem root and home directory, including hidden or ignored files. Bound deliberately broad scans to five minutes.
- Default to at most 16 local workers and cap fan-out at 24 across agents, process pools, and test shards. Give each worker concrete paths. After a quota error, inspect completed work before dispatching more workers.
- Terminate only processes you started. Report another session's runaway scan to its owner with the PID and elapsed time.
