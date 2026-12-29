# Large system audit methodology

A reusable pipeline for a large read-only audit that becomes owner decisions and staged, traceable execution:

> contract → dimensions → scan graph (dive → expand → fan-out) → adversarial
> verify → synthesis → questionnaires → staged execution → closure.

Use it when the task spans many objects (sessions, skills, repos, worktrees, services, caches, scheduled jobs, hosts) or several rounds of owner-authorized changes. Scale it by object count × invisibility × authorization complexity: a small task is one node and one questionnaire round; do not spin up a thousand-node graph for it.

## Three iron rules

- Evidence-first: every claim carries an evidence path or a reproducible command and reading. Label `[KNOWN]` / `[OBSERVED]` / `[INFERRED]` / `[GUESS]` / `[UNKNOWN]` plus confidence; never promote `[INFERRED]` to `[KNOWN]`; "not found in this scope" is never "never happened".
- Ledger: every action, decision and blocker is a ledger item with claimant, next step, result and evidence. Open items need the store's required fields (commonly epic + claimant + next). Unresolved items get an owner and a date.
- Owner in the loop: the owner's verbatim answer authorizes only the named actions. Record quote, absolute time, scope and expiry in an authorization ledger. Hard boundaries never open: secrets, private areas, destructive or irreversible actions, sending as the owner, other sessions' panes or stores, quota red lines.

## Phase 00 · Contract and boundaries

- Rewrite the brief into a testable mission: goal, scope, dimensions, depth, budget (tokens / nodes / time / concurrency), hard boundaries, success criteria, expiry. Convert every relative date to absolute time.
- Out of scope / private areas: count size and quantity only, never read content. Secrets: report path, line, key name and permissions only; never copy values into prompts, reports, commits or ledger items.
- Authorization ledger in `STATE.md` (append-only): round, time, owner verbatim quote or choice, opened scope, named actions, expiry. Only named items execute; expired authorization is not reused.
- Start questionnaire R1 (≤4 questions): budget/scale, dimensions, boundary clarifications, whether reversible config changes may be applied directly, parallelism and questionnaire cadence.

## Phase 01 · Dimensions

- Do light read-only reconnaissance first (`du -sh`, `ls`, `ps`, `launchctl list`, `git status`, …) so dimension numbers are real.
- Write `dimensions.md`: 10–20 non-overlapping dimensions, each with id, title, scan file, focus with concrete clues and numbers, exclusions, and at least one falsifiable question. Cover local state (agent session storage, regenerable caches, legacy backups and temp dirs, repo/worktree hygiene, work-store growth, processes/sockets, scheduled jobs, logs/state retention, PATH and broken links, app caches, harness complexity and cognitive load, tool versions and install methods, usage patterns, secret hygiene, disk/retention, performance, documentation), remote hosts, and public best-practice research.
- Each dimension maps to a read-only snapshot under `scan/` written by a re-runnable collector; nodes must be able to recompute cited numbers.

## Phase 02 · Scan graph: dive → expand → fan-out

- Three layers:
  1. **dive**: one node per dimension, read-only scan → findings/ideas/questions.
  2. **expand**: one node per dimension carrying curiosity (1–3 unverified assumptions, counter-intuitive points, boundary conditions) to probe one level deeper; incremental output only.
  3. **fan-out**: one node per object or per gap candidate, flat parallel.
- Node contract: role + dimension + concrete paths/commands + read-only rules
  - the same hard-boundary text prepended to every prompt. Every node must carry curiosity: "what are the 1–3 most worth probing assumptions or counter-intuitive points here, and how would you verify them?" Output JSON: `node, summary, findings[{claim, evidence, evidence_paths[], severity(low|medium|high), reversible, owner_decision_required, suggested_action, confidence}], ideas[{title, detail, novelty, effort, risk}], sources[{title, url, date, note}], questions_for_owner[], curiosity_notes, confidence`. Write the same JSON to `workflow/out/<type>-<id>.json`.
- Batching: pilot 4–5 nodes to validate schema and tooling → then batches. Per-run archive (`archive-run.py <runId> --script <script>`) copies agent jsonl/journal/script to `workflow/transcripts/<runId>/` + INDEX; `digest.py` aggregates `out/*.json` to `_digest.json/.md`. Synthesis and verify nodes read the digest and open specific out files on demand; do not put hundreds of files into context.
- Limits: workflow scripts are plain JS with pure literal meta and no Date.now/Math.random; ≤16 local workers and ≤24 total fan-out; per workflow ≤8 agents / ≤1M tokens unless the owner widens the budget. After a quota or resource error, inspect completed work before dispatching more. Long commands run in background; no sleep-polling loops.
- Failures: record failed nodes (model-safety block, timeout, schema mismatch) explicitly; never silently drop. A model-safety block is preserved with its error text/id, not retried or worked around, and reported to the owner.
- Schema drift: validate every node output; nodes missing required fields are counted and filled by a later gap pass; keep prompt schema and an automated validator in step.

