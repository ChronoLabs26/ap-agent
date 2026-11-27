"""Deterministic core: evaluate an invoice and record outcomes for a batch.

The agent and the MCP server both go through `Session`, so every path shares
the same checks, the same controls and the same audit trail.
"""
from __future__ import annotations

from pathlib import Path

from . import config
from .audit import AuditLog, file_sha256
from .checks.duplicates import check_duplicate
from .checks.matching import match_entity, match_po, match_vendor
from .checks.vat import run_vat_checks
from .extract import extract_offline, extract_with_claude
from .models import CheckResult, Decision, Invoice, InvoiceOutcome
from .routing import approver_for, decide


def evaluate(inv: Invoice, batch: list[dict] | None = None) -> tuple[list[CheckResult], dict | None, dict | None]:
    ent_res, entity = match_entity(inv)
    ven_res, vendor = match_vendor(inv)
    vendor_id = vendor["vendor_id"] if vendor and ven_res.status.value == "PASS" else None
    checks = [ent_res, ven_res]
    checks += match_po(inv, entity, vendor)
    checks.append(check_duplicate(inv, vendor_id, batch))
    checks += run_vat_checks(inv, entity)
    return checks, entity, vendor


class Session:
    """One processing run over the inbox."""

    def __init__(self, inbox: Path | None = None, use_claude_extraction: bool = False,
                 audit: AuditLog | None = None, client=None):
        self.inbox = inbox or config.INBOX_DIR
        self.use_claude = use_claude_extraction
        self.audit = audit or AuditLog()
        self.client = client
        self.invoices: dict[str, Invoice] = {}
        self.outcomes: dict[str, InvoiceOutcome] = {}
        self.batch: list[dict] = []  # invoices accepted in this run, for in-batch duplicate checks

    # ---- steps -----------------------------------------------------------
    def list_inbox(self) -> list[str]:
        return sorted(p.name for p in self.inbox.glob("*.pdf") if p.name not in self.outcomes)

    def extract(self, file: str) -> Invoice:
        path = self._path(file)
        if self.use_claude:
            inv = extract_with_claude(path, self.client)
        else:
            inv = extract_offline(path)
        self.invoices[file] = inv
        self.audit.log("extracted", file, sha256=file_sha256(path),
                       method="claude" if self.use_claude else "offline", data=inv.model_dump())
        return inv

    def run_checks(self, file: str) -> list[CheckResult]:
        inv = self._invoice(file)
        checks, _, _ = evaluate(inv, self.batch)
        self.audit.log("checks_run", file, checks=[c.model_dump(mode="json") for c in checks])
        return checks

    def finalize(self, file: str, summary: str = "", escalate_reason: str = "") -> InvoiceOutcome:
        """Record the decision. Recomputes every check from the stored extraction,
        so the caller (including an LLM) cannot change the result. It can only
        escalate a READY invoice to NEEDS_REVIEW, never the other way round."""
        if file in self.outcomes:
            raise ValueError(f"{file} already decided in this run")
        inv = self._invoice(file)
        checks, entity, vendor = evaluate(inv, self.batch)
        decision = decide(checks)
        if escalate_reason and decision == Decision.READY_FOR_APPROVAL:
            decision = Decision.NEEDS_REVIEW
            summary = f"{summary} [Escalated: {escalate_reason}]".strip()

        outcome = InvoiceOutcome(
            source_file=file,
            entity_id=entity["entity_id"] if entity else None,
            vendor_id=vendor["vendor_id"] if vendor else None,
            invoice_number=inv.invoice_number,
            gross_total=inv.gross_total,
            currency=inv.currency,
            decision=decision,
            approver=approver_for(inv) if decision != Decision.ON_HOLD else None,
            checks=checks,
            agent_summary=summary,
        )
        self.outcomes[file] = outcome
        if decision != Decision.ON_HOLD and outcome.vendor_id:
            self.batch.append({"entity_id": outcome.entity_id, "vendor_id": outcome.vendor_id,
                               "invoice_number": inv.invoice_number, "invoice_date": inv.invoice_date,
                               "gross": inv.gross_total, "currency": inv.currency})
        self.audit.log("decision", file, decision=decision.value, approver=outcome.approver,
                       summary=summary, escalate_reason=escalate_reason or None)
        return outcome

    def run_all_offline(self) -> list[InvoiceOutcome]:
        """No-LLM path: extract, check and decide every invoice in the inbox."""
        for f in self.list_inbox():
            self.extract(f)
            self.run_checks(f)
            self.finalize(f)
        return list(self.outcomes.values())

    # ---- helpers ---------------------------------------------------------
    def _path(self, file: str) -> Path:
        path = (self.inbox / file).resolve()
        if path.parent != self.inbox.resolve() or not path.exists():
            raise FileNotFoundError(f"{file} is not in the inbox")
        return path

    def _invoice(self, file: str) -> Invoice:
        if file not in self.invoices:
            self.extract(file)
        return self.invoices[file]

