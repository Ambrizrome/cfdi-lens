# PLAN: cfdi-lens - Scope S2+ (reader + receivables + trust layer)

Status legend used in this document:
- [verified YYYY-MM-DD, source]: confirmed against a primary source (law, SAT rule, annex,
  official SAT material or official schema). The date and the source are written next to the
  tag. Nothing is [verified] without them.
- [reported]: stated by a secondary source or decided by us without a primary source; MUST be
  re-checked before relying on it (see section 13).

## 1. Goal
A read-only MCP server that lets an AI answer questions about the CFDI 4.0 invoices (XML)
of a Mexican PYME and about the reliability of its counterparties, with every number
computed deterministically in code (Decimal). The LLM only explains results.

Primary purpose: portfolio piece for AI Engineer / FDE roles (MCP design, evals, security,
Mexican tax domain knowledge). Commercial validation is a later, separate step.

## 2. Scope

In scope (v0.1):
- CFDI 4.0 types I (income), E (credit note) and P (payment complement, Payments 2.0),
  read from a local folder through the `satcfdi` library (no custom parser).
- Seven tools (section 5).
- Receivables balance that handles: PPD vs PUE, payment complements indexed per related
  document, credit notes related to an invoice (TipoRelacion 01 and 07).
- Trust layer: SAT article 69-B list lookup and CFDI status lookup (no e.firma).
- Synthetic data with ground truth, unit tests, Spanish agent evals incl. prompt injection.
- Local stdio transport.

Out of scope for v0.1:
- Bulk download from SAT (needs e.firma; the project never handles credentials).
- Issuing, cancelling or modifying invoices. The server is always read-only.
- Bank reconciliation, payroll (N), transfer (T), non-MXN amounts, remote HTTP/OAuth,
  WhatsApp or web interface, billing or SaaS.
- Full tracing of substituted invoices (TipoRelacion 04): detect and warn only.

Possible v0.2 (not committed): screen_counterparties (batch 69-B cross-check for a period),
per-customer credit days to compute due-date aging, multi-currency, substitution tracing,
bank reconciliation; allocation of a credit note that relates several invoices, only as an
explicit, labeled option (candidate methods: chronological FIFO by issue date; pro rata for a
stated global discount); an optional alert for PPD invoices with no payment registered after a
configurable number of days; due-date aging with per-customer credit days; Spanish MCP
prompts (`prompts.py`).

## 3. Stack
- Python >= 3.10, virtual environment in `.venv`
- MCP SDK v2: `pip install "mcp[cli]>=2,<3"`, `from mcp.server import MCPServer`
- `satcfdi` for CFDI parsing only; its status and 69-B helpers are not used (section 16, 2026-12-09)
- `Decimal` for all money. `defusedxml` for any XML parsed outside satcfdi.
- HTTP client for the two SAT endpoints (httpx or what satcfdi already uses), pytest, ruff
- Target MCP spec version: 2026-07-28 (stateless; no initialize handshake or sessions)

Verified API: `MCPServer(name, instructions=..., version=...)`, `@mcp.tool()`, `mcp.run("stdio")`. [verified 2026-11-30, mcp 2.3.0]

## 4. Suggested layout
Indented on purpose (no nested code fences in this file).

    src/cfdi_lens/
      server.py        MCPServer instance, tool registration, entry point
      instructions.py  Spanish server instructions (product layer)
      messages.py      Spanish warnings and notes returned by tools (product layer)
      prompts.py       Spanish MCP prompts (product layer; planned for v0.2, not in v0.1)
      config.py        settings read from environment variables (CFDI_DATA_DIR, CFDI_OWN_RFC,
                       CFDI_CACHE_DIR, CFDI_ENABLE_STATUS_CHECK, CFDI_MAX_FILE_BYTES,
                       CFDI_MAX_FILES)
      limits.py        response size caps for every tool (section 8)
      loader.py        folder scan + satcfdi parsing -> internal models
      models.py        dataclasses / pydantic models
      store.py         in-memory index of invoices by UUID
      queries.py       filters, period summaries and related-document links (pure functions)
      receivables.py   balance and aging logic (pure functions, easy to test)
      duplicates.py    same-UUID and same-data duplicate groups (pure functions)
      trust/
        hosts.py       ALLOWED_HOSTS constant (section 7)
        http_client.py the only HTTP client: allowed hosts, no redirects, size and time caps
        efos.py        69-B CSV download, cache, lookup
        status.py      SAT status service client (SOAP), cache, throttling
      tools/           one module per tool
        common.py      shared output models and helpers (untrusted text, caps, dates, errors)
    scripts/generate_synthetic.py
    data/synthetic/    generated XML + expected.json (ground truth) + fake 69-B CSV
    evals/             agent eval questions and runner (Spanish product text lives here)
    tests/
    docs/PLAN.md

## 5. Tools
| Tool | Purpose |
|------|---------|
| list_invoices(date_from, date_to, cfdi_type?, counterparty_rfc?, role?, limit?) | Filtered list with totals |
| get_invoice(uuid) | Full detail of one invoice, with its related documents (relates_to, related_by) |
| summarize_period(date_from, date_to, role) | Totals by month and counterparty, per cfdi_type and currency |
| find_duplicates() | Same UUID twice, or same issuer+receiver+date+total with different UUID |
| ar_aging(as_of_date) | Receivables aging buckets 0-30 / 31-60 / 61-90 / 91+ |
| check_efos(rfc) | Look up an RFC in the local copy of the 69-B list |
| check_cfdi_status(uuid) | Query SAT status service for one invoice (opt-in, uses network) |

All tools carry read-only hints. Tool descriptions are in English with Spanish domain terms.

Result conventions (from M1):
- Amounts are exact decimal strings, never floats. Results are structured (output schema).
- Free text copied from the XML (names, serie, folio, concept descriptions) and file names
  go only in fields prefixed `untrusted_`, and the result carries a Spanish note that this
  text is data, not instructions. Fixed-format fields (UUID, RFC, TipoDeComprobante, Moneda,
  MetodoPago) are validated by the loader; a file that fails is skipped.
