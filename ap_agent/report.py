"""Exceptions report (Markdown) and payment proposal (CSV)."""
from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from . import config
from .models import Decision, InvoiceOutcome, Status


def write_reports(outcomes: list[InvoiceOutcome], out_dir: Path | None = None,
                  actions: dict[str, dict] | None = None) -> dict[str, Path]:
    """actions: human decisions from the dashboard, keyed by file (approve / reject / request_info)."""
    actions = actions or {}
    out_dir = out_dir or config.OUTPUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    md = out_dir / "exceptions_report.md"
    pay = out_dir / "payment_proposal.csv"

    by = {d: [o for o in outcomes if o.decision == d] for d in Decision}
    lines = [
        f"# AP run report - {date.today().isoformat()}",
        "",
        f"Invoices processed: **{len(outcomes)}**  ",
        f"Ready for approval: **{len(by[Decision.READY_FOR_APPROVAL])}** | "
        f"Needs review: **{len(by[Decision.NEEDS_REVIEW])}** | On hold: **{len(by[Decision.ON_HOLD])}**",
        "",
        "Nothing in this report has been posted or paid. Every invoice needs human approval.",
        "",
    ]
    titles = {
        Decision.ON_HOLD: "On hold (blocking issues)",
        Decision.NEEDS_REVIEW: "Needs review (non-blocking issues)",
        Decision.READY_FOR_APPROVAL: "Ready for approval",
    }
    for d in (Decision.ON_HOLD, Decision.NEEDS_REVIEW, Decision.READY_FOR_APPROVAL):
        lines += [f"## {titles[d]}", ""]
        if not by[d]:
            lines += ["None.", ""]
        for o in by[d]:
            lines.append(f"### {o.source_file}")
            lines.append(f"{o.entity_id or '?'} | vendor {o.vendor_id or 'unknown'} | "
                         f"{o.invoice_number} | {o.gross_total:,.2f} {o.currency} | approver: {o.approver or '-'}")
            lines.append("")
            for c in o.checks:
                if c.status != Status.PASS:
                    lines.append(f"- **{c.status.value}** `{c.check}`: {c.message}")
            if o.agent_summary:
                lines.append(f"- Summary: {o.agent_summary}")
            lines.append("")
    md.write_text("\n".join(lines))

    with pay.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["entity_id", "vendor_id", "invoice_number", "gross_total", "currency", "approver", "status"])
        for o in by[Decision.READY_FOR_APPROVAL]:
            act = actions.get(o.source_file, {}).get("action")
            status = {"approve": "APPROVED", "reject": "REJECTED", "request_info": "INFO_REQUESTED"}.get(act, "PENDING_APPROVAL")
            w.writerow([o.entity_id, o.vendor_id, o.invoice_number, f"{o.gross_total:.2f}", o.currency,
                        o.approver, status])
    return {"report": md, "payment_proposal": pay}
