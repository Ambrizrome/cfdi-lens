---
name: audit-milestone
description: Audit the current milestone against docs/PLAN.md. Runs tests and lint, collects the git state, then delegates an independent review to the auditor subagent and saves the report. Use at the end of a milestone or before tagging a release.
disable-model-invocation: true
argument-hint: "[milestone] [commit-range] [r2]"
---

Audit milestone: $ARGUMENTS (if empty, infer it from docs/PLAN.md section 14 and `git log`).

Arguments:
- First: the milestone (for example M2b).
- Second, optional: a commit range `A..B` that limits the scope of the audit.
- `r2`, optional: marks a re-audit.

1. Collect evidence yourself. Do not change any file, except regenerating the synthetic data:
   - `git status --short`, `git diff --stat`, `git log --oneline -15`
   - `.venv/bin/pytest -q`
   - `.venv/bin/ruff check .`
   - `.venv/bin/python scripts/generate_synthetic.py` (or whatever command the generator
     uses), then `git diff --exit-code data/synthetic`. If the diff is not clean, report it
     as is; do not fix it.
   - If a range was given: `git log --oneline <range>` and `git diff --stat <range>`.
2. Copy the acceptance criteria for this milestone from docs/PLAN.md section 14. Also name the
   PLAN.md sections the milestone touches (sections 5, 6, 8 and 11, as they apply) so the
   auditor reads them.
3. Invoke the `auditor` subagent. Give it: the milestone, the range if any, the acceptance
   criteria, the PLAN.md sections from step 2, and the raw output of step 1 (do not summarize
   it, do not soften it). If they exist, also give it the implementer's report
   (interpretation decisions) and the list of Deferred items already accepted, without
   summarizing them.
4. Save the auditor's report, unchanged, to `docs/audits/<milestone>-<YYYY-MM-DD>.md`, or
   `docs/audits/<milestone>-<YYYY-MM-DD>-r2.md` if r2 was requested (get the date with
   `date +%F`). Then commit only the report, with the message
   `docs(audit): add <milestone> audit report`, and only if pytest and ruff passed in step 1.
   If they did not pass, do not commit.
5. Show the verdict and the findings to the user. Do NOT fix anything automatically.
   Ask which findings to address.