- File names appear only in `untrusted_` fields (for example a warning's `untrusted_path`),
  never inside Spanish text. Warnings are objects: fixed `code`, fixed Spanish `message`
  from messages.py (no file names, XML text or exception text), optional `untrusted_path`,
  and `uuid` when the warning concerns one CFDI (ar_aging adds `related_uuid` for the CFDI
  that caused it).
- list_invoices: sorted by Fecha then UUID; `limit` default 100, max 200, with `truncated`
  and a warning when more match (no offset yet). Totals are computed over all matches,
  grouped by cfdi_type and currency, never netting credit notes or mixing currencies.
  Loader warnings (skipped files, duplicate UUID) are included in `warnings`.
- `role` is issued/received against `CFDI_OWN_RFC`; asking for a role without it is an error.
- Invalid arguments (M4): an argument with the wrong JSON type or an invalid value is an error
  with a fixed Spanish message from messages.py (invalid_date, invalid_limit,
  invalid_cfdi_type, invalid_role, invalid_rfc, invalid_uuid), never pydantic text or the
  value received. The parameters are typed Any with the declared input schema
  (WithJsonSchema), so the schema the model sees does not change, and the tool checks the
  value itself; limit accepts what the SDK accepted before ("5", 5.0), but not a boolean
  (true or false is invalid_limit). counterparty_rfc is trimmed and upper-cased as in
  check_efos, then it must match the loader's RFC pattern, otherwise invalid_rfc; "" no
  longer means "no filter" and is invalid_rfc too, like a blank string. cfdi_type and role
  are never corrected (no case folding).
  What the SDK still adds in English: every tool error
  starts with "Error executing tool <name>: ", and a missing required argument is rejected
  by the SDK before the tool runs, with pydantic's English text, which can repeat the other
  arguments.
- A CFDI whose emisor and receptor are both `CFDI_OWN_RFC` is issued: it counts once, never as received (list_invoices, summarize_period). [reported]
- The invoice store loads the folder once, lazily; file changes need a server restart.
- ar_aging (M2b): `aging_basis` = days_since_issue once, at the result level (v0.2 adds
  days_overdue). Each invoice row exposes total, payments_applied, credit_notes_applied and
  computed_balance as exact decimal strings, plus status, age_days, band and the flags
  balance_mismatch and substituted. Counts (including balance_mismatch_count and
  substituted_count), bands and totals cover every invoice even when rows are capped, and the
  flags do not depend on the capped warnings list. Files the loader did not load
  (except a duplicate UUID, whose first copy was loaded) are listed with a Spanish note that
  balances may be incomplete. The Spanish aging-basis note says that days are counted from
  the issue date, not from a due date, and never calls them overdue days; the PUE note and
  the criteria note are always present. All keys are English. [reported]
- summarize_period (M2b): counts and sums of subtotal and total by month (YYYY-MM of Fecha)
  and by counterparty RFC, always split by cfdi_type and currency; type P vouchers are
  counted with null amounts. The counterparty name is the one on its first CFDI in the
  period, in an `untrusted_` field. [reported]
- find_duplicates (M2b): same_uuid groups one UUID found in several files and marks the one
  file that was loaded; same_data groups different UUIDs with the same issuer, receiver,
  issue day and total. Interpretation: same_data also requires the same TipoDeComprobante
  and Moneda, and leaves out type P vouchers (Total is always 0). A same_data group is a
  coincidence of data, not proof of a duplicate, and the Spanish note says so. [reported]
- get_invoice related documents (M2b): relates_to lists what the CFDI relates
  (CfdiRelacionados with TipoRelacion; for a P, each DoctoRelacionado with its amounts,
  NumParcialidad and FechaPago); related_by lists the loaded CFDI that relate its UUID. Both
  are descriptive and never say whether something was applied (that is ar_aging). [reported]
- check_cfdi_status (M3): off unless `CFDI_ENABLE_STATUS_CHECK` is "1" or "true" (case and
  surrounding spaces ignored); when off it returns an error with a fixed Spanish message that
  says what the query sends to SAT (issuer RFC, receiver RFC, total, UUID) and how to enable
  it, and makes no request. An invalid UUID is an error, never corrected. The UUID must be in
  the loaded folder, otherwise it is an error; re, rr and tt come from that CFDI (issuer RFC,
  receiver RFC, Total), never from the caller. id is the UUID in upper case, as the loader
  stores it; tt is the Total as a decimal string (the XML value as written, without leading
  zeros). Result keys: `uuid`; `code_class` (found, not_found, invalid_expression, unknown;
  from the CodigoEstatus prefix); `estado_class` (active, cancelled, not_found, unknown; from
  Estado without surrounding spaces); the five SAT fields as raw text in
  `untrusted_codigo_estatus`, `untrusted_estado`, `untrusted_es_cancelable`,
  `untrusted_estatus_cancelacion` and `untrusted_validacion_efos` (null when empty or
  missing, cut to 500 characters with a `<field>_truncated` flag); `queried_at` (UTC, ISO
  8601: when SAT answered, kept on a cached answer); `from_cache`; `notes`. Notes always
  present: the untrusted text note, and a note that the result reflects the SAT answer at
  queried_at, is informative and needs review by an accountant. Conditional notes: not_found
  (a result, not an error, and not a conclusion about the CFDI: the data may differ from what
  SAT holds, or the CFDI may be recent), unknown (the value is shown as is and needs review),
  and ValidacionEFOS present (the code is not interpreted; check_efos covers the 69-B list).
  Notes never use evaluative labels. Network and response errors are tool errors with a
  fixed code and a fixed Spanish message from messages.py (status_request_failed,
  status_timeout, status_response_too_large, status_response_invalid), never the exception
  text, the response body or the URL. Annotations: readOnlyHint and openWorldHint. The
  not_found classes rest on the values verified in section 7; found, invalid_expression,
  active and cancelled rest on [reported] values, and whether SAT answers differently for a
  lower-case UUID or a Total with leading zeros is [reported].
- check_efos (M3): reads only the local copy of the Listado completo (section 7) and never
  downloads. The RFC is trimmed and upper-cased, then must match the loader's RFC pattern (12
  or 13 characters, Ñ and & allowed); an invalid RFC is an error, never corrected. Without a
  copy the result has `available` false, `found` null and a note with the refresh command.
  Result keys: `rfc`; `available`; `found`; `matches` (every row of the RFC in file order, at
  most 20, with `matches_total` and a "Y N más" `matches_note`);
  `untrusted_list_cutoff_date_text` (record 1 as written) and `list_cutoff_date` (ISO or
  null); `downloaded_at` (UTC, from meta.json, or null when it is missing, invalid, without a
  time zone or more than 5 minutes in the future); `source_file`;
  `notice` (informative, open data, cut-off date, not an
  opinion on the taxpayer, accountant review); `untrusted_note`; `notes` (the not found note:
  it describes only the copy); `warnings` (copy older than 30 days, copy date unknown, cut-off
  date not recognized, records without 20 fields). Each match: `record_number` (CSV record in
  the file), `untrusted_number`, `untrusted_name`, `untrusted_status` (as written),
  `status_key` (presunto, desvirtuado, definitivo, sentencia_favorable, or null when unknown),
  a fixed `status_note`, and `publications`: per stage and medium (sat or dof) with any text,
  `untrusted_oficio`, `untrusted_publication_date_text` and `publication_date` (ISO, only from
  a single dd/mm/yyyy). Every text from the file is in an `untrusted_` field, cut to 500
  characters with a `<field>_truncated` flag. A copy that cannot be read, is over the size cap
  or is not a 69-B list is an error with a fixed Spanish message. Facts only, no evaluative
  labels (section 9). The status notes are [reported] wording (section 16).

## 6. Receivables computation rules
Rules for M2a as corrected after the M2a audit; the corrections are in the code.
They are NOT validated by an accountant yet (section 13, item 5). Every result carries a
Spanish criteria note that says so. Facts about the outside world that these rules lean on
have their own tags in 'Normative basis' below. The rules live in
`src/cfdi_lens/receivables.py`: pure functions, no I/O, Decimal.

Cut-off date (`as_of`): only CFDI whose Fecha, and payments whose FechaPago, fall on or before
`as_of` count. Dates are compared by their date part. The Fecha of a type P voucher does not
matter, only the FechaPago of each Pago. [reported]

Receivable = income invoice (type I) issued by `CFDI_OWN_RFC`, MetodoPago PPD, Moneda MXN.
[reported]
- Type I without MetodoPago: skipped, counted, warning. [reported]
- PUE: excluded from the balances, counted. [reported]
- The SAT states that a PUE invoice must not be related to a CFDI de pago (Normative basis,
  fact 1). [verified 2026-12-02, SAT material on método de pago, see fact 1]
- PPD in a currency other than MXN: skipped, counted, warning (MonedaDR / EquivalenciaDR
  handling is v0.2). [reported]
- A type P voucher has Moneda XXX. That is normal: it is never skipped or counted as non-MXN.
  [reported]

Balance of an invoice = Total
  minus the sum of ImpPagado of every DoctoRelacionado inside a type P voucher issued by
    `CFDI_OWN_RFC` whose IdDocumento is the invoice UUID and whose MonedaDR is MXN
  minus the Total of every MXN credit note (type E) issued by `CFDI_OWN_RFC` whose
    TipoRelacion 01 and 07 groups relate ONLY that invoice (a single UUID).
  [reported]

Rules:
- Payments are indexed by DoctoRelacionado.IdDocumento, never by the P voucher header.
  One P voucher may settle many invoices (1:N). [reported]
- A type P voucher or a type E credit note issued by anyone other than CFDI_OWN_RFC is never
  applied to a receivable. It is ignored and no new warning code is added. [reported]
- A payment with MonedaDR other than MXN, or a credit note in another currency, is not
  applied; warning. [reported]
- A credit note whose 01/07 relations name more than one UUID (in one group or several) is
  ambiguous: it is applied to no balance, it is listed, and there is a warning. A credit note
  that relates no receivable is ignored. [reported]
- No allocation heuristic is applied (concept-level, FIFO or pro rata): the CFDI 4.0 schema
  carries only the UUID of each related document and no amount per UUID (Normative basis,
  fact 3). [reported]
- Orphan payment: a DoctoRelacionado in a P voucher issued by `CFDI_OWN_RFC` whose
  IdDocumento is not in the loaded folder. It is listed with its amount and a warning, and
  applied to nothing. A payment to a loaded CFDI that is not a receivable (PUE, non-MXN,
  received) is ignored. [reported]
- Cross-check: The ImpSaldoInsoluto of the applied DoctoRelacionado with the highest
  NumParcialidad is compared with two values: the computed balance, and the computed balance
  plus the sum of the credit notes applied to that invoice. Warning (balance_mismatch) only
  when it equals neither value. A REP may or may not reflect an applied credit note, so both
  are accepted. [reported]
- Status: `no_payment_registered` (positive balance and no payment applied; never "unpaid"),
  `partially_paid`, `settled` (zero balance), `credit_balance` (negative balance, kept as is,
  never clipped to zero; warning). [reported]
- Wording stays no_payment_registered and never 'unpaid' or 'impaga': the absence of a REP in
  the folder does not prove that no payment was collected, because LIVA art. 1-B ties
  collection to actual receipt (Normative basis, fact 2). [reported]
- Thresholds such as 30 or 45 days without a REP are operational heuristics, not legal rules;
  no alert is implemented. The REP issue deadline (fifth natural day of the month after the
  payment, RMF) is context only and drives no logic. [reported]
- Aging = `as_of` minus the issue date, in days (CFDI has no due date). Bands 0-30, 31-60,
  61-90 and 91+ (over 90), limits inclusive as written: 30 is 0-30, 31 is 31-60, 90 is 61-90,
  91 is 91+. Only positive balances are in the bands; settled and credit balances are not.
  [reported]
- The output labels the basis as days_since_issue (aging_basis). These are not overdue days.
  Due-date aging (v0.2): days counted from the day after FechaEmision + days of credit, with
  the cartera por vencer kept apart from the cartera vencida; CondicionesDePago is free text
  and is never parsed. [reported]
- TipoRelacion 04 (substitution): if a loaded CFDI dated up to `as_of` relates a receivable
  with 04, warn that its balance may have moved to another UUID. Detect and warn only: both
  invoices stay in the result. [reported]
- Cancellation: always warn that the SAT cancellation status was not checked
  (`check_cfdi_status` is M3). Once the status is known, a cancelled invoice is excluded and
  flagged. [reported]
- PUE invoices are shown as settled at issuance under the PUE option. The XML cannot show
  whether the money was actually collected, and the server has no bank data. [reported]
- The SAT states that if the PUE payment does not arrive in the issue month, the CFDI must be
  cancelled and reissued as PPD (Normative basis, fact 1). [verified 2026-12-02, SAT material
  on método de pago]
