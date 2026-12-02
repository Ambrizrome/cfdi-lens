"""Response size limits for every tool, in one place (configurable in a later milestone).

Every tool response is bounded: lists, warnings and free-text lengths are capped, and the
response says how many items were left out (PLAN.md section 8).
"""

DEFAULT_INVOICE_LIMIT = 100  # list_invoices default page size
MAX_INVOICE_LIMIT = 200  # list_invoices maximum page size
MAX_WARNINGS_PER_RESPONSE = 20
MAX_UNTRUSTED_TEXT_CHARS = 500  # per free-text field copied from the XML or a file name
MAX_CONCEPTS_PER_INVOICE = 100  # get_invoice
