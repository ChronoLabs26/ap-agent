"""Command line entry point.

    python -m ap_agent.cli run --offline     # rules only, no API key needed
    python -m ap_agent.cli run               # Claude agent (needs ANTHROPIC_API_KEY)
    python -m ap_agent.cli run --claude-extract   # also use Claude to read the PDFs
    python -m ap_agent.cli ui                # local web dashboard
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
    ui = sub.add_parser("ui", help="open the local web dashboard")
    ui.add_argument("--port", type=int, default=8770)
    ui.add_argument("--no-browser", action="store_true")
    args = p.parse_args(argv)

    if args.cmd == "ui":
        from .web import serve
        serve(port=args.port, open_browser=not args.no_browser)
        return 0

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
