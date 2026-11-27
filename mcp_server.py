"""MCP server exposing the AP tools, so Claude Code (or any MCP client) can
work the inbox interactively with the same controls as the batch agent.

Register with Claude Code:
    claude mcp add ap-agent -- python /absolute/path/to/mcp_server.py
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from ap_agent.audit import AuditLog
from ap_agent.pipeline import Session
from ap_agent.report import write_reports
from ap_agent.tools import make_handlers

server = MCPServer(
    name="ap-agent",
    instructions=("Accounts payable tools for a multi-entity group. Extract invoices, run controls, "
                  "investigate, then finalize each invoice. Decisions are rule-based and cannot be "
                  "overridden. Nothing here posts entries or pays invoices."),
)
session = Session(audit=AuditLog(actor="mcp"))
h = make_handlers(session)


@server.tool()
def list_inbox() -> list[str]:
    """List invoice PDFs in the inbox that have not been decided in this session."""
    return h["list_inbox"]()


@server.tool()
def extract_invoice(file: str) -> dict:
    """Extract structured data from one invoice PDF."""
    return h["extract_invoice"](file)


@server.tool()
def run_checks(file: str) -> list[dict]:
    """Run entity/vendor match, 2-way and 3-way PO match, duplicate and VAT checks."""
    return h["run_checks"](file)


@server.tool()
def get_vendor_history(vendor_id: str) -> list[dict]:
    """Previously booked invoices for a vendor."""
    return h["get_vendor_history"](vendor_id)


@server.tool()
def get_purchase_order(po_number: str) -> dict:
    """PO lines and goods receipts for a PO number."""
    return h["get_purchase_order"](po_number)


@server.tool()
def finalize_invoice(file: str, summary: str, escalate_reason: str = "") -> dict:
    """Record the rule-based decision for an invoice with an approver-facing summary."""
    return h["finalize_invoice"](file, summary, escalate_reason)


@server.tool()
def write_run_report() -> dict:
    """Write the exceptions report and payment proposal for invoices finalized so far."""
    paths = write_reports(list(session.outcomes.values()))
    return {k: str(v) for k, v in paths.items()}


if __name__ == "__main__":
    server.run("stdio")
