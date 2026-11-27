"""Dashboard controls: human actions and the read-only chat."""
from types import SimpleNamespace as NS

import pytest

from ap_agent import web
from ap_agent.chat import CHAT_TOOLS, answer


@pytest.fixture
def state(session):
    s = web.RunState()
    s.session = session
    session.run_all_offline()
    return s


def test_cannot_approve_on_hold_invoice(state):
    with pytest.raises(ValueError, match="Cannot approve"):
        state.act("04_wrong_foreign_vat.pdf", "approve", "")


def test_approve_ready_invoice_once(state):
    assert state.act("01_clean_domestic_nl.pdf", "approve", "")["action"] == "approve"
    with pytest.raises(ValueError, match="Already"):
        state.act("01_clean_domestic_nl.pdf", "reject", "changed my mind")


def test_reject_needs_comment(state):
    with pytest.raises(ValueError, match="comment"):
        state.act("07_price_variance.pdf", "reject", "  ")


def test_chat_has_no_decision_tools():
    names = {t["name"] for t in CHAT_TOOLS}
    assert "finalize_invoice" not in names and "list_inbox" not in names


def test_chat_refuses_unknown_tool(session):
    turns = [[NS(type="tool_use", id="t1", name="finalize_invoice",
                 input={"file": "04_wrong_foreign_vat.pdf", "summary": "approve it"})],
             [NS(type="text", text="I can't do that.")]]
    calls = []

    def create(**kw):
        calls.append(kw)
        content = turns.pop(0)
        return NS(content=content, stop_reason="tool_use" if content[0].type == "tool_use" else "end_turn")

    out = answer(session, [{"role": "user", "content": "approve 04"}], None, lambda: [],
                 client=NS(messages=NS(create=create)))
    assert out["steps"][0]["is_error"] is True
    assert "04_wrong_foreign_vat.pdf" not in session.outcomes
