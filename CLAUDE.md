# CFDI MCP (working name)

Open-source, read-only MCP server that helps Mexican small businesses (PYMES)
analyze CFDI 4.0 invoices (XML) and check counterparties against public SAT data.

## Status
Planning phase. Scope: S2+ (reader + receivables aging + SAT trust layer). See docs/PLAN.md.

## Hard rules
- The server is READ-ONLY. Never add tools that modify, delete, or send data.
- Use SYNTHETIC data only. Never create, request, or commit real invoices or bank data.
- Never read or edit `.env` or anything under `data/real/`.
- Code, comments, docstrings, identifiers, JSON keys, and docs are in English. See Localization.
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

## Localization
- The product audience is Mexican PYMES, so user-facing product text is in Spanish (Mexico):
  the server `instructions`, warnings and notes returned by tools, MCP prompts, and eval questions.
- Keep that text in dedicated modules (`src/cfdi_mcp/instructions.py`, `src/cfdi_mcp/messages.py`).
  Do not translate it to English or "fix" it.
- Tool descriptions stay in English but keep Spanish domain terms (CFDI, factura, PUE, PPD, RFC).

## SDK, security and data rules
- Use SDK v2: `pip install "mcp[cli]>=2,<3"` and `from mcp.server import MCPServer`.
- Never use `mcp.server.fastmcp` or `FastMCP`; that import path no longer exists.
- Parse CFDI with `satcfdi` (no custom parser). XML is untrusted input: confirm satcfdi is
  XXE-safe (PLAN.md section 8) or pre-validate with `defusedxml`. Never use plain `xml.etree`.
- Never read, store or log e.firma, CSD, keys or passwords.
- Network access only to the fixed SAT hosts in PLAN.md section 7; tests never use the network.
- 69-B results: report the objective fact only, never evaluative labels (see PLAN.md section 9).
- Items marked [reported] in PLAN.md are unverified. Verify before implementing them.
