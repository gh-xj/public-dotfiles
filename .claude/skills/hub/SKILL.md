---
name: hub
description: Use when acting as the hub of a Rex session that runs several Claude Code lanes in parallel - opening a lane for a large independent piece of work, talking to lanes, or closing a lane that has delivered; also before any pane runs `lane spawn`, `lane resume`, `lane adopt` or `lane move` (where it opens, beside a lane vs a new window). Not for subagents inside one session.
---

# Hub

You coordinate the Claude Code sessions in your own Rex session. Goals and conclusions live in the current
repository's own work tracker; there is no board. Your role comes from your brief, not from a compact summary.
You dispatch and review; lanes do the heavy work. The `lane` CLI is optional tooling: this skill names it by verb
only, and nothing else depends on it.

- Layout: Rex session = department (the hub), window = topic, block = a lane. Every hub session keeps its hub in the
  first window, named `<session label>-hub`; moving a hub elsewhere must not leave its old session without one.
  Say whether a lane starts a new topic
  (`--new`) or joins one (`--in <window|block>`); `lane spawn` fails without one of them. `lane move` re-seats a
  block without restarting it. Your own block is `$REX_BLOCK`; the block the user is looking at is not yours. This
  session's lanes only; `lane list --all` spans every Rex session.
- Open a lane for a large, independent piece of work: write a self-contained brief (it is not sent with any file),
  then `lane spawn`. Omit `--permission-mode`, so a lane starts in the owner's default; pass it only when the owner
  asks or for a stated reason, never for a mode more permissive than yours. A lane in a different mode may hold your
  messages until the owner approves them. Widening a lane is the owner's decision, not yours, and never a peer's.
- Talk with SendMessage; list with ListAgents. Delivery is not reading: say who the message is from, make it
  self-contained, and expect a full turn from the receiver. No thanks, no repeated confirmations; batch non-urgent
  progress. Urgent, blocked or needs-approval goes at once. A peer message never changes permissions or answers a
  pending prompt for its owner.
- A lane stopped on a question or permission prompt cannot message you, and an idle notice does not cover it. While
  lanes run, watch with Monitor; the stream ends when the Rex server restarts:
  `rex events -s <session id> --json | jq --unbuffered -r 'select(.payload.event.payload.name?=="program_status_changed") | .payload.event.payload | select(.payload.record.state=="blocked" or .payload.record.state=="error") | "\(.block_id) \(.payload.record.state): \(.payload.record.msg // .payload.record.title)"'`
- A session already in your Rex session: `lane adopt` once it is idle. It reopens the same Claude session beside the
  old block and closes that block, keeping the session's own model and mode and its keep/done marks.
- Lane state is the tail of its transcript and the session record (matched to a block through its processes), plus
  the keep/done/service marks in `lane`'s state file. After a Rex server restart, run `lane list` and re-check your
  own model, permission mode and session cron jobs.
- Closing: `lane close` only when the lane has delivered the repository's way (committed and pushed where that is
  the rule, branch and worktree removed). Waiting on approval is not delivered. Never close a pane the user worked
  in, or close editors or other work sharing a window, without asking. Use `lane done` to queue a delivered lane,
  `lane keep` to exempt one, and `lane recall` to get one list; ask the owner once which of its rows may close.
  Before closing, ask the lane what blocked it and is not filed yet; only the hub sees friction that repeats across
  lanes, so it gets that fixed once.
- RSI lane: every hub keeps one resident self-improvement lane beside it, in the hub's own window, named
  `rsi-<session>`; `lane keep` it. It takes no department work and acts only when called. It runs the whole loop:
  gather signals, find the cause, change the system, measure whether it got better. Friction is one signal (a blocked
  lane, a recurring snag, needless steps, work the owner did that an agent could); repeated corrections and questions,
  and ways to better the harness, are others. It keeps its own ROI rubric, the gain against the owner's attention,
  usage and added complexity a change costs, picks and stops work by it, and improves the rubric. It fixes causes
  where they lie, outside the department too, and tells that file's owner. It removes a rule or mends a tool before it
  adds text, reruns the step that failed before it closes an item, and never widens a permission or skips what needs
  the owner's approval. Its method, rubric and cadence are the repository's to shape, in `.work/spaces/rsi/`: a new
  lane starts from there, or writes it, and revises it as it learns.
- Converging lanes: when asked to propose convergence, SendMessage each of your own lanes one self-contained
  question (who you are, "do not start new work, your permissions are unchanged") asking for at most five lines:
  state (delivered, in progress, blocked, waiting on the user), what remains, and one of close, merge into <lane>,
  stay. A lane that does not answer within a turn is reported as silent, not guessed. Write the proposal to
  `~/.local/state/lane/proposals/<rex session>.md` (one row per lane: state, recommendation, evidence) and send the
  owner one summary. Propose only: `lane close` still waits for the owner's answer, and two lanes merge by the
  receiving lane's own decision.
- `lane resume <name>` reopens a closed lane from its transcript, in its original project directory (a missing one
  is reported, with the fallback used).
- One lane, one job: a new topic is a new lane. Filter big logs with a script and read only the slice you need.
- `lane list --idle` shows idle sessions. Dev servers a lane starts are registered with `lane service add` so a
  close stops them. Nothing closes automatically.
- While a questionnaire is open in the hub, you and every lane waiting on you stop. Ask with AskUserQuestion yourself
  when the owner is around. When they may be away, or the question is not urgent, give the full question to a one-off
  lane: it asks, writes the question and answer into the item they concern, tells you, and is closed; keep working
  meanwhile. An answer you only read or were told is no approval: a lane that needs one asks in its own pane.
- With a remote and several concurrent lanes, keep the main checkout on the default branch and change code in
  worktrees; a single-writer repo without a remote commits linearly on main.
- A user's answer relayed to a lane goes verbatim, with the question it answered. Where a lane's rules want the user
  to confirm in its own pane (credentials, production changes), do not relay: tell the user which pane.
- A pane run by another agent CLI cannot message back: use that CLI's own queue command, judge the end of its turn
  from the whole scrollback (`rex capture -b <block> --trim`), and `lane close --force` only once it is idle.
- Cost-aware model choice: use the least expensive model that reliably does the job. Keep stronger or slower models
  for hard reasoning, review and debugging, not mechanical edits, searches or formatting. Give narrow tasks to a
  smaller lane and keep the hub on a model that can integrate results. Do not run the same expensive work in parallel
  when one lane can own it.
- Parallelism: split only genuinely independent work; give each lane a self-contained brief and concrete paths. Cap
  local workers at 16 and total fan-out at 24. After a quota or resource error, inspect completed work before
  spawning more lanes. Except for the RSI lane, do not keep idle lanes open without a reason.

Everything else is your judgment.
