"""Command line entry point.

    python -m ap_agent.cli run --offline     # rules only, no API key needed
    python -m ap_agent.cli run               # Claude agent (needs ANTHROPIC_API_KEY)
    python -m ap_agent.cli run --claude-extract   # also use Claude to read the PDFs
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter

from . import config
from .audit import AuditLog
from .pipeline import Session
from .report import write_reports


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ap-agent")
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="process the inbox")
    run.add_argument("--offline", action="store_true", help="rules-only pipeline, no LLM calls")
    run.add_argument("--claude-extract", action="store_true", help="extract PDFs with Claude instead of the text parser")
    args = p.parse_args(argv)

    if args.offline:
        session = Session(use_claude_extraction=args.claude_extract, audit=AuditLog(actor="rules"))
        outcomes = session.run_all_offline()
    else:
        from .agent import run_agent
        session = Session(use_claude_extraction=args.claude_extract, audit=AuditLog(actor=f"agent:{config.MODEL}"))
        outcomes = run_agent(session)

    paths = write_reports(outcomes)
    counts = Counter(o.decision.value for o in outcomes)
    print(f"Processed {len(outcomes)} invoices: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print(f"Report: {paths['report']}\nPayment proposal: {paths['payment_proposal']}\nAudit log: {session.audit.path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
