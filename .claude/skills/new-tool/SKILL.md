---
name: new-tool
description: "Add a new MCP tool following the project contract in docs/PLAN.md (test first, implementation, read-only annotation, Spanish messages, and an eval case). Use when implementing any tool listed in PLAN.md section 5."
argument-hint: "[tool name]"
---

Implement the tool: $ARGUMENTS

1. Read docs/PLAN.md sections 5 to 9 for this tool. If it depends on an item marked
   [reported] (section 13) that is not verified yet, STOP and tell the user what to verify.
2. Test first. Use data/synthetic/expected.json as ground truth. If the scenario is missing,
   add it to scripts/generate_synthetic.py and regenerate. Mock any SAT endpoint.
   Expected values are computed in scripts/generate_synthetic.py with plain arithmetic; never
   import cfdi_lens there.
3. Implement the logic as pure functions in its own module (money in Decimal), then a thin
   tool wrapper in src/cfdi_lens/tools/<tool_name>.py. Register it in server.py with
   `ToolAnnotations(readOnlyHint=True)`. English docstring that keeps Spanish domain terms.
   Follow the result conventions in PLAN.md section 5: output schema, exact decimal strings,
   untrusted_ fields with the Spanish note, caps in src/cfdi_lens/limits.py with a total and an
   omitted count, deterministic order, and role checked against CFDI_OWN_RFC.
4. Put every warning or note shown to the user in src/cfdi_lens/messages.py, in Spanish.
   Warnings must also appear in the tool result, not only in server instructions.
5. Add at least one Spanish eval question in evals/ for this tool. If the tool returns
   text taken from XML, add a prompt-injection case.
6. Run `.venv/bin/pytest -q` and `.venv/bin/ruff check .` and fix what fails.
7. Stop and summarize what changed. Commit following CLAUDE.md (one logical change per
   commit, only if pytest and ruff pass). Document the tool in PLAN.md section 5 and any new
   caps in section 8; record any changed criterion in the Decision log (section 16, append
   only); tag new rule claims [reported] unless verified with a date and a primary source.
