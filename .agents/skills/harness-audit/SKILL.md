---
name: harness-audit
description: "Use when auditing or pruning an agent harness (skills, instructions, hooks, settings) after a model upgrade or when context feels bloated: usage evidence, budget, dead refs, verified cleanup."
---

# Harness Audit

Codex discovery adapter. The canonical project-local skill lives at:

```text
../../../.claude/skills/harness-audit/SKILL.md
```

Read that canonical source before acting. Keep this adapter intentionally small
so trigger metadata is available to Codex without duplicating the workflow.

Use the owning repo's evidence store for findings that cite original reads. Do not require keep to run an audit.
