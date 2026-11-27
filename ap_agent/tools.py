"""Tool definitions shared by the Claude agent and the MCP server.

Tools take a file name, not invoice data, so the model never feeds numbers
back into the checks: everything is recomputed from the stored extraction.
None of these tools can post to the ledger or release a payment.
"""
from __future__ import annotations

import json
from typing import Any, Callable

from . import data
from .pipeline import Session

TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "list_inbox",
        "description": "List invoice PDFs in the inbox that have not been decided in this run.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "extract_invoice",
        "description": "Extract structured data (supplier, buyer, numbers, lines, VAT) from one invoice PDF.",
        "input_schema": {"type": "object", "properties": {"file": {"type": "string"}}, "required": ["file"]},
    },
    {
        "name": "run_checks",
        "description": ("Run all controls on an extracted invoice: entity and vendor match, 2-way and 3-way PO "
                        "match, duplicate detection, VAT ID format, VAT arithmetic and VAT treatment. "
                        "Returns PASS/WARN/FAIL per check."),
        "input_schema": {"type": "object", "properties": {"file": {"type": "string"}}, "required": ["file"]},
    },
    {
        "name": "get_vendor_history",
        "description": "Previously booked invoices for a vendor ID. Use to judge duplicates or unusual amounts.",
        "input_schema": {"type": "object", "properties": {"vendor_id": {"type": "string"}}, "required": ["vendor_id"]},
    },
    {
        "name": "get_purchase_order",
        "description": "PO lines and goods receipts for a PO number.",
        "input_schema": {"type": "object", "properties": {"po_number": {"type": "string"}}, "required": ["po_number"]},
    },
    {
        "name": "finalize_invoice",
        "description": ("Record the outcome for one invoice. The decision (READY_FOR_APPROVAL / NEEDS_REVIEW / "
                        "ON_HOLD) and the approver are set by the rules, not by you. Write a summary for the "
                        "approver: what is wrong, what action is needed, and who should take it. You may set "
                        "escalate_reason to send a clean invoice to human review if something looks off that "
                        "the checks did not catch. You cannot clear a failed check."),
        "input_schema": {
            "type": "object",
            "properties": {
                "file": {"type": "string"},
                "summary": {"type": "string"},
                "escalate_reason": {"type": "string"},
            },
            "required": ["file", "summary"],
        },
    },
]


def make_handlers(session: Session) -> dict[str, Callable[..., Any]]:
    def list_inbox():
        return session.list_inbox()

    def extract_invoice(file: str):
        return session.extract(file).model_dump()

    def run_checks(file: str):
        return [c.model_dump(mode="json") for c in session.run_checks(file)]

    def get_vendor_history(vendor_id: str):
        return [h for h in data.invoice_history() + session.batch if h["vendor_id"] == vendor_id]

    def get_purchase_order(po_number: str):
        return {
            "lines": [l for l in data.po_lines() if l["po_number"] == po_number],
            "receipts": [r for r in data.receipts() if r["po_number"] == po_number],
        }

    def finalize_invoice(file: str, summary: str, escalate_reason: str = ""):
        o = session.finalize(file, summary=summary, escalate_reason=escalate_reason)
        return {"file": file, "decision": o.decision.value, "approver": o.approver}

    return {
        "list_inbox": list_inbox,
        "extract_invoice": extract_invoice,
        "run_checks": run_checks,
        "get_vendor_history": get_vendor_history,
        "get_purchase_order": get_purchase_order,
        "finalize_invoice": finalize_invoice,
    }


def call_tool(handlers: dict, name: str, args: dict) -> tuple[str, bool]:
    """Run a tool and return (json_result, is_error)."""
    if name not in handlers:
        return json.dumps({"error": f"unknown tool {name}"}), True
    try:
        return json.dumps(handlers[name](**args), default=str), False
    except Exception as e:  # report to the model instead of crashing the run
        return json.dumps({"error": f"{type(e).__name__}: {e}"}), True
