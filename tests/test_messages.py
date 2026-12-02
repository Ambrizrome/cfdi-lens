"""Spanish messages take only values the server chose or validated, never XML or file text."""

from string import Formatter

from cfdi_mcp.messages import LOAD_MESSAGES, TOOL_MESSAGES

# date_from/date_to are echoed only after passing the YYYY-MM-DD check; uuid only after the
# UUID pattern check; the rest are numbers or parameter names set by the server.
ALLOWED_TOOL_FIELDS = {
    "name",
    "date_from",
    "date_to",
    "max_limit",
    "count",
    "total_matches",
    "uuid",
    "max_chars",
    "omitted",
}


def fields(template: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(template) if name}


def test_load_messages_have_no_file_or_text_placeholders():
    for code, template in LOAD_MESSAGES.items():
        assert fields(template) <= {"max_bytes", "max_files"}, code


def test_tool_messages_only_take_validated_values():
    for code, template in TOOL_MESSAGES.items():
        assert fields(template) <= ALLOWED_TOOL_FIELDS, code
