"""Claude tool-use agent that works the AP inbox.

Division of labour:
* Claude plans the work, reads results, investigates (vendor history, PO
  detail) and writes the approver-facing summary.
* Deterministic code does every calculation and sets every decision.
* Nothing can post or pay. The output is a proposal for human approval.
"""
from __future__ import annotations

from . import config
from .audit import AuditLog
from .models import InvoiceOutcome
from .pipeline import Session
from .tools import TOOL_SPECS, call_tool, make_handlers

SYSTEM_PROMPT = """You are an accounts payable agent for a multi-entity group (NL, DE, IT, ES entities).

Process every invoice in the inbox:
1. list_inbox, then for each file: extract_invoice, then run_checks.
2. If a check fails or warns, investigate with get_vendor_history or get_purchase_order when it helps
   explain the issue.
3. Call finalize_invoice for every file. The summary is read by the approver: one to three sentences,
   stating the issue, the concrete next action (e.g. "request credit note and corrected invoice under
   reverse charge") and who should act (AP, vendor, procurement, tax).

Rules:
- Never invent numbers. Only cite figures that appear in tool results.
- You cannot override a failed check. Do not argue that a FAIL is acceptable.
- Use escalate_reason only for real concerns the checks did not cover.
- You cannot post entries or pay invoices, and you must not suggest that you have.
When every invoice is finalized, reply with a short run summary and stop."""


def run_agent(session: Session | None = None, client=None, max_turns: int = 80) -> list[InvoiceOutcome]:
    import anthropic

    client = client or anthropic.Anthropic()
    session = session or Session(audit=AuditLog(actor=f"agent:{config.MODEL}"), client=client)
    handlers = make_handlers(session)
    messages: list[dict] = [{"role": "user", "content": "Process the AP inbox."}]

    for _ in range(max_turns):
        resp = client.messages.create(
            model=config.MODEL, max_tokens=16000,  # adaptive thinking shares this budget
            system=SYSTEM_PROMPT,
            tools=TOOL_SPECS, messages=messages,
        )
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason != "tool_use":
            text = "".join(getattr(b, "text", "") for b in resp.content if b.type == "text")
            # end_turn is the normal finish. max_tokens or refusal also stop the loop;
            # the fallback below then decides any unfinished invoice by the rules.
            session.audit.log("agent_finished", None, stop_reason=resp.stop_reason, message=text)
            break

        results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            output, is_error = call_tool(handlers, block.name, dict(block.input))
            session.audit.log("tool_call", block.input.get("file"), tool=block.name,
                              input=dict(block.input), is_error=is_error)
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": output,
                            "is_error": is_error})
        messages.append({"role": "user", "content": results})
    else:
        session.audit.log("agent_turn_limit", None, max_turns=max_turns)

    # Control: anything the agent skipped is still decided by the rules and flagged.
    for f in session.list_inbox():
        session.finalize(f, summary="Not finalized by the agent.", escalate_reason="agent did not complete this invoice")
    return list(session.outcomes.values())
