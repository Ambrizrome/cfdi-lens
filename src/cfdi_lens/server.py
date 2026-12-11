"""MCP server instance, tool registration and entry point."""

from importlib import metadata

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from cfdi_lens.instructions import INSTRUCTIONS
from cfdi_lens.tools.ar_aging import ar_aging
from cfdi_lens.tools.check_cfdi_status import check_cfdi_status
from cfdi_lens.tools.check_efos import check_efos
from cfdi_lens.tools.find_duplicates import find_duplicates
from cfdi_lens.tools.get_invoice import get_invoice
from cfdi_lens.tools.list_invoices import list_invoices
from cfdi_lens.tools.summarize_period import summarize_period

# The version has one source: pyproject.toml, read from the installed package metadata.
mcp = MCPServer("cfdi-lens", instructions=INSTRUCTIONS, version=metadata.version("cfdi-lens"))

READ_ONLY = ToolAnnotations(readOnlyHint=True)
# Reads an external service (SAT): still read-only, but it reaches outside the local folder.
READ_ONLY_OPEN_WORLD = ToolAnnotations(readOnlyHint=True, openWorldHint=True)

mcp.tool(annotations=READ_ONLY)(list_invoices)
mcp.tool(annotations=READ_ONLY)(get_invoice)
mcp.tool(annotations=READ_ONLY)(ar_aging)
mcp.tool(annotations=READ_ONLY)(summarize_period)
mcp.tool(annotations=READ_ONLY)(find_duplicates)
mcp.tool(annotations=READ_ONLY)(check_efos)
mcp.tool(annotations=READ_ONLY_OPEN_WORLD)(check_cfdi_status)


def main() -> None:
    """Run the server over stdio."""
    mcp.run("stdio")


if __name__ == "__main__":
    main()
