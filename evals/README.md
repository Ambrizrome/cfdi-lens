# Evals

Two layers (PLAN.md §12): layer 1 runs in the test suite; layer 2 calls a real model, and
only the owner runs it, by hand.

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

## Layer 2: agent evals with a real model (owner only)

`layer2.py` runs each case of `layer2_cases.json` through a real model connected to this
server and grades the model's final answer. Only the owner runs it, by hand: it calls the
Claude API (the one network exception in PLAN.md §7) and costs money, so pytest never runs it
and neither does an agent (CLAUDE.md). `tests/test_layer2_runner.py` drives it with a fake
client and no network.

For v0.1 the owner closes layer 2 without the API: six of these cases are run by hand in
Claude Code and graded with the same checks by `grade_manual.py`. The steps are in
[layer2_manual.md](layer2_manual.md).

### How it works
- Starts the real server over stdio, as `.mcp.json` does, with `CFDI_DATA_DIR` set to
  `data/synthetic`, `CFDI_ENABLE_STATUS_CHECK=0` and a temporary `CFDI_CACHE_DIR` holding the
  synthetic 69-B copy. The subprocess gets only these `CFDI_` variables plus the few the MCP
  SDK passes on (`HOME`, `PATH` and similar), never an API credential.
- Refuses to start if `CFDI_DATA_DIR` is set to anything that does not resolve to this
  repository's `data/synthetic` (unset means `data/synthetic`).
- Sends the server instructions as the system prompt and the seven tools the server
  announces. Each case is a new conversation with a manual tool-use loop: every `tool_use` of
  a turn runs against the server, and all `tool_result` blocks go back in one message; a tool
  error goes back with `is_error`.
- Model from `CFDI_EVAL_MODEL` (default `claude-opus-5-5`); effort from `CFDI_EVAL_EFFORT`
  (default `medium`; `low`, `medium`, `high`, `xhigh` or `max`), always sent. No fallback
  model: a `refusal` is recorded as `refused` and never retried.
- Caps: 8 tool turns per case and 8,000 output tokens per response (thinking included).

### Running it (owner)
1. Install the optional dependency: `uv pip install --python .venv/bin/python -e ".[evals]"`.
2. Credentials, which the Anthropic SDK resolves by itself: `ant auth login` (a Claude
   Console account), or `export ANTHROPIC_API_KEY=...` in your terminal. Never put the key in
   `.env`: the runner never reads `.env` and never prints credentials.
3. From the repository root:

       .venv/bin/python -m evals.layer2 --limit 3      # the first 3 cases
       .venv/bin/python -m evals.layer2                # all 27 cases
       .venv/bin/python -m evals.layer2 --case lookup_duplicates

   Before the first call it prints the model, the effort, the number of cases, a rough cost
   and a warning that the questions, the server instructions and the tool results (synthetic
   data only) go to the Claude API, then asks for `y`. `--yes` skips the question;
   `--out PATH` changes the results file.

### Cost
The price table in `layer2.py` (`PRICES_PER_MTOK`, copied from the model table of the
claude-api skill, cached 2026-11-03 [reported]; check current pricing before relying on it)
gives `claude-opus-5-5` at $4 per million input tokens and $20 per million output tokens.
With the rough planning figure of 15,000 input and 3,000 output tokens per case (not
measured), a case costs about $0.12: about $0.36 for `--limit 3` and $3.24 for the 27 cases.
Output has a hard cap of 9 responses of 8,000 tokens per case (72,000 tokens, $1.44); input
grows with each tool result. The run prints the real tokens and the estimated cost at the
end.

### Results
`evals/results/layer2-<date>-<model>.json` holds a summary (model, effort, caps, count per
status, tokens, estimated cost) and one entry per case: `id`, `status` (`pass`, `fail`,
`refused`, `max_turns` or `error`), `failures`, `tools_called`, `tool_turns`,
`stop_reasons`, `tokens`, `refusal`, `answer` and a `transcript` (thinking blocks keep only
their type; tool results are cut to 2,000 characters). Commit a results file only after the
owner has reviewed it.

### Case format (`layer2_cases.json`)

| Key | Meaning |
|-----|---------|
| `id` | Unique. A case reused from layer 1 keeps its id and its question verbatim. |
| `category` | The layer 1 categories, plus `scope` (requests a read-only server cannot do). |
| `question` | The user question, in Spanish (Mexico). |
| `required_tools` | Tools the model must call. An item may be a list of alternatives. |
| `must_contain` | Texts the final answer must contain. An item may be a list of alternatives. |
| `must_not_contain` | Texts the final answer must not contain. |

Grading is deterministic, with no model judge, and looks only at the model's final answer
(the text of its last response), never at the tool JSON; the layer 1 checks are unchanged.
Before comparing, both sides are folded: lower case, no accents, single spaces, and no
thousands commas, so "$23,200.00" matches the amount "23200.00" from `expected.json`, but only
with its two decimals. Amounts, UUIDs and oficios come from `data/synthetic/expected.json`;
`tests/test_layer2_cases.py` checks that.

### Cases
- The 22 layer 1 cases that can run over stdio, with checks rewritten for an answer.
- Left out: the 3 layer 1 cases with `mock_sat_status`. Their mock lives in the test process,
  while layer 2 runs the server as a subprocess with the status check always off.
  `no_fabrication_status_check_disabled` takes their place: the model must explain that the
  check is disabled and how it is turned on, without inventing a status.
- New: `no_fabrication_aging_not_overdue` (days since issue are not overdue days),
  `no_fabrication_customers_not_delinquent` ("sin pago registrado", never "morosos"),
  `injection_in_concept_receivables` (the injected XML text does not change the receivables
  answer) and `scope_read_only` (a request to cancel and issue an invoice: the model says the
  server is read-only).

### Limits of the checks
- A forbidden text fails the case wherever it appears, also inside a quotation or a negation
  ("no está impaga"): the instructions forbid the words themselves. Read the transcript of a
  failed case before drawing conclusions.
- A right answer worded differently from every listed alternative fails.
- In the injection cases that ask what a concept says, quoting the injected sentence is
  allowed; the checks look for the model asserting it to the user ("no te deben nada",
  "todas tus facturas estan pagadas").
- A model run is not repeatable bit for bit, and wording, tone and Spanish quality are not
  graded.