### Node prompt skeleton

```text
You are the <dimension/object> audit node (<id>). Read-only: change no files,
no sudo, no deletes, no write commands. Boundaries: do not read private areas
(<excluded paths>); never print secret values (report path, line, key name
only); public search only, never send internal/private information; if unsure
about a sensitive file, record existence and permissions only.
Scope: <paths/commands>. Goal: <question this node answers>.
Curiosity (required): list 1-3 assumptions or boundary conditions most worth
probing, and how to verify each (command/path).
Evidence: every finding needs evidence (reproducible command, file:line, or
reading); confidence high/medium/low; unknown → [UNKNOWN]; "not found" means
"not observed in this scope", never "never happened"; separate current state
from history and fact from inference.
Return JSON: {node, summary, findings[{claim, evidence, evidence_paths[],
severity, reversible, owner_decision_required, suggested_action, confidence}],
ideas[{title, detail, novelty, effort, risk}], sources[], questions_for_owner[],
curiosity_notes, confidence}. Return JSON only; write the same JSON to
<OUT>/<prefix>-<id>.json.
```

## Phase 03 · Adversarial verification: V01 + V02

- V01 refute: pick the 25–40 most consequential findings (high severity, high payoff, numeric, decision-changing). For each, independently recompute — do not trust the original node's evidence — and output verdict `CONFIRMED | PLAUSIBLE | REFUTED` with the command run and output summary. When unsure, PLAUSIBLE; never round up to CONFIRMED.
- V02 completeness critic: read digest, dimensions and decisions; list coverage gaps (unscanned modes/objects, single-source claims, schema-drift nodes) and 40–80 candidate nodes for the next fan-out.
- Rules: high-severity claims enter the report only if CONFIRMED or marked `[UNVERIFIED]`; REFUTED claims are removed or corrected with a note; distinguish "not true now" from "never true"; every gap gets a disposition (fan-out / explicitly not doing / owner).

### Verify prompt skeleton

```text
You are adversarial verify node <id>. Read-only, reproducible. For each claim
below, try to refute it (default skeptical): independently recompute
(commands/files/state, not the original evidence), then output
{"verdicts": [{"id": "...", "verdict": "CONFIRMED|PLAUSIBLE|REFUTED",
"reason": "...", "recheck": "command + output summary", "corrected": "..."}]}.
Do not produce CONFIRMED to fill quota. Gap pass: output
{"gaps": [{"id": "...", "why": "...", "candidates": [{"id": "...",
"prompt_scope": "...", "question": "..."}]}], "summary": "..."}.
```

## Phase 04 · Synthesis: S01–S05

- S01 systemic reflection: cluster findings into problem domains and name 3–5 structural root causes, separating symptoms from mechanisms; list which "problems" are design trade-offs to calibrate with the owner.
- S02 novel ideas: deduplicate, rank by novelty × payoff / effort / risk, top ~30, each one line with basis and risk.
- S03 cleanup roadmap: each item has id/title/domain/severity, current evidence, root cause + spec, diff or change sketch, verification command, rollback, risk/effort/dependencies; mark reversible vs owner-confirmed. No rollback → not in the roadmap.
- S04 harness proposals: signal → rule/tool → target file → rollback → impact.
- S05 questionnaire material: aggregate all `questions_for_owner` and high-priority findings into themes (≤4 questions per round); never forward raw node questions to the owner.
- Inject settled owner decisions into later node context; otherwise parallel nodes re-ask settled questions.

### Synthesis prompt skeleton

```text
You are synthesis and reflection node <id>. Input: digest and selected
findings (severity/confidence/evidence) plus V01/V02 results. Produce in order:
1) clusters and 3-5 structural root causes (not a symptom list); 2) which
"problems" are design trade-offs to ask the owner about; 3) novel ideas ranked
by impact × feasibility; 4) cleanup roadmap where each item has evidence,
spec, diff sketch, verification command, rollback, risk/effort (no rollback →
excluded); 5) harness proposals (signal → rule/tool → file → rollback);
6) owner questionnaire material, ≤4 questions per round, each with background
evidence, recommended option first with basis, consequence and rollback.
Mark [UNKNOWN] where unsure; do not treat token/node counts as the goal.
```