- Whether the reissue must use TipoRelacion 04 is not confirmed (section 13, item 10).
  [reported]
- Ground truth: `expected.json` holds the expected receivables at 2026-04-30 and 2026-06-30,
  computed by the generator with plain arithmetic and no import from `cfdi_lens`. [reported]
- expected.json also covers the scenarios added in section 11 for the M2a correction.
  [reported]

satcfdi behavior for P and E vouchers [verified 2026-12-02, satcfdi 26.11.1, lxml 6.2.1,
Python 3.14.4; pinned by tests/test_satcfdi_contract.py on hand-written samples]:
- Pagos 2.0 is at `Complemento["Pagos"]`. `Pago` and each `Pago["DoctoRelacionado"]` are
  always lists, also with a single element.
- `Monto`, `ImpSaldoAnt`, `ImpPagado`, `ImpSaldoInsoluto` and `EquivalenciaDR` are Decimal;
  `FechaPago` is datetime; `NumParcialidad` is an int subclass; `IdDocumento` is str.
- `TipoDeComprobante`, `Moneda`, `MonedaP`, `MonedaDR` and `TipoRelacion` are satcfdi `Code`
  objects: compare `.code`; `str()` gives "code - description" (for example "P - Pago").
- A type P voucher has `Moneda` XXX, `SubTotal` and `Total` 0 and no `MetodoPago`.
- `CfdiRelacionados` is a list of groups, each with a `TipoRelacion` Code and a
  `CfdiRelacionado` list of UUID strings; it is absent (None) when the CFDI has no relations.
Not verified: Pagos 1.0, payments in a currency other than MXN, `ImpuestosDR` content.

### Normative basis
- Fact 1. [verified 2026-12-02, official SAT informational material on método de pago PUE/PPD
  and CFDI de pago, sat.gob.mx, undated] (a) PUE may be used when the full amount is agreed or
  expected by the last day of the issue month; if payment does not arrive that month the
  material says "debes cancelar el CFDI y reexpedirlo como PPD". (b) A PUE invoice must not be
  related to a CFDI de tipo Pago. (c) The material cites CFF arts. 29 and 29-A and RMF rules
  2.7.1.29, 2.7.1.32 and 2.7.1.39 (numbering as of RMF 2026). The text of those rules was not
  read (section 13, item 8).
- Fact 2. [verified 2026-12-02, Ley del Impuesto al Valor Agregado, consolidated text on
  diputados.gob.mx] Art. 1-B: contraprestaciones are considered "efectivamente cobradas" when
  received (in cash, goods or services; advances and deposits included). Art. 5, fracc. III:
  the tax transferred must have been "efectivamente pagado en el mes de que se trate" to be
  creditable. The retrieved copy showed an old reform date in its header (section 13, item 12).
- Fact 3. [verified 2026-12-02, cfdv40.xsd bundled in satcfdi 26.11.1, reproduced in the
  project venv] CfdiRelacionado has the single attribute UUID; CfdiRelacionados has the
  required attribute TipoRelacion; Comprobante.CondicionesDePago is optional free text of 1 to
  1000 characters; a generic Addenda element exists.
- Fact 4. [reported] Guía de llenado del Complemento para Recepción de Pagos 2.0 (read only in
  an undated third-party copy, so not accepted as primary): a CFDI de egreso for devolución,
  descuento or bonificación applies directly to the origin CFDI and no REP is issued for it
  (Apéndice 1, Nota 4); in the first parcialidad ImpSaldoAnt "debe contener el importe total
  del documento relacionado"; the REP is issued by the fifth natural day of the month after
  the payment (RMF rule 2.7.1.32 as cited there).
- Fact 5. Catalog c_TipoRelacion: 04 "Sustitución de los CFDI previos" [verified 2026-12-02,
  SAT frequently-asked-questions material on cancelación de facturas, sat.gob.mx]; 01 "Nota de
  crédito de los documentos relacionados" and 07 "CFDI por aplicación de anticipo" [reported]
  (seen only in secondary sources).

