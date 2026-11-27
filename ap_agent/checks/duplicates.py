"""Duplicate detection against the ledger and the current batch."""
from __future__ import annotations

from datetime import date

from .. import config, data
from ..models import CheckResult, Invoice, Status


def normalize_number(number: str) -> str:
    """'POS 2026/0950' and 'POS-2026-0950' both become 'POS20260950'."""
    return "".join(ch for ch in number.upper() if ch.isalnum())


def check_duplicate(inv: Invoice, vendor_id: str | None, batch: list[dict] | None = None) -> CheckResult:
    if not vendor_id:
        return CheckResult(check="duplicate", status=Status.WARN,
                           message="Vendor unknown, duplicate check limited to invoice number", details={})

    pool = data.invoice_history() + (batch or [])
    num = normalize_number(inv.invoice_number)
    inv_date = date.fromisoformat(inv.invoice_date)

    for h in pool:
        if h["vendor_id"] != vendor_id:
            continue
        if normalize_number(h["invoice_number"]) == num:
            return CheckResult(check="duplicate", status=Status.FAIL,
                               message=f"Same vendor and invoice number as booked {h['invoice_number']} ({h['invoice_date']})",
                               details={"matched": h})
    for h in pool:
        if h["vendor_id"] != vendor_id:
            continue
        days = abs((date.fromisoformat(h["invoice_date"]) - inv_date).days)
        if abs(float(h["gross"]) - inv.gross_total) < 0.01 and days <= config.DUPLICATE_WINDOW_DAYS:
            return CheckResult(check="duplicate", status=Status.WARN,
                               message=f"Same vendor and amount as {h['invoice_number']} within {days} days",
                               details={"matched": h})
    return CheckResult(check="duplicate", status=Status.PASS, message="No duplicate found", details={})
