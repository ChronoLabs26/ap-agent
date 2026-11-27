from ap_agent.checks.duplicates import normalize_number
from ap_agent.checks.vat import check_arithmetic, check_vat_id, check_vat_treatment
from ap_agent.models import Invoice, LineItem, Status

DE = {"entity_id": "DE01", "country": "DE"}


def make(**kw):
    base = dict(supplier_name="S", supplier_country="DE", supplier_vat_id="DE987654321",
                buyer_name="B", buyer_vat_id="DE123456789", invoice_number="1", invoice_date="2026-11-01",
                currency="EUR", lines=[LineItem(description="x", qty=1, unit_price=100, net=100)],
                net_total=100, vat_rate=19, vat_amount=19, gross_total=119)
    base.update(kw)
    return Invoice(**base)


def test_invoice_number_normalization():
    assert normalize_number("POS 2026/0950") == normalize_number("pos-2026-0950")


def test_vat_id_formats():
    assert check_vat_id("NL123456789B01", "NL", "supplier").status == Status.PASS
    assert check_vat_id("NL 1234.56789.B01", "NL", "supplier").status == Status.PASS
    assert check_vat_id("DE12345678", "DE", "supplier").status == Status.FAIL
    assert check_vat_id("ESB12345678", "ES", "supplier").status == Status.PASS
    assert check_vat_id("", "IT", "supplier").status == Status.FAIL


def test_arithmetic_rounding_tolerance():
    assert check_arithmetic(make(vat_amount=19.01, gross_total=119.01)).status == Status.PASS
    assert check_arithmetic(make(vat_amount=20, gross_total=120)).status == Status.FAIL


def test_domestic_rates():
    assert check_vat_treatment(make(), DE).status == Status.PASS
    assert check_vat_treatment(make(vat_rate=7, vat_amount=7, gross_total=107), DE).status == Status.WARN
    assert check_vat_treatment(make(vat_rate=16, vat_amount=16, gross_total=116), DE).status == Status.FAIL


def test_intra_eu_reverse_charge():
    rc = dict(supplier_country="NL", supplier_vat_id="NL987654321B01", vat_rate=0, vat_amount=0, gross_total=100)
    assert check_vat_treatment(make(**rc, notes="BTW verlegd"), DE).status == Status.PASS
    assert check_vat_treatment(make(**rc), DE).status == Status.WARN
    assert check_vat_treatment(make(supplier_country="NL", vat_rate=21, vat_amount=21, gross_total=121), DE).status == Status.FAIL


def test_third_country_supplier():
    assert check_vat_treatment(make(supplier_country="CH", vat_rate=0, vat_amount=0, gross_total=100), DE).status == Status.PASS
    assert check_vat_treatment(make(supplier_country="CH", vat_rate=8.1, vat_amount=8.1, gross_total=108.1), DE).status == Status.FAIL


def test_missing_supplier_country_is_not_treated_as_non_eu(session):
    from ap_agent.checks.vat import check_vat_treatment
    from ap_agent.extract import extract_offline
    inv = extract_offline(session.inbox / "03_reverse_charge_ok.pdf").model_copy(update={"supplier_country": ""})
    res = check_vat_treatment(inv, {"entity_id": "NL01", "country": "NL"})
    assert res.status.value == "FAIL"