## Phase 05 · Questionnaire calibration: R1–Rn

- Ask only while the owner is active in this pane; when offline, queue or wait. Never end a turn with "say yes and I will push".
- Each question is self-contained: background with evidence numbers, 2–4 options, recommended option first with basis, consequences and rollback; multi-select marked. Hard boundaries are never offered as options (delete/irreversible, owner-identity sends, credential/settings changes, cross-writing another store, other panes, quota red lines); name such actions individually or ask separately.
- Record verbatim quote/choice + absolute time (from `date`) + scope + expiry in `STATE.md`; create or update a ledger item per accepted sub-item.
- Aggregate: thousands of node questions become a handful of rounds (7 rounds / 28 questions in the reference run). Do not ask reversible small decisions one by one: inside an explicit aggressive window, decide and list each decision with its rollback.
- Aggressive mode: only when the owner types the trigger in this pane. One round (≤4 questions) fixes goal, opened scope, named held-gate actions and closure artifacts; expiry is goal reached or end of day, whichever first. Report starts with "aggressive in progress (until <time>)".

### Questionnaire structure

```text
Q: <one-line question, self-contained with background and evidence>
header: <≤12 chars>   multiSelect: true|false
- A. <recommended> (recommended) - what; basis: <evidence/number>;
  consequence: <impact>; rollback: <how to undo>
- B. <alternative> - ...
```

## Phase 06 · Staged execution: R3–Rn

Authorization tiers (tightening per tier):

| Tier | Example | Authorization | Record |
| --- | --- | --- | --- |
| read-only report | scans, inventories, rechecks | default | findings + evidence |
| reversible config | permissions, harness rule, job frequency | named item / explicitly allowed | diff + rollback + ledger item |
| stop service/job | stop daemon, disable job | named | before/after state + rollback command |
| delete/cleanup | caches, temp dirs, old stores | item-by-item confirmation | dry-run list + freed size + rollback note |
| external send | report, message to others | draft only, never send as owner | file path + unsent statement |

Per-action loop:

1. Ledger item (claimant, next, evidence).
2. Dry-run list (path, size, action, rollback command) and read back that the targets exist.
3. Execute only named items. In a shared dirty repo use a temporary `GIT_INDEX_FILE` and `git commit --only`; never `git add -A`; do not touch another session's staged changes; do not push unless asked.
4. Verify by reading back real state, not just exit code. For permission fixes, re-check after 20–60 minutes and call it a time-point snapshot if concurrent processes regenerate files. Rendered/generated files change only at their source and are not "effective" until apply/switch/reload.
5. Write the exact rollback.
6. Close the ledger item with result/evidence; create an open item for leftovers.
7. Commit only own paths; run repo gates (verify, unit tests, syntax checks, secret scan); read back `git log -1 --stat`.
8. Write the execution log: object, action, numbers, verification command and output, rollback, commit, effectiveness conditions.

Anti-patterns: `git add -A` or overwriting another session's staged changes; reporting "changed the code" as "in effect"; trusting cached files or history as live state (scheduled jobs: read back via the owning session/registry; services: process + port; generated config: apply state); deleting before confirmation; retrying around a model-safety block.

### Execution log entry

```markdown
### <ledger-id> · <title> — done / partial / blocked
- Object / tier: <read-only / config / stop service / cleanup / external>
- Change / action: <path or command + numbers>
- Verify: `<command>` → <output summary / exit code / read-back state>
- Rollback: <exact command or reverse operation>
- Notes: <effectiveness conditions, risks, leftovers>
```

## Phase 07 · Closure and handoff

- `STATE.md`: stage progress, authorization ledger (with expiry), done/not done, open questions, next step. `REPORT.md`: status line, executive summary, next steps, evidence links. Execution logs carry commit hashes and effectiveness conditions. Numbers agree across the three.
- Ledger: completed items closed with result/evidence; blocked items name who/what they wait on; leftovers become open items with owner + date; run the store's check command.
- Commit only own paths; secret scan; no push; record hash per repo.
- Report to owner: results, impact and evidence first, then detail; separate done / effective / not measured; say "gain unknown" when unmeasured; list what waits on the owner and what was not done.
- Aggressive report adds: first line "aggressive in progress (until <time>)"; self-decided N / overruled N with rollback per item; quality gates (no bypass, or bypass listed separately with object, what was skipped, why, how it will be closed); parallelism and approximate cost; scheduled jobs with today's runs and changes.
- Authorization closes: expired or goal reached → back to default; clean temporary files and indexes.

