"""Turn check results into a decision and an approver. Pure rules, no LLM."""
from __future__ import annotations

from . import config
from .models import CheckResult, Decision, Invoice, Status


def decide(checks: list[CheckResult]) -> Decision:
    statuses = {c.status for c in checks}
    if Status.FAIL in statuses:
        return Decision.ON_HOLD
    if Status.WARN in statuses:
        return Decision.NEEDS_REVIEW
    return Decision.READY_FOR_APPROVAL


def approver_for(inv: Invoice) -> str:
    if not inv.po_number:
        return config.NON_PO_APPROVER
    for limit, role in config.APPROVAL_MATRIX:
        if inv.gross_total <= limit:
            return role
    return config.APPROVAL_MATRIX[-1][1]
