"""End-to-end: every demo invoice gets the expected decision for the expected reason."""
import pytest

from ap_agent.models import Decision

EXPECTED = {
    "01_clean_domestic_nl.pdf": (Decision.READY_FOR_APPROVAL, None),
    "02_clean_domestic_de.pdf": (Decision.READY_FOR_APPROVAL, None),
    "03_reverse_charge_ok.pdf": (Decision.READY_FOR_APPROVAL, None),
    "04_wrong_foreign_vat.pdf": (Decision.ON_HOLD, "vat_treatment"),
    "05_duplicate_resubmission.pdf": (Decision.ON_HOLD, "duplicate"),
    "06_qty_not_received.pdf": (Decision.ON_HOLD, "three_way_match"),
    "07_price_variance.pdf": (Decision.ON_HOLD, "two_way_match"),
    "08_unknown_vendor.pdf": (Decision.ON_HOLD, "vendor_match"),
    "09_vat_arithmetic_error.pdf": (Decision.ON_HOLD, "vat_arithmetic"),
    "10_invalid_vat_id.pdf": (Decision.ON_HOLD, "supplier_vat_id"),
    "11_rc_note_missing.pdf": (Decision.NEEDS_REVIEW, "vat_treatment"),
    "12_uk_vat_charged.pdf": (Decision.ON_HOLD, "vat_treatment"),
    "13_large_clean_de.pdf": (Decision.READY_FOR_APPROVAL, None),
    "14_non_po_reduced_rate.pdf": (Decision.NEEDS_REVIEW, "po_match"),
}


@pytest.fixture
def outcomes(session):
    return {o.source_file: o for o in session.run_all_offline()}


def test_all_invoices_processed(outcomes):
    assert set(outcomes) == set(EXPECTED)


@pytest.mark.parametrize("file", sorted(EXPECTED))
def test_decision_and_reason(outcomes, file):
    decision, reason = EXPECTED[file]
    o = outcomes[file]
    assert o.decision == decision, [c.model_dump() for c in o.checks if c.status.value != "PASS"]
    flagged = {c.check for c in o.checks if c.status.value != "PASS"}
    if reason is None:
        assert not flagged
    else:
        assert reason in flagged


def test_approval_routing(outcomes):
    assert outcomes["13_large_clean_de.pdf"].approver == "CFO"
    assert outcomes["02_clean_domestic_de.pdf"].approver == "Finance manager"
    assert outcomes["14_non_po_reduced_rate.pdf"].approver == "Budget owner + Finance manager"
    assert outcomes["04_wrong_foreign_vat.pdf"].approver is None  # on hold: not routed
