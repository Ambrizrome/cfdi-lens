"""Response size limits for every tool, in one place (configurable in a later milestone).

Every tool response is bounded: lists, warnings and free-text lengths are capped, and the
response says how many items were left out (PLAN.md section 8).
"""

DEFAULT_INVOICE_LIMIT = 100  # list_invoices default page size
MAX_INVOICE_LIMIT = 200  # list_invoices maximum page size
MAX_WARNINGS_PER_RESPONSE = 20
MAX_UNTRUSTED_TEXT_CHARS = 500  # per free-text field copied from the XML or a file name
MAX_CONCEPTS_PER_INVOICE = 100  # get_invoice
MAX_AGING_ROWS = 200  # ar_aging invoice rows; totals and bands still cover every invoice
MAX_ORPHAN_PAYMENTS = 50  # ar_aging payments to a UUID with no file
MAX_AMBIGUOUS_CREDIT_NOTES = 50  # ar_aging credit notes not applied for relating several
MAX_SKIPPED_FILES = 20  # files the loader did not load, listed next to a computed result
MAX_SUMMARY_ROWS = 100  # summarize_period, per list (by month, by counterparty, totals)
MAX_DUPLICATE_GROUPS = 50  # find_duplicates, per rule
MAX_DUPLICATE_GROUP_MEMBERS = 20  # find_duplicates, files or UUIDs listed per group
MAX_RELATED_DOCUMENTS = 50  # get_invoice, per list (relates_to, related_by)

# check_cfdi_status: SAT status service (PLAN.md sections 7 and 8).
STATUS_RESPONSE_MAX_BYTES = 64 * 1024  # decoded (after gzip) SOAP response size cap
STATUS_TIMEOUT_SECONDS = 10  # per request, no retries
STATUS_MIN_INTERVAL_SECONDS = 1  # minimum time between two real queries to SAT
STATUS_CACHE_TTL_SECONDS = 900  # in-memory cache per UUID, found and not_found answers only

# check_efos: local copy of the 69-B list (PLAN.md sections 7 and 8).
EFOS_CSV_MAX_DECODED_BYTES = 25_000_000  # list size cap in decoded bytes (2026-12-09: 4,903,313)
EFOS_MAX_MATCHES = 20  # check_efos rows per RFC; matches_total counts every row
EFOS_COPY_MAX_AGE_DAYS = 30  # an older local copy gets the efos_copy_old warning
EFOS_CLOCK_SKEW_SECONDS = 300  # a downloaded_at at most this far in the future is still accepted
EFOS_DOWNLOAD_TIMEOUT_SECONDS = 120  # refresh command: one request, total deadline, no retries
