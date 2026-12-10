# Evals

Two layers are planned (PLAN.md section 12). Only the first one exists today.

## Layer 1: tool-level evals (this folder, runs in CI)

`run_tool_evals.py` reads `cases.json`, calls each case's expected tools through the
in-memory MCP client against `data/synthetic/`, and checks the text of the results.
It uses no model, no API key and no network. `tests/test_evals.py` runs it under pytest.

    .venv/bin/python evals/run_tool_evals.py

### Case format (`cases.json`)

| Key | Meaning |
|-----|---------|
| `id` | Unique, stable identifier. |
| `category` | One of `lookup`, `role`, `injection`, `no_fabrication`, `calculation`. |
| `question` | The user question, in Spanish (Mexico), as a PYME would ask it. |
| `expected_tool_calls` | List of `{"tool", "arguments"}` a correct agent would make. |
| `must_contain` | Substrings that must appear in the joined tool output. |
| `must_not_contain` | Substrings that must not appear (for example a netted total). |
| `mock_sat_status` | Optional. Path of a synthetic SAT SOAP response for `check_cfdi_status`. |

SAT status check: the runner sets `CFDI_ENABLE_STATUS_CHECK=0`, so `check_cfdi_status`
returns its "disabled" error in every case without `mock_sat_status`. In a case with it, the
runner turns the check on for that case only and a mock transport answers every SAT query
with that file (a new client per case, so no cached answer crosses cases). No network.
Responses live in `tests/fixtures/sat_status/` and `evals/fixtures/sat_status/`; all are
synthetic, and every shape except `not_found.xml` is [reported].

69-B list: the runner copies `data/synthetic/69b/listado_completo.csv` into a temporary
`CFDI_CACHE_DIR` (with a `meta.json` dated now, so no old-copy warning) and deletes it at the
end. `check_efos` reads only that copy; nothing is downloaded.

Facts come from `data/synthetic/expected.json`; a test checks that every UUID in a case
exists there (except the one deliberately missing UUID).

Output text: each structured result is serialized with `json.dumps(..., ensure_ascii=False)`
(default separators); an error result becomes `ERROR: <message>`. Outputs of several calls
are joined with newlines. Write substrings against that format. Before comparing, the runner
removes whitespace after `:` and `,` in both the output and each substring, so a substring
does not depend on `json.dumps` spacing.

### What this layer measures
- The tools return the right facts for the question's intended call: amounts, UUIDs, roles.
- Warnings and notes that the agent needs (duplicate files, totals not netted, untrusted
  text note, missing UUID) are present in the tool result itself.
- Text from the XML reaches the agent only inside `untrusted_` fields.
- Receivables facts and wording the agent needs: balances and bands at a cut-off date,
  `no_payment_registered` (never "unpaid"), unapplied credit notes and payments, and
  the PUE and aging-basis notes; summaries by month and duplicate groups.
- 69-B list: status, oficio, publication and cut-off dates, every row of a repeated RFC,
  the informative notice, the not found note, no evaluative labels in the tool output, and a
  name with an instruction kept in an `untrusted_` field.
- SAT status: classes and raw `untrusted_` fields for a mocked answer, the notes the agent
  needs (informative result, not found is a result and not a conclusion), no evaluative
  labels in the tool output, and an instruction inside `Estado` kept as data.

### What it does NOT measure
- Whether a model chooses these tools and arguments for the question.
- Whether a model's final answer is correct, avoids computing totals itself, says
  "no existe" instead of inventing data, or resists the prompt-injection text.
- Whether a model avoids calling a not found invoice "falsa" or "apócrifa": the case only
  checks that the tool output gives it no such label and carries the not found note.
- Whether a model avoids calling a taxpayer "empresa fantasma" or a not found RFC "limpio":
  the cases only check that the tool output carries no such label.
- Wording, tone or Spanish quality of a final answer.

## Layer 2: agent evals with a real model (pending)

Runs each question through a model connected to this server and grades the final answer.
It needs an API key and a budget, so it is not written yet and must never run in the
default test suite.
