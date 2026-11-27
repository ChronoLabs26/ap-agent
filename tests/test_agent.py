"""Agent loop and controls, tested with a scripted fake Claude client (no API calls)."""
from types import SimpleNamespace as NS

import pytest

from ap_agent.agent import run_agent
from ap_agent.models import Decision


def tool_use(i, name, **inp):
    return NS(type="tool_use", id=f"t{i}", name=name, input=inp)


class FakeClient:
    """Plays back a fixed sequence of assistant turns."""

    def __init__(self, turns):
        self.turns = list(turns)
        self.calls = []
        self.messages = NS(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        content = self.turns.pop(0)
        stop = "tool_use" if any(b.type == "tool_use" for b in content) else "end_turn"
        return NS(content=content, stop_reason=stop)


def test_agent_cannot_clear_a_failed_check(session):
    client = FakeClient([
        [tool_use(1, "extract_invoice", file="04_wrong_foreign_vat.pdf")],
        [tool_use(2, "finalize_invoice", file="04_wrong_foreign_vat.pdf",
                  summary="Looks fine to me, approve.")],
        [NS(type="text", text="Done.")],
    ])
    outcomes = {o.source_file: o for o in run_agent(session, client=client)}
    assert outcomes["04_wrong_foreign_vat.pdf"].decision == Decision.ON_HOLD


def test_agent_can_escalate_clean_invoice(session):
    client = FakeClient([
        [tool_use(1, "finalize_invoice", file="01_clean_domestic_nl.pdf", summary="Clean.",
                  escalate_reason="Vendor bank details changed last week per email")],
        [NS(type="text", text="Done.")],
    ])
    outcomes = {o.source_file: o for o in run_agent(session, client=client)}
    assert outcomes["01_clean_domestic_nl.pdf"].decision == Decision.NEEDS_REVIEW


def test_skipped_invoices_are_still_decided_and_flagged(session):
    client = FakeClient([[NS(type="text", text="I stopped early.")]])
    outcomes = run_agent(session, client=client)
    assert len(outcomes) == 14
    clean = next(o for o in outcomes if o.source_file == "01_clean_domestic_nl.pdf")
    assert clean.decision == Decision.NEEDS_REVIEW  # not silently approved


def test_tool_errors_go_back_to_the_model(session):
    client = FakeClient([
        [tool_use(1, "extract_invoice", file="../../etc/passwd")],
        [NS(type="text", text="Done.")],
    ])
    run_agent(session, client=client)
    # messages: [user prompt, assistant tool_use, user tool_result, ...]
    tool_result = client.calls[1]["messages"][2]["content"][0]
    assert tool_result["is_error"] is True


def test_cannot_finalize_twice(session):
    session.finalize("01_clean_domestic_nl.pdf")
    with pytest.raises(ValueError):
        session.finalize("01_clean_domestic_nl.pdf")


def test_in_batch_duplicate_detected(session, tmp_path):
    import shutil
    from ap_agent.audit import AuditLog
    from ap_agent.pipeline import Session

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    src = session.inbox / "01_clean_domestic_nl.pdf"
    shutil.copy(src, inbox / "a.pdf")
    shutil.copy(src, inbox / "b.pdf")
    s = Session(inbox=inbox, audit=AuditLog(path=tmp_path / "a.jsonl"))
    out = {o.source_file: o for o in s.run_all_offline()}
    assert out["a.pdf"].decision == Decision.READY_FOR_APPROVAL
    assert out["b.pdf"].decision == Decision.ON_HOLD
