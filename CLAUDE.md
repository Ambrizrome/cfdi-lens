# cfdi-lens

Open-source, read-only MCP server that helps Mexican small businesses (PYMES)
analyze CFDI 4.0 invoices (XML) and check counterparties against public SAT data.

## Status
Scope: S2+ (reader + receivables aging + SAT trust layer). Current status and milestones:
docs/PLAN.md section 14.

## Hard rules
- The server is READ-ONLY. Never add tools that modify, delete, or send data.
- Use SYNTHETIC data only. Never create, request, or commit real invoices or bank data.
- Never read or edit `.env` or anything under `data/real/`.
- Code, comments, docstrings, identifiers, JSON keys, and docs are in English, except
  `README.md` (Spanish, main); `README.en.md` is the English version. See Localization.
- Tools compute numbers deterministically in code. The LLM only explains results.

## MCP spec
- Target spec version: 2026-07-28 (stateless; no initialize handshake or sessions).
- Tutorials from before mid-2026 may describe the old session-based protocol.
  Check the official docs at modelcontextprotocol.io before using any SDK API.

## Stack and commands
- Python >= 3.10 with a virtual environment in `.venv`
- Format and lint: `.venv/bin/ruff check --fix . && .venv/bin/ruff format .`
- Tests: `.venv/bin/pytest -q`
- Hooks in `.claude/hooks/` run lint and tests after every edit. Fix what they report.

## Workflow
- Work in small, finished steps. Add or update a test with every new tool.
- Ground truth is `data/synthetic/expected.json`; unit tests check tools against it.
  Spanish agent evals live in `evals/` (PLAN.md section 12).
- Prefer clear, readable code over clever code. Explain trade-offs before large changes.
- Do the minimum that satisfies the current milestone in PLAN.md section 14. Do not add features,
  abstractions or options for future milestones. If you notice something that belongs to a later
  milestone, add one line to the 'Deferred' list at the end of the next audit report and move on.

## Commits
- Work on a branch named after the milestone (for example m1-reader). The user merges it.
- After each finished step or each fixed audit finding, commit locally, but only if
  `.venv/bin/pytest -q` and `.venv/bin/ruff check .` both pass.
- One logical change per commit. Conventional Commits, English messages.
- Never push, amend, force, or rewrite history. Never commit .env, data/real/ or secrets.
- If tests fail and you cannot fix them, stop and report; do not commit.

## Localization
- The product audience is Mexican PYMES, so user-facing product text is in Spanish (Mexico).
- Spanish product text may live only in: `src/cfdi_lens/instructions.py` (server instructions),
  `src/cfdi_lens/messages.py` (tool warnings and notes), `src/cfdi_lens/prompts.py` (MCP prompts)
  (planned, v0.2), `evals/`, and `README.md` (Spanish, main). Do not translate it to English or
  "fix" it. `README.en.md` is the English version of the README.
- Tool descriptions stay in English but keep Spanish domain terms (CFDI, factura, PUE, PPD, RFC).
- Exception: synthetic invoice content (names, concept descriptions, injection texts) may be
  Spanish in `scripts/generate_synthetic.py`, `data/synthetic/` and tests. It is data, not
  product text; identifiers, comments and JSON keys stay English.
- Details: PLAN.md section 10.

## SDK, security and data rules
- Use SDK v2: `pip install "mcp[cli]>=2,<3"` and `from mcp.server import MCPServer`.
- Never use `mcp.server.fastmcp` or `FastMCP`; that import path no longer exists.
- Parse CFDI with `satcfdi` (no custom parser). XML is untrusted input: confirm satcfdi is
  XXE-safe (PLAN.md section 8) or pre-validate with `defusedxml`. Never use plain `xml.etree`.
- Never read, store or log e.firma, CSD, keys or passwords.
- Network access only to the allowed hosts listed in PLAN.md section 7 (`ALLOWED_HOSTS`);
  tests never use the network. Exception: the layer 2 eval runner (PLAN.md section 7) may
  call the Claude API when the owner runs it; never run it yourself.
- Bound every tool response: cap lists, warnings and text lengths, and say how many items
  were omitted.
- 69-B results: include status, oficio, publication date and list cut-off date; distinguish
  the four statuses; always add the notice that the result is informative and needs
  accountant review. Never use evaluative labels. Details: PLAN.md section 9.
- Items marked [reported] in PLAN.md are unverified. Verify before implementing them.