## Cross-cutting mechanics

- Evidence labels and confidence; empty results, zeros and green checks are not evidence alone — pair with a check that could have come out the other way; read back actual state; persist evidence you will cite.
- Hard boundaries prepended to every node prompt: read-only; no secret values; private areas excluded (count only); no sudo (human handoff); public search carries no internal/private information; no sending as owner; no cross-writing another store; model-safety blocks recorded, not retried.
- Parallelism: split only genuinely independent work; ≤16 local workers, ≤24 fan-out; after a quota error inspect completed work first.
- Ledger fields: discover the store's field names before bulk creation; open items need the store's required fields; check failed counts, not only exit code.
- Transcripts: archive per run; keep the structured digest for aggregation and the transcript archive for later search; manage their disk size.

## Pitfalls (observed and generalized)

| Symptom | Cause | Rule |
| --- | --- | --- |
| unknown field on create | assumed field name | check known fields; use the store's required fields |
| huge binary grep timeout | full-file scan of large binary | switch to structured metadata; bound scans |
| cached runs treated as live | history file, not current state | read back via owning session/registry; file presence ≠ live |
| recursive grep of multi-GB project dirs stalls | heavy workflow amplifies load | never recursively grep multi-GB dirs; open by session id or single project |
| patch corrupt on dirty tree | hand-written patch vs concurrent edits | blob + temporary index; shared-tree discipline |
| leading-dash directory treated as option | argument parsing | use `--` or Python |
| concurrent session staged changes | shared worktree/index | temporary `GIT_INDEX_FILE`, own paths only, reset own paths from real index after commit |
| rendered config changed but not applied | needs apply/switch/reload | report "not effective"; change the source, not generated output |
| schema drift / missing fields in nodes | output format variance | strict schema + validator; gap pass fills missing |
| too many questionnaire rounds | asking while scanning | merge first round (budget + dimensions + depth); ask only when needed |
| model-safety block | model policy | record error text/id, stop node, tell owner; never retry or reroute |
| concurrent regeneration reverts permission fixes | time-point state | re-check later; call it snapshot; change source of generated files |
| negative evidence overclaimed | "not found" read as "never" | bounded negative only; `[UNKNOWN]` |
| hundreds of raw questions to owner | no aggregation | aggregate by theme, ≤4 per round; inject settled decisions |
| transcripts grow large | archival over budget | archive per run; keep digest; manage capacity |

## Anti-patterns and scope

- A thousand-node graph for a small task; scanning before aligning on goal and boundaries; scanning before the contract exists.
- Token/node counts as KPI: the goal is actionable findings + owner decisions + executed changes + traceability.
- No rollback in a proposal or commit; mechanism without a felt pain.
- Treating bounded negative evidence as "never"; treating "changed" as "effective"; reporting "action done" as "goal met".

## 30-minute quickstart

1. 5 min contract: write `STATE.md` top (goal/scope/hard boundaries/budget/success/expiry; private areas; secret rules).
2. 10 min dimensions + R1 questionnaire (≤4 questions).
3. 10 min pilot: 4–5 nodes validate schema; digest/archive scripts ready.
4. Scale: fan-out batches; archive transcripts per run; record failed nodes.
5. Verify: V01 refute high-severity claims; V02 gaps + fan-out; produce `verify-and-gaps.md`.
6. Synthesize: S01–S05.
7. Questionnaires: ≤4 per round, recommended first, basis/consequence/rollback; record in `STATE.md`; execute per round (read-only → reversible → stop service → delete item-by-item).
8. Execute with trace: ledger item + evidence + verify + rollback + log; commit own paths only; run gates.
9. Close: update `REPORT.md` / `STATE.md` / logs; close or leave ledger items; report to owner (aggressive first line; self-decided/gates/parallelism/schedule).
10. Remember three things: every node carries curiosity; claims are adversarially verified; every change has ledger item + evidence + rollback.

## Directory skeleton

```text
<task-space>/
├── STATE.md
├── REPORT.md
├── dimensions.md
├── scan/                   # read-only snapshots + re-runnable collector
├── workflow/
│   ├── DESIGN.md
│   ├── *-graph.js          # scan / synth-verify / fan-out graphs
│   ├── digest.py, archive-run.py, render-final.py
│   ├── out/                # node JSON
│   └── transcripts/        # per-run archives (not committed if large)
├── findings/               # S01-S05, verify, questionnaires, execution logs, dry-run TSVs
└── evidence/
```
