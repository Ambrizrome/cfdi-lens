# CFDI MCP (working name)

Open-source, read-only MCP server that helps Mexican small businesses (PYMES)
analyze their finances from CFDI 4.0 invoices (XML) and bank statements (CSV).

## Status
Planning phase. No application code yet.

## Hard rules
- The server is READ-ONLY. Never add tools that modify, delete, or send data.
- Use SYNTHETIC data only. Never create, request, or commit real invoices or bank data.
- Never read or edit `.env` or anything under `data/real/`.
- All code, comments, docstrings, log messages, and user-facing strings are in English.
- Tools compute numbers deterministically in code. The LLM only explains results.

## MCP spec
- Target spec version: 2026-07-28 (stateless; no initialize handshake or sessions).
- Tutorials from before mid-2026 may describe the old session-based protocol.
  Check the official docs at modelcontextprotocol.io before using any SDK API.

## Stack and commands
- Python with a virtual environment in `.venv`
- Format and lint: `.venv/bin/ruff check --fix . && .venv/bin/ruff format .`
- Tests: `.venv/bin/pytest -q`
- Hooks in `.claude/hooks/` run lint and tests after every edit. Fix what they report.

## Workflow
- Work in small, finished steps. Add or update a test with every new tool.
- Prefer clear, readable code over clever code. Explain trade-offs before large changes.
