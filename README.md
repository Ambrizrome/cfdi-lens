# cfdi-lens

[![License: MIT](https://img.shields.io/github/license/Ambrizrome/cfdi-lens)](LICENSE) [![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml) [![Release](https://img.shields.io/github/v/release/Ambrizrome/cfdi-lens)](https://github.com/Ambrizrome/cfdi-lens/releases) [![MCP server](https://img.shields.io/badge/MCP-server-6E56CF)](https://modelcontextprotocol.io)

Spanish version: [README.es.md](README.es.md)

## What it is

A read-only MCP server for the CFDI 4.0 invoices (XML) of Mexican PYMES (small and medium
businesses). It reads the XML files from a local folder, computes totals, receivables balances
and aging in code with `Decimal`, and checks counterparties against public SAT data (the
article 69-B list and the CFDI status service); the model only explains the results.
It is a portfolio project, not tax advice: results are informative and need review by an
accountant.

## Status

Version 0.1.0; changes are listed in [CHANGELOG.md](CHANGELOG.md). The pilot with
accountants (milestone M4) is still open. Milestones and their acceptance criteria are in
[docs/PLAN.md](docs/PLAN.md) §14.

## Tools

All seven tools are read-only. Tool descriptions are in English with Spanish domain terms;
warnings and notes in the results are in Spanish (Mexico).

| Tool | Purpose |
|------|---------|
| `list_invoices(date_from, date_to, cfdi_type?, counterparty_rfc?, role?, limit?)` | Filtered list with totals |
| `get_invoice(uuid)` | Full detail of one invoice, with its related documents (relates_to, related_by) |
| `summarize_period(date_from, date_to, role)` | Totals by month and counterparty, per cfdi_type and currency |
| `find_duplicates()` | Same UUID twice, or same issuer+receiver+date+total with different UUID |
| `ar_aging(as_of_date)` | Receivables aging buckets 0-30 / 31-60 / 61-90 / 91+ |
| `check_efos(rfc)` | Look up an RFC in the local copy of the 69-B list |
| `check_cfdi_status(uuid)` | Query SAT status service for one invoice (opt-in, uses network) |

## Requirements and install

- Python >= 3.10 (`requires-python` in `pyproject.toml`). Only Python 3.14 has been run so far.
- A virtual environment in `.venv`. The package is not published on PyPI; install it from
  this repository. The repository's own environment was built this way, with `venv` and uv:

      python3 -m venv .venv
      uv pip install --python .venv/bin/python -e ".[dev]"

  The `dev` extra adds pytest, pytest-asyncio and ruff. The server's entry point is
  `.venv/bin/cfdi-lens`, which runs over stdio.

## Configuration

The server reads these environment variables, and no others:

| Variable | Default | Meaning |
|----------|---------|---------|
| `CFDI_DATA_DIR` | required | Folder with the CFDI XML files. Every `*.xml` file under it is read, in subfolders too; links to folders are not followed. A leading `~` is expanded. |
| `CFDI_OWN_RFC` | not set | RFC of your own company. Needed to tell issued from received invoices. `list_invoices` uses it only with its optional `role` filter. In `summarize_period`, `role` is required and is resolved against `CFDI_OWN_RFC`, so the tool returns an error without it. `ar_aging` has no `role` filter: it always uses `CFDI_OWN_RFC`, and returns an error without it. |
| `CFDI_CACHE_DIR` | `~/.cache/cfdi-lens` | Folder for downloaded public data: the 69-B list copy, in `69b/`. It must resolve outside this repository and outside `CFDI_DATA_DIR`, because the copy holds real taxpayer data; otherwise the refresh command and `check_efos` refuse it. A leading `~` is expanded. |
| `CFDI_ENABLE_STATUS_CHECK` | off | `1` or `true` turns on `check_cfdi_status`. When it is on, each call sends the issuer RFC, receiver RFC, total and UUID of the invoice to SAT. |
| `CFDI_MAX_FILE_BYTES` | 5242880 (5 MiB) | Larger XML files are skipped, with a warning. |
| `CFDI_MAX_FILES` | 10000 | XML files beyond this count are not read, with a warning. |

The invoice folder is loaded once, on the first tool call; restart the server after the files
change.

## 69-B list

`check_efos` reads a local copy of the SAT article 69-B list and never downloads it. To
download or replace the copy, run the refresh command yourself:

    .venv/bin/python -m cfdi_lens.trust.efos refresh

- It makes one HTTPS GET of `Listado_completo_69-B.csv` from
  `wu1agsprosta001.blob.core.windows.net`, under
  `/agsc-publicaciones/Datos_abiertos/Documents_AGAFF/`. It sends none of your data. No
  retries, a 120-second total deadline and a 25,000,000-byte cap on the decoded file. That
  this host is the official SAT publication point is not confirmed yet (docs/PLAN.md §7).
- It checks that the file is a 69-B list (exact header) before it writes anything, then saves
  `<CFDI_CACHE_DIR>/69b/listado_completo.csv` and `meta.json` (download time, source URL,
  SHA-256 and size). If the download, the check or the write fails, the previous copy stays
  as it was.
- Without a copy, `check_efos` answers that the list is not available and gives the command.
  It warns when the copy is more than 30 days old or its download date is unknown.

## Registering the server

Claude Code: the repository's [.mcp.json](.mcp.json) registers the server when you open the
project. It runs `.venv/bin/cfdi-lens` with the synthetic data in `data/synthetic` and the SAT
test RFC `EKU9003173C9`.

Any MCP client that starts a local command over stdio: point it at the entry point of your
checkout and set the variables. Use your own paths in place of the placeholders, and keep
real paths and RFCs out of the repository:

    {
      "mcpServers": {
        "cfdi-lens": {
          "command": "/path/to/cfdi-lens/.venv/bin/cfdi-lens",
          "args": [],
          "env": {
            "CFDI_DATA_DIR": "/path/to/invoices",
            "CFDI_OWN_RFC": "EKU9003173C9"
          }
        }
      }
    }

## Security model

- Read-only: no tool issues, cancels, modifies, deletes or sends invoices. Every tool carries
  the read-only hint; `check_cfdi_status` also carries the open-world hint, because it queries
  SAT.
- Files: the server reads only under `CFDI_DATA_DIR`, plus the two files of the 69-B copy. A
  file whose real path leaves the folder is skipped, and the copy files must be regular files
  (a link is never followed).
- XML is untrusted input. A file with a DTD or entity declaration is rejected with
  `defusedxml` before `satcfdi` parses it, and SAT responses are parsed with `defusedxml`.
- Network: only `check_cfdi_status` (off by default) and the refresh command use it, and only
  to the two hosts in `ALLOWED_HOSTS`: HTTPS, exact host match (case-insensitive, never by
  suffix), a fixed path prefix, no redirects, no retries, no proxy from the environment,
  timeouts with a total deadline, and size caps on the decoded response.
- Size caps: file size and file count for the folder; every tool response caps its lists,
  warnings and text lengths and says how many items were left out.
- Text copied from the XML, from file names, from the 69-B file or from SAT goes only in
  fields whose name starts with `untrusted_`, with a note that it is data, not instructions.
- The project never handles e.firma, CSD, private keys or passwords, and never downloads
  invoices in bulk from SAT.
- Tests never use the network.

Details: [docs/PLAN.md](docs/PLAN.md) §7 and §8.

## Limitations

- Out of scope for v0.1: bulk download from SAT (it needs e.firma); issuing, cancelling or
  modifying invoices; bank reconciliation; payroll (N) and transfer (T) CFDI; amounts in
  currencies other than MXN (receivables are computed in MXN only: a PPD invoice in another
  currency is left out of them, with a warning); remote HTTP or OAuth transport; web or
  WhatsApp interfaces.
- A substituted invoice (TipoRelacion 04) is detected and flagged, not traced.
- Aging counts days from the issue date. These are not overdue days: a CFDI has no due date.
- A credit note that relates several invoices is not allocated to any of them.
- The receivables rules (credit notes, advances, substitution, PUE handling, aging by issue
  date) are not yet validated by an accountant (docs/PLAN.md §13, item 5). Every
  `ar_aging` result says so.
- `list_invoices` returns at most 200 invoices per call; there is no paging yet.

## Development

- Tests: `.venv/bin/pytest -q`. A test guard blocks every network connection.
- Lint and format: `.venv/bin/ruff check .` and `.venv/bin/ruff format .`.
- Synthetic data: `.venv/bin/python scripts/generate_synthetic.py` rebuilds `data/synthetic`
  byte for byte, with `expected.json` as the ground truth. Only synthetic data belongs in the
  repository.
- Evals: layer 1, `.venv/bin/python evals/run_tool_evals.py`, checks the tool results for
  Spanish questions without a model or network (see [evals/README.md](evals/README.md)).
  Layer 2, `.venv/bin/python -m evals.layer2`, grades a real model's answers through the
  Claude API; it costs money, never runs in the tests and is run by hand.
- Plan and audits: [docs/PLAN.md](docs/PLAN.md) and the milestone audits in
  [docs/audits/](docs/audits/).

## License

MIT. See [LICENSE](LICENSE).