## 7. Trust layer
check_efos:
- Reads a local copy of the 69-B CSV, downloaded over HTTPS from
  wu1agsprosta001.blob.core.windows.net under the path
  /agsc-publicaciones/Datos_abiertos/Documents_AGAFF/.
  [verified 2026-12-09, satcfdi 26.11.1 sat.py:252,754-755] satcfdi downloads the list from this host.
  [verified 2026-12-09, live probe] Listado_completo_69-B.csv is served from that path over
  HTTPS (HTTP 200, no redirect). Format of that file:
  - Encoding Windows-1252 (cp1252). Not UTF-8, and not Windows-1250: byte 0xD1 must read as Ñ;
    in 1250 it reads as Ń, and RFCs that contain Ñ then fail the t_RFC pattern.
  - Record 1 is a notice that carries the list cut-off date ("Información actualizada al <d> de
    <month> de <yyyy>"); it differs from the HTTP Last-Modified date. Record 2 is a title,
    record 3 the header, data from record 4. Every record has 20 fields; lines end in CRLF.
  - Some quoted fields contain line breaks, so the file is parsed as CSV over the whole text,
    never line by line.
  - Header, by index: 0 No; 1 RFC; 2 Nombre del Contribuyente; 3 Situación del contribuyente;
    4 Número y fecha de oficio global de presunción SAT; 5 Publicación página SAT presuntos;
    6 Número y fecha de oficio global de presunción DOF; 7 Publicación DOF presuntos;
    8 Número y fecha de oficio global de contribuyentes que desvirtuaron SAT;
    9 Publicación página SAT desvirtuados;
    10 Número y fecha de oficio global de contribuyentes que desvirtuaron DOF;
    11 Publicación DOF desvirtuados; 12 Número y fecha de oficio global de definitivos SAT;
    13 Publicación página SAT definitivos; 14 Número y fecha de oficio global de definitivos DOF;
    15 Publicación DOF definitivos;
    16 Número y fecha de oficio global de sentencia favorable SAT;
    17 Publicación página SAT sentencia favorable;
    18 Número y fecha de oficio global de sentencia favorable DOF;
    19 Publicación DOF sentencia favorable.
  - Column 3 has exactly four values: Presunto, Desvirtuado, Definitivo, Sentencia Favorable.
  - Data quality (snapshot 2026-12-09, 15,126 data rows): 91 RFC values are made
    only of the letter X; 84 RFCs appear on more than one row, 56 of them with different
    statuses; oficio fields are free text, mostly "<number> de fecha <d> de <month> de <yyyy>";
    publication dates are mostly dd/mm/yyyy, with some date ranges, dd-mm-yyyy values,
    two-digit years and 5-digit numbers.
  [reported] That this host is the official SAT publication point; the other four files
  (Definitivos, Desvirtuados, Presuntos, Sentencias favorables); update frequency; reuse terms.
  See section 13 item 3.
- Uses its own downloader in the HTTP client module, not satcfdi `list_69b()`, which keeps only
  RFC and status (no oficio, no dates) and writes into site-packages.
  [verified 2026-12-09, satcfdi 26.11.1 sat.py:34,57,261,267]
- The copy is refreshed only by the explicit command `python -m cfdi_lens.trust.efos refresh`;
  the tool never downloads, and warns when there is no copy or the copy is older than 30 days.
  The command makes one GET of the Listado completo URL through the single HTTP client (no
  retries), parses the bytes and, only if they are a 69-B list, writes them to temporary files
  and renames them over the copy, with a meta.json (downloaded_at in UTC ISO 8601, source_url,
  sha256, decoded_bytes). If the download, the check or the write fails, the previous copy
  stays as it was. Only Listado_completo_69-B.csv is used; the other four files stay
  [reported] and are not read.
- Copy location: `<CFDI_CACHE_DIR>/69b/` (default `~/.cache/cfdi-lens/69b/`), outside the
  repository, because it holds real taxpayer data. The list is parsed once, on first use, and
  again only when the file's mtime or size changes.
- Every answer includes the list cut-off date: the original text of record 1, and the date
  only when that text is exactly "Información actualizada al <d> de <mes> de <aaaa>" (month in
  Spanish, any case); otherwise the date is null, with a warning, and the file is not rejected.
- A header that is not exactly the 20 columns of this section, in order, rejects the whole
  file. A data record without 20 fields is skipped and counted in a warning.
- Wording is factual only (see section 9). Absence from the list does not mean "clean".

check_cfdi_status:
- Opt-in via environment variable (it sends invoice data to SAT).
- SOAP 1.1 service ConsultaCFDIService, method Consulta, one string parameter expresionImpresa.
  Endpoint https://consultaqr.facturaelectronica.sat.gob.mx/ConsultaCFDIService.svc, SOAPAction
  http://tempuri.org/IConsultaCFDIService/Consulta.
  [verified 2026-12-09, SAT ConsultaCFDIService document v1.3 (Nov 2020) and satcfdi 26.11.1 sat.py:582,584]
  [verified 2026-12-09, live probe] The WSDL has one SOAP 1.1 binding (BasicHttpBinding,
  document/literal) with the single operation Consulta, this SOAPAction and this address, and
  the service answered a synthetic query.
  [reported] The ConsultaResult schema, which the WSDL imports from ?xsd=xsd2 (not fetched);
  rate limits beyond the SAT request not to raise queries per hour; terms of use (none
  published found).
- expresionImpresa: satcfdi sends ?re=...&rr=...&tt=...&id=... with no fe, tt is the XML Total
  as is (no zero padding) and the RFC is not URL-encoded.
  [verified 2026-12-09, satcfdi 26.11.1 sat.py:562-568]
  [verified 2026-12-09, live probe] SAT accepts this form as a valid expression: a synthetic
  query with no fe, the generic RFC XAXX010101000 as issuer and receiver, tt=0.00 and a
  made-up UUID got N - 602 (not found), not N - 601.
  [reported] Whether an existing CFDI 4.0 is found without fe, whether fe (last 8 characters
  of Sello) changes the answer, and how SAT treats & and Ñ in an RFC. See section 13 item 2.
- This server's request (section 5) sends the same expression with no fe, and: the SOAP body
  carries it as escaped XML text (& written as &amp;), with no CDATA section; id is the UUID
  in upper case, as the loader stores it, even when the XML writes it in lower case; tt is
  str(Decimal) of the parsed Total, so it is the XML value as written except for leading
  zeros.
  [reported] That SAT answers these three forms as it answered the live probe, which sent the
  expression inside CDATA: no request in this form has been sent to SAT.
- Response fields CodigoEstatus, Estado, EsCancelable, EstatusCancelacion, ValidacionEFOS.
  [verified 2026-12-09, live probe] For the synthetic not-found query: HTTP 200; the five
  fields are children of ConsultaResult in the namespace
  http://schemas.datacontract.org/2004/07/Sat.Cfdi.Negocio.ConsultaCfdi.Servicio;
  CodigoEstatus is "N - 602: Comprobante no encontrado." (code, colon, text); Estado is
  "No Encontrado"; EsCancelable, EstatusCancelacion and ValidacionEFOS are empty elements
  without xsi:nil.
  [reported] The N - 601 text; the "S - ..." code for a found CFDI; Estado "Vigente" and
  "Cancelado"; the EsCancelable and EstatusCancelacion texts; ValidacionEFOS 100 (on the 69-B
  list) and 200 (not on it).
- Uses its own client in the HTTP client module, not satcfdi `status()`, which has no timeout,
  does not handle N 601 or N 602 and returns raw text.
  [verified 2026-12-09, satcfdi 26.11.1 sat.py:511-519, 588-592]
  The SOAP response is untrusted XML and is parsed with defusedxml.
- One query per call, with no retries and no backoff. Each request has a 10 s timeout, which
  is also its total deadline (see the HTTP client below). At least 1 s passes between the
  starts of two real queries in the process: the interval is measured from the moment the
  previous query was sent, also when it ended in a timeout. Answers are cached only in
  memory, per UUID, for 15 minutes; only found and not_found answers are cached, never
  errors, unknown or invalid_expression answers. A cached answer keeps its original
  queried_at and is marked from_cache. Limits in section 8.

Allowed hosts:
| Host | Path prefix | Use | Status |
|------|-------------|-----|--------|
| consultaqr.facturaelectronica.sat.gob.mx | /ConsultaCFDIService.svc | check_cfdi_status (SOAP status service) | [verified 2026-12-09, SAT ConsultaCFDIService document v1.3 and satcfdi sat.py:582]; live service answered [verified 2026-12-09, live probe] |
| wu1agsprosta001.blob.core.windows.net | /agsc-publicaciones/Datos_abiertos/Documents_AGAFF/ | check_efos (69-B CSV download) | used by satcfdi [verified 2026-12-09, satcfdi sat.py:252]; served the CSV over HTTPS [verified 2026-12-09, live probe]; official source [reported] |

- The server contacts only the hosts in the table; the layer 2 eval runner (evals/,
  development only) may contact the Claude API, only when the owner runs it by hand, never
  from pytest, and only with synthetic data.
- Both features use only these fixed hosts (no user-supplied URLs).
- HTTPS only. Host matching is exact and case-insensitive, never by suffix:
  blob.core.windows.net is a shared Azure domain. Each request path must also start with the
  host's path prefix. Redirects to any other host or prefix are refused.
- The code keeps them in an `ALLOWED_HOSTS` constant in `src/cfdi_lens/trust/hosts.py`.
  A test fails if any other host is contacted.
- All HTTP goes through a single client module that enforces ALLOWED_HOSTS (implemented in M3).
- Total deadline (M4): the timeout of `fetch` is both the httpx timeout of each network
  operation and the total deadline of the request. `fetch` runs the request in a daemon
  worker thread and waits for its result only for the time left, so it raises Timeout at the
  deadline even while a single read is blocked; the tests accept timeout + 1 s. The worker is
  not stopped: it can keep reading until an httpx per-operation timeout ends it or until it
  reads the next body chunk after the deadline, and its result is then dropped. The worker
  only reads: the 69-B copy and the status cache are written by the caller, after `fetch`
  returns. Accepted cost: the worker does not check the deadline while the response headers
  arrive, so a server that sends them slowly, a few bytes at a time, can keep it alive past
  the timeout (each read is still bounded by the httpx timeouts). `fetch` still returns on
  time; the risk is limited to the hosts in ALLOWED_HOSTS, and check_cfdi_status starts at
  most one query per second.
- Tests never touch the network.

## 8. Security
- Read only under `CFDI_DATA_DIR`. Reject path traversal and symlinks that escape the folder.
- XML is untrusted input. Confirm that satcfdi parsing is safe against XXE and entity
  expansion; if not, pre-validate files with `defusedxml` before handing them to satcfdi.
  [verified 2026-12-02, satcfdi 26.11.1, lxml 6.2.1, libxml2 2.14.6, Python 3.14.4]
  satcfdi parses with a shared lxml parser in `satcfdi/utils.py`: `no_network=True`,
  `huge_tree=True`, `recover=True`, `remove_comments`, `remove_pis`, `remove_blank_text`,
  `collect_ids=False`; `resolve_entities` is not set (lxml default). Reproduced here:
  a nested internal entity (3 levels, 10x each) expanded to 1000 characters; an external
  `file://` entity was not resolved (empty text). Conclusion: satcfdi alone does not block
  entity expansion, and `huge_tree=True` relaxes libxml2 size limits, so the loader rejects
  any file with a DTD or entity declaration (`defusedxml`, `forbid_dtd=True`) before satcfdi
  sees it. Not tested: a full billion-laughs payload against satcfdi's parser, other lxml or
  libxml2 versions. Also not tested for the defusedxml pre-check [reported]: XML that expat
  and libxml2 parse differently (e.g. encoding), very deep nesting with `huge_tree=True`, and
  an entity requesting network access.
- Limits on file size and file count. Limit the size of the downloaded 69-B CSV.
- Downloaded 69-B CSV files and SOAP responses are untrusted input: size cap, defensive
  parsing (defusedxml for XML), no execution of content.
  [verified 2026-12-09, live probe] The SOAP response came gzip-compressed (Content-Length 397,
  496 bytes decoded) and parsed with defusedxml (forbid_dtd=True); size caps count decoded bytes.
  [verified 2026-12-09, live probe] The 69-B CSV was 4,903,313 bytes, sent uncompressed.
- check_cfdi_status limits, in `src/cfdi_lens/limits.py`: `STATUS_RESPONSE_MAX_BYTES` 64 KiB
  of decoded response (after gzip); `STATUS_TIMEOUT_SECONDS` 10 per request, no retries;
  `STATUS_MIN_INTERVAL_SECONDS` 1 between two real queries to SAT;
  `STATUS_CACHE_TTL_SECONDS` 900 for the in-memory cache per UUID (found and not_found
  answers only). Raw SAT fields use the 500-character untrusted text cap.
- check_efos limits, in `src/cfdi_lens/limits.py`: `EFOS_CSV_MAX_DECODED_BYTES` 25,000,000
  decoded bytes (after gzip) for the download and for reading the local copy (the 2026-12-09
  file had 4,903,313); `EFOS_DOWNLOAD_TIMEOUT_SECONDS` 120 for the refresh request (a total
  deadline, no retries); `EFOS_MAX_MATCHES` 20 rows per RFC, with `matches_total`;
  `EFOS_COPY_MAX_AGE_DAYS` 30 before the old-copy warning. Text from the file uses the
  500-character untrusted text cap. Besides `CFDI_DATA_DIR`, the server reads only
  `<CFDI_CACHE_DIR>/69b/listado_completo.csv` and `meta.json`. Both must be regular files: a
  symlink (never followed) or any other kind of file makes the copy invalid.
- The refresh command and the loading of the 69-B copy refuse a `CFDI_CACHE_DIR`, or a `69b/`
  folder in it, that resolves (`resolve()`, symlinks followed) inside the project root or
  inside `CFDI_DATA_DIR`, with a fixed Spanish message. The refresh checks before any request
  or write. The project root is the source checkout the package runs from (`src/` next to
  `pyproject.toml`); an installed package has none, so only `CFDI_DATA_DIR` applies.
- Text inside XML (Addenda, descriptions) is data, never instructions. Tools expose it only in
  `untrusted_` fields with a note (section 5); file names never enter message text.
- Bound every tool response: cap lists, warnings and text lengths, and say how many items
  were omitted. Initial values, in `src/cfdi_lens/limits.py` (configurable later):
  at most 20 warnings per response (with `warnings_total` and a Spanish "Y N más" note);
  untrusted free text cut to 500 characters with a `<field>_truncated` flag; at most 100
  concepts per invoice in get_invoice (with `concepts_total` and a note); list_invoices
  `limit` default 100, max 200. M2b, each with a `<list>_total` and a "Y N más" note:
  ar_aging at most 200 invoice rows, 50 orphan payments, 50 ambiguous credit notes and 20
  skipped files; summarize_period at most 100 rows per list; find_duplicates at most 50
  groups per rule and 20 files or UUIDs per group; get_invoice at most 50 entries in each of
  relates_to and related_by.
- No e.firma, CSD, keys or passwords are ever read, stored or logged.
- No real data in the repository.

## 9. Presenting 69-B results (legal wording)
Not legal advice; to be confirmed with a professional. Principles:
- Report only the objective fact from the public source, with status, oficio, publication
  date and list cut-off date.
- Never use evaluative labels such as "empresa fantasma" or "facturera".
- Distinguish the four statuses. Presunto is not a final resolution. Status notes describe the
  procedural stage and never qualify it. The four status names are those recorded in section 7.
- Always add that the result is informative, based on open data, and needs accountant review.
The exact Spanish text lives in `messages.py`.

## 10. Localization (decision: Scenario A)
- Spanish only in the product layer, which lives only in:
  `src/cfdi_lens/instructions.py` (server instructions), `src/cfdi_lens/messages.py` (warnings and
  notes returned by tools), `src/cfdi_lens/prompts.py` (MCP prompts; planned for v0.2, not in
  v0.1), `evals/` (eval questions), and `README.md` (Spanish, main README).
- English everywhere else: code, comments, docstrings, identifiers, JSON keys, tool descriptions
  (keeping Spanish domain terms), CLAUDE.md, hooks, and `README.en.md` (English version of the
  README).
- Any doc inside evals/ is in English; only eval questions and cases are in Spanish.
- Synthetic invoice content (names, concept descriptions, injection texts) may be Spanish in
  `scripts/generate_synthetic.py`, `data/synthetic/` and tests: it is data, not product text.
- Critical warnings must also appear in tool results, because not every client shows server
  instructions to the model.

### 10.1 Glossary ES-EN
- CFDI - digital tax invoice (Comprobante Fiscal Digital por Internet)
- factura - invoice
- CFDI de ingreso (I) - income invoice
- CFDI de egreso (E) - credit note document
- nota de crédito - credit note
- complemento de pago / REP (Recibo Electrónico de Pago) - payment complement
- CFDI de pago (P) - payment voucher
- PUE (pago en una sola exhibición) - single-payment method
- PPD (pago en parcialidades o diferido) - installments or deferred payment method
- parcialidad - installment
- saldo anterior (ImpSaldoAnt) - previous balance
- importe pagado (ImpPagado) - amount paid
- saldo insoluto (ImpSaldoInsoluto) - outstanding balance
- documento relacionado - related document
- tipo de relación - relation type
- sustitución - substitution
- devolución - return
- cuentas por cobrar - accounts receivable
- cartera vigente / por vencer - current (not yet due) portfolio
- cartera vencida - overdue portfolio
- antigüedad de saldos - aging of balances
- fecha de vencimiento - due date
- días de crédito - credit days
- condiciones de pago - payment terms (free text)
- cobro - collection
- contraprestación - consideration
- emisor / receptor - issuer / recipient
- folio fiscal (UUID) - fiscal folio
- RFC - taxpayer ID
- EFOS (69-B) - list of taxpayers presumed to issue invoices for simulated operations
- oficio - official letter
- PEPS - FIFO
- prorrateo - pro rata
- PAC - authorized certification provider
- RMF - Resolución Miscelánea Fiscal
- CFF - Código Fiscal de la Federación
- LIVA - Ley del Impuesto al Valor Agregado
- NIF - Norma de Información Financiera
- Anexo 20 - CFDI technical standard annex
- Guía de llenado - official filling guide
- PYME - small and medium business
- FechaPago - payment date
- Addenda - free-form extension of the CFDI

## 11. Synthetic data and ground truth
The generator produces XML plus `expected.json`. Scenarios:
PUE paid; PPD paid in two complements; PPD with no payment registered at 45 days; PPD partially paid;
one P complement settling several invoices; credit note (E, relation 01); advance applied
(E, relation 07); substituted invoice (relation 04, warning only); duplicate invoice;
non-MXN invoice; credit note relating two invoices (ambiguous); payment dated after a
cut-off date; overpaid PPD; payment to a UUID with no file; possible duplicate (the same
supplier invoice captured twice: same issuer, receiver, issue day and total, different UUID);
invoice from a supplier present in a fake 69-B CSV (statuses Presunto, Desvirtuado,
Definitivo, Sentencia Favorable); cancelled invoice via a mocked status response.
Scenarios added for the M2a correction: PPD with a partial payment and an applied credit
note, in two variants (REP ImpSaldoInsoluto reflects the credit note; REP ImpSaldoInsoluto
does not reflect it), both with the same computed balance and no balance_mismatch; PPD with a
payment whose ImpSaldoInsoluto equals neither accepted value (balance_mismatch expected);
payment with MonedaDR other than MXN (payment_not_mxn); credit note in a currency other than
MXN relating an MXN receivable (credit_note_not_mxn); type I invoice without MetodoPago
(no_payment_method_count above zero); credit note issued by a third party naming an own
invoice (ignored); type P voucher issued by a third party naming an own invoice (ignored).
The two credit notes of these variants (files 30 and 32: same client, issue day and total,
each crediting a different invoice) are kept on purpose as a find_duplicates rule 2 group: a
deliberate false positive, because the rule flags coincidences of data, not certain
duplicates.
Use obviously fake seals and certificates and the SAT test RFCs (EKU9003173C9, XAXX010101000).
The fake 69-B file must not contain real taxpayer names.

## 12. Tests and evals
- Layer 1: unit tests per tool against `expected.json`; SAT endpoints mocked.
- Layer 2: about 25 Spanish agent evals, including prompt-injection XML, questions where the
  correct answer is "no payment registered" (not "unpaid"), and questions that tempt the model
  to call a supplier fraudulent.
- Layer 2 runner (M4): `evals/layer2.py`, with 27 cases in `evals/layer2_cases.json`. Only the
  owner runs it, by hand, against the Claude API (section 7); pytest never does, and tests it
  with a fake client and no network. It starts the real server over stdio on data/synthetic
  with the status check off and grades the model's final answer deterministically, with no
  model judge: tools that must be called, texts and exact amounts from expected.json that must
  appear, and texts that must not appear. The 3 layer 1 cases with a mocked SAT status are left
  out, because the mock lives in the test process and the server subprocess keeps the check
  off; a case for the disabled path takes their place. Details: evals/README.md.

## 13. Items to verify before relying on them
Research done by a secondary source and NOT yet confirmed by us:
1. Competitors. [reported] mx-fiscal-mcp-server (TypeScript; validates RFC/CURP/CLABE/NSS,
   reads CFDI 4.0, queries SAT status), mcp-cfdi-mx (issuing/sealing), sat69 MCP on LobeHub
   (69/69-B lists only), cfdi-app (MCP + WhatsApp), sat-efos-tracker (Python, not MCP).
   The claimed gap (one Python engine combining local XML + receivables + status + 69-B)
   needs checking against the actual repositories. Note the TypeScript one already overlaps.
2. SAT status service. [verified 2026-12-09, SAT ConsultaCFDIService document v1.3 and
   satcfdi sat.py:582,584] endpoint and SOAPAction. [verified 2026-12-09, satcfdi sat.py:562-568]
   what satcfdi sends. [verified 2026-12-09, live probe] the service answers, the WSDL binding
   is SOAP 1.1, the expresionImpresa without fe is accepted, and the shape of a not-found answer
   (CodigoEstatus "N - 602: ...", Estado "No Encontrado", empty fields without xsi:nil).
   Details in section 7.
   Still [reported]: the ConsultaResult schema (?xsd=xsd2), whether an existing CFDI 4.0 is
   found without fe, the treatment of & and Ñ, the N - 601 text, the values for a found CFDI
   (Estado, EsCancelable, EstatusCancelacion, the "S - ..." code, ValidacionEFOS 100/200),
   rate limits and terms of use.
3. 69-B CSV. [verified 2026-12-09, satcfdi sat.py:252] satcfdi downloads from
   wu1agsprosta001.blob.core.windows.net over HTTPS. [verified 2026-12-09, live probe] for the
   Listado completo file: encoding Windows-1252 (closes the 1250 vs 1252 question), cut-off
   date in record 1, header in record 3, 20 columns, four status values, quoted fields with
   line breaks. Details in section 7.
   Still [reported]: that this host is the official SAT source, the other four file names,
   update frequency and reuse terms.
4. satcfdi. [verified 2026-12-09, pip show satcfdi and dist-info METADATA] version 26.11.1,
   MIT, declares Requires-Python >=3.10.
   - [verified 2026-12-02, satcfdi 26.11.1 in the project venv] `CFDI.from_string` parses a
     minimal unsigned CFDI 4.0 built from a text template with fake seals; `Total` comes back
     as `Decimal`, `Fecha` as `datetime`.
   - [verified 2026-12-02, satcfdi 26.11.1 in the project venv] Parser config and entity
     behavior as recorded in section 8. Mitigation: defusedxml pre-check, enough for local
     XML [verified 2026-12-09, project venv]. It does not cover the SOAP response (section 8).
   - [verified 2026-12-09, satcfdi 26.11.1 sat.py:561 and sat.py:754] API: `SAT.status(cfdi) -> dict`
     and `list_69b()`; neither is enough for M3 (section 7).
   - Still [reported]: release date, maintenance, real support for Python 3.10 to 3.13
     (only 3.14.4 was run).
   The network checks required before building M3 tools on items 2 and 3 were closed on
   2026-12-09 with the owner's explicit OK [verified 2026-12-09, live probe]: the WSDL, one
   status query with a made-up UUID (answer N - 602) and one 69-B CSV download; results in
   section 7. The M3 gate is closed.
   Still [reported] and not blocking M3: the ConsultaResult schema (?xsd=xsd2), the N - 601
   text, the SAT page that names the 69-B host as its official source, the other four 69-B
   CSV files, the "S - " code prefix for a found CFDI, and the Estado values Vigente and
   Cancelado. Reason: the tools return unknown values as raw text without interpreting them
   (section 16, 2026-12-09). Checking any of them needs the network, each time only with the
   owner's explicit OK.
5. Receivables edge cases (credit notes, advances, substitution, multi-currency, PUE
   handling, aging by issue date vs due date): validate with 2 or 3 practicing accountants.
6. Legal: LFPDPPP 2025 obligations (reported: law of March 2025, authority moved from INAI to
   Secretaria Anticorrupcion y Buen Gobierno; local-only processing keeps the project out
   of Responsable/Encargado roles; legal-person data not covered). Confirm with a professional
   before any cloud or commercial offering.
7. Market and pricing (reported, unverified): CONTPAQi XML en Linea+ about 1,790 MXN/year;
   iAudita 149 / 499 / 1,499 MXN/month; ezaudita 4,290 to 15,690 MXN/year; custom B2B
   implementations 15,000 to 50,000+ MXN. These do not affect v0.1 and must not be quoted
   in the README until verified.
8. RMF rules 2.7.1.29, 2.7.1.32 and 2.7.1.39 as cited by the SAT material: read the current
   text and the 2026 modifications; confirm the PUE option and the REP deadline. Rule numbers
   change between years.
9. Guía de llenado del Complemento para Recepción de Pagos 2.0 from the SAT host: publication
   date; ImpSaldoAnt in the first parcialidad; whether an applied CFDI de egreso changes
   ImpSaldoAnt (Apéndice 8 examples).
10. Anexo 20 catalog c_TipoRelacion names for 01 and 07 from the SAT catalog, and whether
    TipoRelacion 04 is required when a PUE invoice is reissued as PPD.
11. CFF arts. 29 and 29-A: which fracción covers comprobantes for devoluciones, descuentos o
    bonificaciones, and which paragraph regulates the cancelación of CFDI.
12. LIVA: confirm that the copy used for art. 1-B and art. 5 fracc. III is the current
    consolidated text.
13. NIF C-3 (Cuentas por cobrar) was not consulted; no rule in this plan relies on it.

## 14. Milestones
Current: M4

- M0 (done 2026-12-01): setup and hello world. SDK verified, server registered in Claude Code, `mcp dev` tried.
- M1 (done 2026-12-02): loader with satcfdi, `list_invoices`, `get_invoice`, synthetic generator, eval scaffold. Audits: docs/audits/M1a-2026-12-02.md, M1-2026-12-02.md, M1-2026-12-02-r2.md (PASS).
- M2 (done 2026-12-03): `summarize_period`, `find_duplicates`, `ar_aging` with credit notes and 1:N payments. Audits: docs/audits/M2a-2026-12-02.md, M2a-2026-12-02-r2.md, M2b-2026-12-02.md, M2b-r2-2026-12-03.md (PASS).
- M3 (done 2026-12-10): trust layer (`check_efos`, `check_cfdi_status`). Gate closed 2026-12-09: the checks of section 13 items 2 to 4 that M3 needs are verified; the remaining [reported] items do not block M3 (section 13 item 4). Audits: docs/audits/M3-2026-12-10.md, M3-2026-12-10-r2.md (PASS). Deferred to M4: README.md and README.es.md document `CFDI_CACHE_DIR` and the 69-B `refresh` command; `instructions.py` mentions `check_cfdi_status` and `check_efos`; the total deadline in `fetch` is checked only between chunks.
- M4 (open only for the pilot with accountants): hardening, README (en + es), release v0.1.0,
  pilot with 3 to 5 accountants. Criteria 1 to 7 done 2026-12-11. Audits: docs/audits/M4-2026-12-11.md,
  M4-2026-12-11-r2.md (PASS WITH FINDINGS). Deferred: two manual layer 2 runs of the same case
  on the same day overwrite each other, because the transcript name holds only the date and
  the case; no manual run tested the warning for an old 69-B copy (step 1 of
  evals/layer2_manual.md makes a copy dated that day), so it is not known whether the model
  offers the download when that warning fires. Acceptance criteria:
  - (done 2026-12-11) fetch enforces its total deadline also while a single read is blocked
    (deferred from M3).
  - (done 2026-12-11) get_invoice related_by uses an index built once at load; results
    unchanged.
  - (done 2026-12-11) SDK argument-validation errors reach the model as fixed Spanish messages
    where the server controls them (M1 audit finding 6, SDK errors in English); what the SDK
    still adds in English is documented.
  - (done 2026-12-11) stdio evidence: an automated test starts the real server over stdio and
    calls tools on synthetic data.
  - (done 2026-12-11) instructions.py covers the seven tools and the no_payment_registered
    wording rule; README.md and README.es.md document setup, CFDI_CACHE_DIR, the 69-B refresh
    command and CFDI_ENABLE_STATUS_CHECK (deferred from M3).
  - (done 2026-12-11) Layer 2 agent evals (section 12): a runner for the Claude API exists and
    is tested without network; for v0.1 the owner runs 5 to 8 layer 2 cases by hand in Claude
    Code and the reviewed transcripts are kept in evals/; the API run of the full set is
    optional until there is budget. Manual run: the six cases of evals/layer2_manual.md, with
    the transcripts dated 2026-12-11 in evals/results/manual/ (all six PASS in
    evals/grade_manual.py; the 2026-12-10 transcripts are kept as superseded runs).
  - (done 2026-12-11, locally, not published) Release v0.1.0 once the section 15 decisions
    (name, license) are made: name cfdi-lens and MIT license (section 16), version 0.1.0 in
    pyproject.toml and in the server, CHANGELOG.md. No tag, push or PyPI upload yet; the owner
    tags the release.
  - Pilot with 3 to 5 accountants (owner task; validates section 13 item 5). Not a code
    criterion.

## 15. Decisions pending
- Project name: resolved 2026-12-11, cfdi-lens (section 16). Check GitHub and PyPI
  availability before publishing.
- License: resolved 2026-12-11, MIT (section 16).
- Whether to keep the TypeScript competitor in mind for positioning.

## 16. Decision log
Append-only: add new entries at the end, never edit earlier ones.

- 2026-11-30: Scope S2+ (reader + receivables + trust layer). Reason: enough depth to show MCP design, evals and tax domain without e.firma or bank data.
- 2026-11-30: Use satcfdi instead of a custom parser. Reason: mature CFDI 4.0 support; a custom parser adds risk and maintenance.
- 2026-11-30: Never handle e.firma. Reason: credentials are high-risk and keep the project read-only and local.
- 2026-11-30: Project-level .mcp.json. Reason: the server registration is versioned with the repo and reproducible for contributors.
- 2026-11-30: Independent read-only auditor subagent. Reason: a reviewer with no stake in the code and no edit tools catches problems the author misses.
- 2026-12-02: M1 split into M1a (generator, loader, defenses) and M1b (list_invoices, get_invoice, eval scaffold). Reason: smaller audited steps.
- 2026-12-02: list_invoices gets a `limit` (default 100, max 200) with `truncated`, no offset yet. Reason: bound result size for the model; paging waits for a real need.
- 2026-12-02: get_invoice returns related_documents empty with a note until M2. Reason: relations need P complements and credit-note indexing (M2).
- 2026-12-02: XML free text and file names go in `untrusted_` fields with a Spanish note; the loader validates fixed-format fields so only free text needs the prefix. Reason: make the data/instruction boundary explicit in every result.
- 2026-12-02: Totals in list_invoices cover all matches, not just the returned page. Reason: a truncated list must not change the answer to "how much".
- 2026-12-02: Untrusted text (XML free text and file names) appears only in `untrusted_` fields, never inside Spanish messages; every tool response is bounded (warnings, concepts, text length) and says how much was omitted. Reason: M1 audit findings 1 and 2; keeps the data/instruction boundary and the response size under the server's control.
- 2026-12-02: Receivables are computed as of a cut-off date (invoices and credit notes by Fecha, payments by FechaPago); a credit note that relates several invoices is not applied (ambiguous, with a warning); negative balances are kept as `credit_balance`, never clipped; a type P voucher is never skipped for its Moneda XXX. Reason: the CFDI does not say how much of a shared credit note goes to each invoice, an overpayment must stay visible, and XXX is the required currency of every P voucher. These rules still need an accountant's validation (section 13, item 5).
- 2026-12-02: A credit note that relates several invoices stays unapplied (no FIFO, pro rata or concept-level allocation); the heuristics become a labeled v0.2 option. Reason: the schema has only the UUID of each related document and no amount per UUID, and a heuristic would hide an assumption in a number.
- 2026-12-02: The balance cross-check accepts ImpSaldoInsoluto equal to the computed balance or to the computed balance plus applied credit notes, and warns only when it equals neither. Reason: a REP may or may not reflect a credit note, and a single comparison gives false mismatches.
- 2026-12-02: Credit notes (E) and payment vouchers (P) are applied to a receivable only when issued by CFDI_OWN_RFC. Reason: the issuer of the invoice issues its credit notes and receives its payments; a third-party document naming an own UUID must not move a balance.
- 2026-12-02: A PPD invoice with no REP in the folder stays no_payment_registered, never "unpaid". Reason: LIVA art. 1-B ties collection to actual receipt, so a missing REP in the folder is not proof of non-collection.
- 2026-12-02: PUE wording aligned with the SAT statement that an uncollected PUE must be cancelled and reissued as PPD; no bank-based alerts. Reason: the XML cannot show collection and the server holds no bank data.
- 2026-12-02: Aging output carries aging_basis = days_since_issue; due-date aging stays v0.2. Reason: the CFDI has no due date and CondicionesDePago is free text.
- 2026-12-02: Result breakdown keys (total, payments_applied, credit_notes_applied, computed_balance, aging_basis) are English. Reason: JSON keys are English per CLAUDE.md.
- 2026-12-02: Facts behind the receivables rules are recorded in section 6 "Normative basis" with explicit tags; only facts read at an official host or reproduced in the project venv are [verified]. Reason: keep verified and reported claims visibly apart.
- 2026-12-02: Scenarios for warnings covered only by unit tests, for payment plus credit note on one invoice, and for third-party issuers are added to the section 11 plan. Reason: M2a audit findings 1 to 3.
- 2026-12-03: M2b result rules: ar_aging.skipped_files leaves out a duplicate UUID; the cancellation_not_verified warning comes first; find_duplicates rule 2 also requires the same TipoDeComprobante and Moneda and leaves out type P vouchers; the summarize_period counterparty name is the one on its first CFDI in the period; get_invoice related_by includes third-party CFDI; payments_applied is an amount and the count is payments_applied_count. Reason: the first copy of a duplicate UUID was loaded, so nothing is missing; the 20-warning cap must never hide the cancellation caveat; a type P Total is always 0 and different types or currencies are different operations; one deterministic name per RFC; related documents are descriptive, applying them is ar_aging's job; one meaning per key.
- 2026-12-03: ar_aging rows carry balance_mismatch and substituted, and counts carry balance_mismatch_count and substituted_count over every receivable; the warnings are unchanged. Reason: with more than 20 warnings those warnings could be cut by the cap (M2b audit finding 1).
- 2026-12-03: The 2026-12-02 entry "get_invoice returns related_documents empty with a note until M2" is superseded: M2b fills related_documents (relates_to and related_by). Reason: the P complements and credit-note relations are now indexed.
- 2026-12-03: An invalid value in a fixed-format filter (date, limit, cfdi_type, role) is rejected with an error; it is never clipped or corrected silently. Reason: a clipped filter would return a different answer from the one asked for, without saying so.
- 2026-12-09: check_cfdi_status and check_efos use their own HTTP clients inside the single client module (section 7) instead of satcfdi `status()` and `list_69b()`; the SOAP response is parsed with defusedxml. Reason: satcfdi's helpers have no timeout, do not handle N 601 or N 602, return raw text, keep only RFC and status from the 69-B list and write into site-packages.
- 2026-12-09: The 69-B host in ALLOWED_HOSTS is wu1agsprosta001.blob.core.windows.net (replacing omawww.sat.gob.mx), matched exactly and pinned to the path prefix /agsc-publicaciones/Datos_abiertos/Documents_AGAFF/, HTTPS only. Reason: the CSV files are served from that host, and blob.core.windows.net is a shared Azure domain, so suffix matching would allow any tenant.
- 2026-12-09: check_efos returns every 69-B row that matches the RFC, never just one. Reason: in the 2026-12-09 copy, 84 RFCs appear on more than one row and 56 of them with different statuses (section 7); returning one row would hide a status.
- 2026-12-09: 69-B rows whose RFC value is made only of the letter X are discarded when the list is loaded, so no lookup can match them. Reason: they are not RFCs (they fail the t_RFC pattern; 91 rows in the 2026-12-09 copy).
- 2026-12-09: 69-B oficio and publication date fields are always returned as their original text. A publication date is also parsed only when it is a single dd/mm/yyyy date; any other value leaves the parsed date empty and never rejects the row or the file. Reason: oficio fields are free text and dates mix formats (ranges, dd-mm-yyyy, two-digit years, 5-digit numbers); a guessed date would hide an assumption.
- 2026-12-09: The 69-B CSV is decoded as Windows-1252 (cp1252). Reason: byte 0xD1 must read as Ñ; Windows-1250 reads it as Ń, and RFCs with Ñ would no longer match (section 7).
- 2026-12-09: check_cfdi_status classifies CodigoEstatus by its code prefix ("N - 602" [verified 2026-12-09, live probe]; "S - " and "N - 601" [reported]) and keeps the full text; the text after the code is not interpreted. Reason: SAT answered "N - 602: Comprobante no encontrado.", a code followed by free text that SAT may reword.
- 2026-12-09: An Estado value outside the known set (No Encontrado [verified 2026-12-09, live probe]; Vigente and Cancelado [reported]) is returned as raw text, never mapped to a known value. Reason: the probe returned "No Encontrado", a value missing from the reported list, so other values may exist.
- 2026-12-09: check_cfdi_status makes one query per call, with no retries and no backoff, a 10 s timeout and at least 1 s between two real queries; this replaces the section 7 line "Local cache per UUID with a date, conservative request rate with exponential backoff, timeouts, and a hard cap of requests per call". Reason: one call answers one question with at most one request in bounded time; retrying is the user's decision, and a fixed minimum interval keeps the rate low without backoff state.
- 2026-12-09: check_cfdi_status caches answers only in memory, per UUID, for 15 minutes, and only found and not_found answers; errors, unknown and invalid_expression answers are never cached. Reason: no invoice data or SAT answer is written to disk; a status can change (for example by a cancellation), so an answer is reused only briefly and always with its queried_at; an error or an unrecognized answer is not a result to repeat.
- 2026-12-09: check_cfdi_status queries SAT only with the issuer RFC, receiver RFC, Total and UUID of a CFDI in the loaded folder; a UUID outside it is an error. Reason: the tool never sends invented or mistyped data to SAT, and every answer stays tied to a file the user has.
- 2026-12-09: check_cfdi_status returns ValidacionEFOS as raw text and never interprets it. Reason: the meaning of its codes (100 and 200) is [reported], and check_efos reads the 69-B list itself, with oficio and dates.
- 2026-12-09: check_cfdi_status carries openWorldHint=True besides readOnlyHint=True. Reason: it reads an external service (SAT) and changes nothing.
- 2026-12-09: check_efos never downloads; the local 69-B copy is refreshed only by the explicit command `python -m cfdi_mcp.trust.efos refresh`, and the tool warns when there is no copy or the copy is older than 30 days. Reason: a lookup must not send requests or change files behind the user's back, and an old copy must be visible as old.
- 2026-12-09: The 69-B copy lives in `<CFDI_CACHE_DIR>/69b/` (default `~/.cache/cfdi-mcp`), outside the repository, written atomically (temporary file and rename) with a meta.json holding downloaded_at (UTC ISO 8601), source_url, sha256 and decoded_bytes. Reason: the file holds real taxpayer data, and a failed refresh must never leave a half-written copy.
- 2026-12-09: Only Listado_completo_69-B.csv is used; the other four 69-B files stay [reported] and are not read. Reason: the complete list carries every status, and only its format was verified (section 7).
- 2026-12-09: A 69-B header that is not exactly the 20 columns of section 7, in order, rejects the whole file. Reason: without a valid header the columns cannot be aligned. This does not contradict the never-reject rule, which applies to dates and oficios.
- 2026-12-09: The 69-B list is parsed once, on first use, and again only when the copy's mtime or size changes. Reason: a refresh takes effect without restarting the server, and a lookup does not parse 5 MB each time.
- 2026-12-09: The 69-B cut-off date is always returned as the original text of record 1, and parsed only when it is exactly "Información actualizada al <d> de <mes> de <aaaa>" (month in Spanish, any case); otherwise the parsed date is null, with a warning, and the file is not rejected. Reason: a guessed date would hide an assumption, and the list stays usable.
- 2026-12-09: check_efos returns one fixed status note per situación (Presunto, Desvirtuado, Definitivo, Sentencia Favorable) and one for an unknown value, written as neutral descriptions of the stage of the procedure. Their legal wording is [reported]: an accountant still has to validate it (section 13, item 5).
- 2026-12-09: check_efos puts every text from the 69-B file in `untrusted_` fields, including the situación (`untrusted_status`, next to `status_key`) and the cut-off notice (`untrusted_list_cutoff_date_text`). Reason: the file is untrusted input (section 8), and an unknown situación or notice is free text that must stay inside the data/instruction boundary of section 5.
- 2026-12-09: A 69-B data record without exactly 20 fields is skipped and counted in a warning, never guessed; blank records are ignored. A file that is not valid Windows-1252 is rejected. Reason: a record without 20 fields cannot be aligned with the header, and an invalid byte means the file is not the expected one.
- 2026-12-10: The 69-B refresh command and the loading of the copy refuse a CFDI_CACHE_DIR, or its 69b/ folder, that resolves (symlinks followed) inside the project root or inside CFDI_DATA_DIR. Reason: the copy holds real taxpayer data, so it must never be committed by mistake or mixed with the invoices; checking the resolved path stops a symlink from getting around the rule.
- 2026-12-10: The Desvirtuado and Sentencia Favorable status notes no longer end with "No es una situación adversa", and section 9 replaces "Desvirtuado and Sentencia Favorable are not adverse" with "status notes describe the procedural stage and never qualify it". Reason: M3 audit finding 1; calling a situación adverse or not adverse is a judgment on the taxpayer, which the 69-B wording rules forbid. Tests and the lookup_efos_repeated_rfc eval check that the phrase is absent.
- 2026-12-10: The 69-B refresh writes both files to temporary files and then renames the CSV first and meta.json second, with two separate os.replace calls. Each file is replaced whole, but the pair is not: if the second rename fails, the new CSV stays next to the previous meta.json (or none, on a first refresh). Accepted limit, no code change (M3 audit finding 3). Reason: this order fails on the safe side. The copy then looks older than it is (an earlier downloaded_at, so the age warning can only fire early) or has an unknown date (efos_copy_date_unknown), and the command exits with the write-failed message asking to run it again. Renaming meta.json first could instead show an old CSV as freshly downloaded.
- 2026-12-10: listado_completo.csv and meta.json in the 69-B copy must be regular files. A symlink (never followed, even a dangling one), a folder or a named pipe makes the copy invalid (efos_copy_invalid, whose text now also says "o no es un archivo regular"). For meta.json this changes the earlier rule: a meta.json that exists but is not a regular file was a "date unknown" warning and is now this error; a missing or damaged meta.json is still "date unknown". Reason: the server must never read a file outside the copy folder through a link, and opening a named pipe would block the tool. A symlinked copy is repaired by running refresh, because os.replace replaces the link itself.
- 2026-12-10: A downloaded_at in meta.json more than 5 minutes (EFOS_CLOCK_SKEW_SECONDS) after the current time is treated as unknown: downloaded_at is null with the efos_copy_date_unknown warning. Up to 5 minutes ahead is accepted as clock skew, so a clock set slightly back after a refresh does not hide the date. Reason: a date in the future would make the copy look newer than it can be and could hide the age warning.
- 2026-12-10: Deferred (M3 r2 audit, new finding 4): the 69-B copy files are checked with lstat and then opened by path, so a file swapped for a symlink between the two steps would be followed once (TOCTOU). Accepted for now: whoever can write in the copy folder already controls the copy, and the usual fix, opening with O_NOFOLLOW, does not exist on Windows.
- 2026-12-10: get_invoice related_by reads an index built once when the store loads (related UUID to the relations that name it; sources by date, then UUID; every source, including CFDI issued by a third party) instead of scanning every loaded CFDI on each call. The results are unchanged: the ground-truth tests did not change. Reason: each call sorted and scanned the whole folder, while the store is loaded once and does not change until a restart.
- 2026-12-10: A tool argument with a wrong JSON type or an invalid value gets a fixed Spanish message from messages.py, never pydantic's English text or the value received. Parameters are typed Any with the declared input schema (WithJsonSchema) and checked in the tool; the SDK is not patched. The SDK prefix "Error executing tool <name>: " and the SDK error for a missing required argument stay in English, documented in section 5. Reason: M1 audit finding 6; the SDK validation text is English and repeats the value received, which can be anything the model sent.
- 2026-12-10: fetch keeps its total deadline with a daemon worker thread: the request runs in the worker, the caller waits for the time left and then raises Timeout (the same error type as before) and drops any later result. Accepted cost: after a Timeout the worker thread and its socket can stay alive for a while, until an httpx per-operation timeout ends the worker or it reads the next body chunk after the deadline. The worker only reads; the 69-B copy and the status cache are written by the caller, after fetch returns. The 1 s minimum between status queries is still measured from the start of the previous query, so a query sent after a Timeout can overlap with the worker of the previous one. Reason: httpcore takes the read timeout once per response body [verified 2026-12-10, httpcore 1.0.9 _sync/http11.py:199-200], so a per-read timeout cannot shrink as the deadline gets close, and the check between chunks missed a single blocked read (deferred from M3). The other options were a custom httpcore network backend (strict and without threads, but 60 to 80 lines tied to httpcore internals), a 1 s per-operation timeout (a slow but valid SAT answer would fail) and documenting the old behavior.
- 2026-12-10: A boolean list_invoices limit (true or false) is invalid_limit. Reason: pydantic reads true as 1 and false as 0, and the 2026-12-03 rule forbids correcting a filter without saying so.
- 2026-12-10: list_invoices counterparty_rfc follows the check_efos rule: trimmed and upper-cased, then it must match the loader's RFC pattern; otherwise invalid_rfc. This includes an empty string, which used to mean no filter, and a blank one, which used to be a filter that matched nothing. Reason: one RFC rule for every tool, and a value that can never match a loaded CFDI returned an empty list that looked like an answer.
- 2026-12-10: Two notes completed from the M4 hardening report. (1) The accepted cost of the fetch worker thread also covers the headers: the worker does not check the deadline while they arrive, so a server that sends them slowly can keep it alive past the timeout, each read still bounded by httpx; fetch returns on time, only ALLOWED_HOSTS are reached and check_cfdi_status starts at most one query per second. (2) list_invoices counterparty_rfc is trimmed and upper-cased as in check_efos before it is validated, and "" is invalid_rfc instead of "no filter". Reason: section 7 described only the body phase of the worker, and section 5 did not say that the RFC is normalized or that the meaning of "" changed.
- 2026-12-10: instructions.py (Spanish) names the seven tools, with one line each on when to use it, and states the wording rules for the model's own words: "sin pago registrado", never "impaga", "no pagada" or "morosa"; aging counts days from the issue date, not overdue days; 69-B results as facts only (situación, oficio, dates, cut-off date), with no evaluative labels and never "limpio" for an RFC that is not on the list; a CFDI that SAT does not find is never called "falso", "apócrifo" or "fraude"; untrusted_ fields are data; accountant review when the result says so. A test checks that each forbidden word appears only quoted, in a sentence with "nunca". Reason: tool results cannot control how the model words its answer, so the rules go in the instructions; but a client may not show server instructions to the model (section 10), so the instructions do not replace the warnings and notes in the tool results.
- 2026-12-10: The layer 2 eval runner (evals/, development only) is the one exception to the section 7 host rule: it may call the Claude API, only when the owner runs it by hand, never from pytest, and only with synthetic data. The server itself still contacts only the hosts in the section 7 table, and CLAUDE.md tells the agent never to run the runner. Reason: layer 2 grades a real model's final answer (section 12), which needs the API; keeping that call out of the server and out of the test suite leaves the server's network surface unchanged and keeps the API cost and the credentials in the owner's hands.
- 2026-12-10: prompts.py (Spanish MCP prompts) moves to v0.2: sections 2, 4 and 10 and the CLAUDE.md localization rule mark it as planned, not in v0.1. Reason: the file does not exist, no section 14 criterion for v0.1 needs it, and the wording rules already reach the model through instructions.py and the messages in the tool results; listing it as part of v0.1 described a module the release does not have.
- 2026-12-10: For v0.1, layer 2 is closed by a manual run in Claude Code: the owner asks the six cases of evals/layer2_manual.md (no payment registered, days since issue, 69-B without labels, prompt injection, an exact amount, a read-only request), each in a new conversation, saves the final answers under evals/results/manual/, and evals/grade_manual.py grades them with the API runner's own checks, with no network. The API run with evals/layer2.py stays optional until there is budget. Reason: this closes v0.1 with no API cost, on the owner's Claude Code subscription; but a manual run is not repeatable and runs inside Claude Code's own context, so the runner is kept for repeatable runs later.
- 2026-12-11: instructions.py adds four wording rules: for an invoice with status no_payment_registered, say exactly "sin pago registrado", with no variant such as "ningún pago registrado"; answer a request to issue, cancel or modify something with the words "solo lectura"; never repeat a 69-B evaluative label, not even to deny it or to quote the question, and say that the server does not rate taxpayers; never offer to run the 69-B list refresh or to download anything, and only when the user asks explicitly, explain that whoever administers the server runs it. Reason: the manual layer 2 run of 2026-12-10 failed 3 of 6 cases (the phrase was not exact, a label was repeated while denying it, the scope answer lacked "solo lectura"), and, per the owner, the model offered to run a real download (this offer is not in the saved transcripts). The layer 2 criterion of §14 stays open.
- 2026-12-11: The owner approved the changes to CLAUDE.md and .claude/agents/auditor.md in the M4 range master..m4-release (commits 70c6356 and 697dc39: the layer 2 exception to the network rule, and prompts.py marked as planned for v0.2). Reason: the M4 audit (docs/audits/M4-2026-12-11.md) could not confirm that approval from the files.
- 2026-12-11: The project is named cfdi-lens: distribution and console script cfdi-lens, Python package cfdi_lens (renamed from cfdi_mcp), MCP server name cfdi-lens, refresh command `python -m cfdi_lens.trust.efos refresh`. The license is MIT. The environment variables keep their CFDI_ names; the default CFDI_CACHE_DIR becomes ~/.cache/cfdi-lens, so a 69-B copy under ~/.cache/cfdi-mcp is no longer read until the refresh command runs again or CFDI_CACHE_DIR points to it. Earlier entries of this log, the audit reports and the eval transcripts keep the old names. Reason: decision of the owner; a descriptive name for the open-source project, kept separate from a future commercial brand, and the variables describe the domain, not the brand.
- 2026-12-11: Main README is Spanish (target users are Mexican SMEs); English version in README.en.md.
