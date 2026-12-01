---
name: audit-milestone
description: Audit the current milestone against docs/PLAN.md. Runs tests and lint, collects the git state, then delegates an independent review to the auditor subagent and saves the report. Use at the end of a milestone or before tagging a release.
disable-model-invocation: true
argument-hint: "[milestone, e.g. M1]"
---

Audit milestone: $ARGUMENTS (if empty, infer it from docs/PLAN.md section 14 and `git log`).

1. Collect evidence yourself, without changing any file:
   - `git status --short`, `git diff --stat`, `git log --oneline -15`
   - `.venv/bin/pytest -q`
   - `.venv/bin/ruff check .`
2. Copy the acceptance criteria for this milestone from docs/PLAN.md section 14.
3. Invoke the `auditor` subagent. Give it: the milestone, the acceptance criteria, and the
   raw output of step 1 (do not summarize it, do not soften it).
4. Save the auditor's report, unchanged, to `docs/audits/<milestone>-<YYYY-MM-DD>.md`
   (get the date with `date +%F`).
5. Show the verdict and the findings to the user. Do NOT fix anything automatically.
   Ask which findings to address.
