# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-11

First release: a read-only MCP server, over stdio, for the CFDI 4.0 invoices (XML) of a
Mexican PYME. Every number is computed in code with `Decimal`; the model only explains the
results.

### Added

- Seven read-only tools. Tool descriptions are in English with Spanish domain terms; warnings
  and notes in the results are in Spanish (Mexico).
  - `list_invoices`: invoices filtered by date range, cfdi_type, counterparty RFC and role
    (issued or received), with totals by cfdi_type and currency over every match.
  - `get_invoice`: full detail of one invoice by UUID, with the documents it relates to and
    the documents that relate to it.
  - `summarize_period`: totals by month and by counterparty, per cfdi_type and currency.
  - `find_duplicates`: the same UUID in several files, or different UUIDs with the same
    issuer, receiver, date and total.
  - `ar_aging`: receivables as of a cut-off date, with payment complements (Pagos 2.0) and
    credit notes (TipoRelacion 01 and 07) applied, in aging bands of 0-30, 31-60, 61-90 and
    91+ days since issue.
  - `check_efos`: looks up an RFC in the local copy of the SAT article 69-B list.
  - `check_cfdi_status`: queries the SAT CFDI status service for one invoice of the loaded
    folder (off by default).
- Trust layer:
  - 69-B list: `check_efos` never downloads. The command
    `python -m cfdi_lens.trust.efos refresh` downloads `Listado_completo_69-B.csv`, checks
    its header and saves it under `CFDI_CACHE_DIR` with a `meta.json`; a failed refresh keeps
    the previous copy. A result gives every matching row (up to 20, with the total) with its
    status, oficio, publication dates and the list cut-off date, a fixed note per status and
    the notice that the result is informative and needs accountant review. A warning fires
    when the copy is more than 30 days old.
  - CFDI status: turned on with `CFDI_ENABLE_STATUS_CHECK`. It sends SAT only the issuer RFC,
    receiver RFC, total and UUID of a CFDI in the loaded folder: one query per call, no
    retries, a 10-second timeout, at least 1 second between queries and a 15-minute in-memory
    cache of found and not-found answers. Unknown SAT answers are returned as raw text, never
    interpreted.
- Configuration through environment variables: `CFDI_DATA_DIR`, `CFDI_OWN_RFC`,
  `CFDI_CACHE_DIR`, `CFDI_ENABLE_STATUS_CHECK`, `CFDI_MAX_FILE_BYTES` and `CFDI_MAX_FILES`.
- Spanish server instructions for the seven tools, with wording rules: "sin pago registrado",
  never "impaga"; aging in days since issue, not overdue days; 69-B results as facts only,
  with no evaluative labels; "solo lectura" for requests to issue, cancel or modify.
- A synthetic data generator with ground truth (`data/synthetic/expected.json`), and unit
  tests against it, including a test that starts the real server over stdio.
- Evals:
  - Layer 1: 25 Spanish cases that check the tool results with no model and no network; they
    run in the test suite.
  - Layer 2: a runner for the Claude API with 27 cases graded deterministically, run only by
    the owner, by hand, and tested with a fake client. For this release the owner ran six
    cases by hand in Claude Code; the reviewed transcripts are in `evals/results/manual/`,
    and all six pass `evals/grade_manual.py`.

### Security

- Read-only: no tool issues, cancels, modifies, deletes or sends invoices. Every tool carries
  the read-only hint; `check_cfdi_status` also carries the open-world hint.
- XML is untrusted input: a file with a DTD or entity declaration is rejected with
  `defusedxml` before `satcfdi` parses it, and SAT responses are parsed with `defusedxml`.
- Files: the server reads only under `CFDI_DATA_DIR` (a file whose real path leaves it is
  skipped) and the two files of the 69-B copy, which must be regular files. The cache folder
  must resolve outside the repository and outside `CFDI_DATA_DIR`.
- Network: only the status check and the refresh command use it, and only to the two hosts in
  `ALLOWED_HOSTS`: HTTPS, exact host match, a fixed path prefix, no redirects, no retries, no
  proxy from the environment, a total deadline and size caps on the decoded response.
- Limits: file size and file count for the folder; every response caps its lists, warnings
  and text lengths and says how many items were left out.
- Text copied from the XML, from file names, from the 69-B file or from SAT goes only in
  `untrusted_` fields, with a note that it is data, not instructions. An invalid argument gets
  a fixed Spanish message that never repeats the value received.
- The project never handles e.firma, CSD, private keys or passwords. Tests never use the
  network.

### Known limitations

- Out of scope for this release: bulk download from SAT (it needs e.firma); issuing,
  cancelling or modifying invoices; bank reconciliation; payroll (N) and transfer (T) CFDI;
  amounts in currencies other than MXN (a PPD invoice in another currency is left out of
  receivables, with a warning); remote HTTP or OAuth transport; web or WhatsApp interfaces;
  billing or SaaS.
- A substituted invoice (TipoRelacion 04) is detected and flagged, not traced.
- Aging counts days since the issue date. These are not overdue days: a CFDI has no due date.
- A credit note that relates several invoices is not allocated to any of them.
- The receivables rules (credit notes, advances, substitution, PUE handling, aging by issue
  date) are not validated by an accountant yet (docs/PLAN.md §13, item 5). Every `ar_aging`
  result says so.
- `list_invoices` returns at most 200 invoices per call; there is no paging.
- Some SAT facts are still unverified ([reported] in docs/PLAN.md §13), among them that the
  69-B host is the official SAT source and the status values for a CFDI that SAT finds.
- Only Python 3.14 has been run, although the package declares Python 3.10 or later.
