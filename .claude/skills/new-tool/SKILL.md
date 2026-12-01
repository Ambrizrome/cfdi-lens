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
3. Implement the logic as pure functions in its own module (money in Decimal), then a thin
   tool wrapper in src/cfdi_mcp/tools/<tool_name>.py. Register it in server.py with
   `ToolAnnotations(readOnlyHint=True)`. English docstring that keeps Spanish domain terms.
4. Put every warning or note shown to the user in src/cfdi_mcp/messages.py, in Spanish.
   Warnings must also appear in the tool result, not only in server instructions.
5. Add at least one Spanish eval question in evals/ for this tool. If the tool returns
   text taken from XML, add a prompt-injection case.
6. Run `.venv/bin/pytest -q` and `.venv/bin/ruff check .` and fix what fails.
7. Stop and summarize what changed. Do not commit unless the user asks.
   Update docs/PLAN.md only if the design changed, and say so explicitly.
