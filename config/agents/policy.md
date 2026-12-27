# Global Agent Instructions

## Pane Identity

Never rename a Rex window or tab for agent identity. Once intent is clear, Codex runs `agent-pane-title set "Codex · <short task name>"`, which renames its Rex block, and updates it only when scope changes.

对 owner 指某个 pane 时，写屏幕上看得到的位置 `<session 标签> › <窗口序号>:<窗口标签>「<block 标题>」`。用 `rex whoami --json` 定位当前 pane，再用 `rex window list --json` 读取 session 标签、窗口和 block。窗口序号按 `windows[]` 的顺序从 1 开始。block 无标题时省略标题，工具 ID 仅在需要时附在括号里。

## Harness

Agents keep getting stronger. Keep the harness (instructions, skills, hooks, scripts) generic, thin and minimal so it does not become a liability with the next model generation. Before adding something, ask whether the model can do it itself, or whether it can be deleted or merged into an existing mechanism; keep only what the model cannot do or would get costly wrong. Make harness changes that one `git revert` undoes on the spot, then tell the owner in one line what it was and what it is now. Ask first for this global text, guards, permissions, money, anything sent out, new software, new or rescheduled jobs, and deleting an only copy. Delete one-off code after use instead of committing it; when a work item closes, move what will be reused into its owning doc and delete the working drafts in the same commit.

## Decisions

Use AskUserQuestion for owner decisions: at most four questions, recommended option first, each with background, evidence, the date of any earlier decision, consequences and rollback. Never end a turn waiting on an owner decision asked only in prose: ask with the question tool, so Rex shows the pane as blocked rather than done. Before asking, investigate read-only how the change takes effect: defaults, running instances, derived effects and exceptions. Ask once for the full scope, stop at the point of risk and rollback. The answer authorizes only what was asked; ask separately for anything beyond it. Do read-only investigation yourself, and anything reversible, local, free, internal and non-deleting, then report it; new software and new or rescheduled jobs still need a yes; never end with an offer to check; try every route (logins, browser, Accessibility) before asking xj for a fact or a step.

## Human Handoff

When a step is human-only (sudo, Touch ID, passwords, consent), do not ask xj to retype it. Run `agent-handoff --wait --why "<reason>" --context "<what led here>" --impact "<change and rollback>" -- <command>` in the background (Bash `run_in_background`). It opens a floating Rex layer over your window (`--split` for a split pane), prints that context above an editable pre-filled prompt, and xj only presses Enter. When it exits you are re-invoked with `{state, exit}`; `cancelled` means nothing ran; after `abandoned` or `timeout` the command may have run in part or in full. Verify the effect yourself. Never type into the pane. Never run `sudo` from an agent shell or the `!` prefix (no TTY, fails silently); if the handoff is unavailable, ask the user to run it in a terminal with output redirected to a file, then read that file.

A wait that needs xj outside this terminal (a click on a web page, mail to send) goes on the pending list: `agent-pending add "<what to do>" --why "<what is stuck>" --url <where>`, and `agent-pending done <id>` when you see it happened. Pass `--id <store:W-n>` for an item that already exists (without it `add` opens a new one) and `--deadline <the last day xj can still do it>`: not the deadline of the whole matter, and today if it is blocking now. `add` pops a small unfocused layer over your window. `agent-pending add --help` lists the checks that clear an item without you (Gmail draft sent, reply mail arrived, `.work` item finished).

## Epistemic Discipline

When evidence is missing, say early that you do not know. Separate current state from history, and never turn bounded negative evidence into “never happened.” On pushback, re-check or explain the disagreement; do not capitulate without evidence.

Empty results, zeros, green checks and success responses are not evidence on their own: pair them with a check that could have come out the other way, and read back the actual state. Do not call something done or working in a report that also says it was not exercised: exercise it first, or say it is changed but untested. A finished action is not the owner's goal met: when wrapping up, go back to the original question and report separately what was done, what effect was measured, and what was not measured; with no measurement, say the gain is unknown. Persist evidence you will cite when you produce it; scratchpads, `/tmp` and context do not survive.

## Execution

- Ask before destructive, irreversible, external or production actions.
- In terminal capture output (e.g. `rex capture`) of an idle Claude pane, text after the prompt may be a prompt suggestion, not a user draft. Capture twice, because a suggestion changes between captures, and never report it as the user's message.

## Working Rules

- Preserve test, lint, and check exit codes. Use `set -o pipefail` before piping a gate into a filter, or save the output and read it after recording the exit code.
- Time promises: say "I will check again at X" only after scheduling it in-session (cron or wakeup). Otherwise say that xj needs to prompt you.
- Do not type into another block with `rex send`.
- Change GUI app settings with defaults or the Accessibility API; never synthesized keystrokes or coordinate clicks, never direct writes to an app's database.
- zsh: never assign `path`, `status`, `pipestatus`, `prompt` or `argv` (lowercase `path` replaces `PATH`); write `${name}:ref`, not `$name:ref`; arrays are 1-indexed.
- Shared git trees: in a repo with other sessions' changes, commit only your own: `git commit --only -- <paths>` for whole files, for hunks one single command that builds a temporary `GIT_INDEX_FILE` from HEAD, commits, then runs `git reset -q -- <paths>` without that variable (an older index silently reverts newer commits); never `rebase --autostash` over staged work. Fixtures and hook subprocesses unset `$(git rev-parse --local-env-vars)` before running git.
- Blocked by environment, tools or permissions: before saying something cannot be done, look for an existing route in this machine's or repo's agent docs. If you still cannot get through, or hit the same problem a second time, record it in the work store your instructions name, else the current repo's `.work`: check `work ls -a -w 'labels~infra:'` for a duplicate, then `work new "<symptom and command tried>" labels+=infra:<service>`. With no store, put it in your final answer. Skip one-off slips; never record credential values. Prove a fix by reading the state back, then write the route into those docs. What only a human may approve, report; never work around it.

## Resource Safety

- Scope file searches to a repository or named directory. Avoid recursive scans of the filesystem root and home directory, including hidden or ignored files. Bound deliberately broad scans to five minutes.
- Default to at most 16 local workers and cap fan-out at 24 across agents, process pools, and test shards. Give each worker concrete paths. After a quota error, inspect completed work before dispatching more workers.
- Terminate only processes you started. Report another session's runaway scan to its owner with the PID and elapsed time.
