---
name: harness-audit
description: "Use when auditing or pruning an agent harness (skills, instructions, hooks, settings) after a model upgrade or when context feels bloated: usage evidence, budget, dead refs, verified cleanup."
---

# Harness Audit

Audit an agent harness (instructions, skills, hooks, settings, scratch state) for
cleanup opportunities. Scan read-only first, propose deletions with evidence, verify
adversarially, and delete only what the owner approves.

## Built-in starting points

Claude Code ships manual audit commands; none runs automatically on a model upgrade,
so invoke them yourself after upgrading:

- `/skill-doctor`: per-skill context cost and recent usage; lists never-called
  skills and plugins (report only).
- `/doctor`: install health, unused extensions versus context cost, slow hooks,
  duplicate or derivable CLAUDE.md content.
- `/doctor prompt-audit [path]`: audits CLAUDE.md/AGENTS.md, skills, commands
  and rules for instructions written for older models, stale paths and
  contradictions; proposes diffs, applies only when asked.
- `/claude-api prompt-audit` and `/claude-api harness-audit`: prompt/skill/tool
  description and harness-code audits that propose diffs.

## Evidence, not vibes

- Usage: count real invocations in transcripts (`~/.claude/projects/*/*.jsonl`,
  regex `"skill"\s*:\s*"<name>"`) and record the last-used date. Do not count
  `/<name>` mentions in prose or skill-listing descriptions; they produce false
  hits. A session file's mtime bounds last use; it is not exact.
- Load-bearing references: grep AGENTS.md, CLAUDE.md, policy files, Taskfile,
  scripts, hooks, work items and sibling skills. A skill named by policy or another
  skill is load-bearing even with zero direct invocations.
- Budget: sum frontmatter description lengths of always-loaded skills against the
  harness limit (treat 8,000 chars as the Codex review threshold; keep each
  description under about 200 chars). Report duplicates, aliases, symlink cycles and
  broken links.
- Dead weight: references to deleted skills, missing paths or scripts in docs and
  hooks, retired tool names, ignored leftovers (`__pycache__` under a removed skill),
  stale worktrees and scratch.

## Ownership and scope

- Global skill trees (`~/.agents/skills`, `~/.claude/skills`) load in every session;
  project skills (`.claude/skills`, plus `.agents/skills` Codex adapter) load only in
  their repo. A downstream overlay whose repo is also `$HOME` has no project-only
  path; its project is the global home.
- Vendor-synced skills are re-materializable through their CLI; a hand-copied
  snapshot with no sync path is stale by default.
- Event-driven runbooks stay global when they touch the global harness or sessions
  across repos.
- To deactivate without deleting, use `disable-model-invocation: true` for Claude or
  the harness's settings override. Do not delete items another session may be
  actively creating or editing; mark them investigate.

## Workflow

1. Inventory targets: the global harness plus recently active repos.
2. Fan out one read-only scan agent per target (a medium workflow is about six
   scanners). Each returns structured findings with id, category, target,
   evidence, recommendation (delete/merge/trim/move/keep/investigate),
   risk and confidence. Never edit during the scan.
3. Deduplicate and verify adversarially in batches (one or two verifier agents).
   Re-check each evidence claim; refute anything actively used, referenced, recently
   modified or owned by another session; mark unverifiable items uncertain.
4. Report results first: confirmed deletions, merges and trims, and keeps with
   reasons. Ask before deleting; never remove load-bearing or shared items unasked.
5. Apply approved cleanup by explicit path: authoritative manifest first (skill
   profile or equivalent), then source directory, activation symlink, bridge links,
   path manifest entries, ownership docs and health scripts. Drop uncommitted edits
   inside a deleted skill deliberately and remove leftover ignored directories.
6. Run the repo's verify gate and commit only your own explicit paths. Never stage or
   commit another session's dirty files.

## Transcript usage snippet

```python
import os, re, time

pat = re.compile(r'"skill"\s*:\s*"([^"]+)"')
stats = {}
for root, _, files in os.walk(os.path.expanduser("~/.claude/projects")):
    for name in files:
        if not name.endswith(".jsonl"):
            continue
        path = os.path.join(root, name)
        mtime = os.stat(path).st_mtime
        for line in open(path, encoding="utf-8", errors="replace"):
            for match in pat.finditer(line):
                item = stats.setdefault(match.group(1), [0, 0.0])
                item[0] += 1
                item[1] = max(item[1], mtime)
for skill, (count, mtime) in sorted(stats.items(), key=lambda pair: -pair[1][0]):
    print(count, time.strftime("%Y-%m-%d", time.localtime(mtime)), skill)
```

## Reporting

Results first, then evidence; label verified, inferred and unfinished claims. Keep
technical terms, commands and paths in English. In this repo, follow AGENTS.md
commit rules and record generic changes through `.upstream/<slug>.md` proposals.
