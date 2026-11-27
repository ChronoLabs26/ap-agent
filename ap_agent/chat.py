"""Ask-the-agent chat for the dashboard.

Claude gets read-only tools only: it can look things up and explain, but it
has no finalize tool, so it cannot record or change a decision. Approving and
rejecting are human actions in the dashboard, logged separately.
"""
from __future__ import annotations

from . import config
from .pipeline import Session
from .tools import TOOL_SPECS, call_tool, make_handlers

READ_ONLY = {"extract_invoice", "run_checks", "get_vendor_history", "get_purchase_order"}

CHAT_TOOLS = [t for t in TOOL_SPECS if t["name"] in READ_ONLY] + [{
    "name": "get_run_results",
    "description": ("Decisions from the current run: per invoice the decision, approver, failed/warned checks, "
                    "the agent's note and any human action (approve / reject / request info)."),
    "input_schema": {"type": "object", "properties": {}},
}]

SYSTEM_PROMPT = """You are the AP agent's assistant inside the accounts payable dashboard of a multi-entity group (NL, DE, IT, ES).
The user is on the AP or finance team. Answer questions about invoices, checks, vendors, POs and VAT.

- Use the tools to look things up. Only cite figures that appear in tool results; never invent numbers.
- Decisions are set by rules. You cannot approve, reject, post or pay, and you cannot change a decision.
  If asked to, say that the person can use the buttons on the invoice, and that ON_HOLD invoices
  must be fixed (e.g. corrected invoice) before they can be approved.
- Be brief and concrete: lead with the answer, then the next action and who should take it.
  Plain text, short paragraphs or a short list. No headings."""


def answer(session: Session, history: list[dict], focus_file: str | None, run_results, client=None,
           audit=None, max_turns: int = 12) -> dict:
    """history: [{"role": "user"|"assistant", "content": str}, ...] ending with the user's question."""
    import anthropic

    client = client or anthropic.Anthropic()
    handlers = make_handlers(session)
    handlers = {k: v for k, v in handlers.items() if k in READ_ONLY}
    handlers["get_run_results"] = run_results

    system = SYSTEM_PROMPT
    if focus_file:
        system += f"\n\nThe user currently has {focus_file} open in the dashboard; 'this invoice' means that file."

    messages: list = [{"role": m["role"], "content": m["content"]} for m in history if m.get("content")]
    steps: list[dict] = []
    for _ in range(max_turns):
        resp = client.messages.create(model=config.MODEL, max_tokens=16000, system=system,
                                      tools=CHAT_TOOLS, messages=messages)
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason != "tool_use":
            text = "".join(b.text for b in resp.content if b.type == "text").strip()
            if resp.stop_reason == "refusal":
                text = text or "I can't help with that request."
            (audit or session.audit).log("chat_answer", focus_file, question=history[-1]["content"],
                              tools=[s["tool"] for s in steps], stop_reason=resp.stop_reason)
            return {"reply": text, "steps": steps}
        results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            out, is_error = call_tool(handlers, block.name, dict(block.input))
            steps.append({"tool": block.name, "input": dict(block.input), "is_error": is_error})
            results.append({"type": "tool_result", "tool_use_id": block.id, "content": out, "is_error": is_error})
        messages.append({"role": "user", "content": results})
    return {"reply": "I ran out of steps before finishing. Try a narrower question.", "steps": steps}
