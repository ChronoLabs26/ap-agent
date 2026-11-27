"""VAT checks for purchase invoices received by EU group entities.

Scope and simplifications (deliberate, documented in the README):
* One VAT rate per invoice.
* B2B only. Place-of-supply logic is the general B2B rule (supply taxed where
  the customer is established); special rules such as land, events or
  passenger transport are out of scope and should be routed to a human.
* VAT ID checks are format checks. Production use needs a VIES lookup.
* Rates are a config table and must be reviewed whenever rates change.
"""
from __future__ import annotations

import re

from .. import config, data
from ..models import CheckResult, Invoice, Status

EU = {"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU",
      "IE", "IT", "LT", "LU", "LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK"}

# Format of VAT IDs after removing spaces, dots and dashes.
VAT_ID_FORMATS = {
    "AT": r"ATU\d{8}",
    "BE": r"BE[01]\d{9}",
    "BG": r"BG\d{9,10}",
    "DE": r"DE\d{9}",
    "ES": r"ES[A-Z0-9]\d{7}[A-Z0-9]",
    "FR": r"FR[A-HJ-NP-Z0-9]{2}\d{9}",
    "GR": r"EL\d{9}",
    "IT": r"IT\d{11}",
    "NL": r"NL\d{9}B\d{2}",
    "PL": r"PL\d{10}",
    "GB": r"GB(\d{9}|\d{12}|GD\d{3}|HA\d{3})",
    "CH": r"CHE\d{9}(MWST|TVA|IVA)?",
}

# Domestic rates for the group's entity countries: (standard, {reduced...}).
# Last reviewed: 2026-11. Verify against official sources before relying on it.
RATES = {
    "NL": (21.0, {9.0}),
    "DE": (19.0, {7.0}),
    "IT": (22.0, {10.0, 5.0, 4.0}),
    "ES": (21.0, {10.0, 4.0}),
}

# Wording that signals reverse charge or an intra-Community exemption.
RC_WORDING = re.compile(
    r"reverse charge|art\.?\s*196|art\.?\s*138|intra-?community|btw verlegd|"
    r"steuerschuldnerschaft des leistungsempf|inversione contabile|inversi[oó]n del sujeto pasivo",
    re.IGNORECASE,
)


def check_vat_id(vat_id: str, country: str, label: str) -> CheckResult:
    norm = data.normalize_vat(vat_id)
    pattern = VAT_ID_FORMATS.get(country)
    name = f"{label}_vat_id"
    if not norm:
        return CheckResult(check=name, status=Status.FAIL, message=f"{label.title()} VAT ID missing", details={})
    if pattern is None:
        return CheckResult(check=name, status=Status.WARN,
                           message=f"No format rule for {country}; verify {norm} manually", details={})
    if re.fullmatch(pattern, norm):
        return CheckResult(check=name, status=Status.PASS, message=f"{norm} has a valid {country} format",
                           details={"note": "format only, not a VIES lookup"})
    return CheckResult(check=name, status=Status.FAIL,
                       message=f"{label.title()} VAT ID {vat_id} does not match the {country} format",
                       details={"expected_pattern": pattern})


def check_arithmetic(inv: Invoice) -> CheckResult:
    tol = config.AMOUNT_ROUNDING_TOLERANCE
    issues = []
    lines_net = round(sum(l.net for l in inv.lines), 2)
    for l in inv.lines:
        if abs(l.qty * l.unit_price - l.net) > tol:
            issues.append(f"line '{l.description}': {l.qty:g} x {l.unit_price:.2f} != {l.net:.2f}")
    if abs(lines_net - inv.net_total) > tol:
        issues.append(f"lines sum {lines_net:.2f} != net total {inv.net_total:.2f}")
    expected_vat = round(inv.net_total * inv.vat_rate / 100, 2)
    if abs(expected_vat - inv.vat_amount) > tol:
        issues.append(f"VAT {inv.vat_amount:.2f} != net x {inv.vat_rate:g}% = {expected_vat:.2f}")
    if abs(inv.net_total + inv.vat_amount - inv.gross_total) > tol:
        issues.append(f"net + VAT = {inv.net_total + inv.vat_amount:.2f} != gross {inv.gross_total:.2f}")
    if issues:
        return CheckResult(check="vat_arithmetic", status=Status.FAIL, message="; ".join(issues), details={})
    return CheckResult(check="vat_arithmetic", status=Status.PASS, message="Lines, VAT and totals add up", details={})


def check_vat_treatment(inv: Invoice, entity: dict | None) -> CheckResult:
    name = "vat_treatment"
    if entity is None:
        return CheckResult(check=name, status=Status.FAIL, message="Cannot assess VAT: buyer entity unknown", details={})

    sup, buy = inv.supplier_country.upper().strip(), entity["country"]
    if not re.fullmatch(r"[A-Z]{2}", sup):
        # Without this, a missing country would fall through to the non-EU branch and pass.
        return CheckResult(check=name, status=Status.FAIL,
                           message="Supplier country missing or invalid: cannot determine VAT treatment",
                           details={"supplier_country": inv.supplier_country})
    charged = inv.vat_amount > config.AMOUNT_ROUNDING_TOLERANCE or inv.vat_rate > 0

    if sup == buy:  # domestic
        standard, reduced = RATES.get(buy, (None, set()))
        if standard is None:
            return CheckResult(check=name, status=Status.WARN, message=f"No rate table for {buy}", details={})
        if inv.vat_rate == standard:
            return CheckResult(check=name, status=Status.PASS,
                               message=f"Domestic {buy} supply at standard rate {standard:g}%", details={})
        if inv.vat_rate in reduced:
            return CheckResult(check=name, status=Status.WARN,
                               message=f"Domestic {buy} supply at reduced rate {inv.vat_rate:g}%: confirm the goods/services qualify",
                               details={})
        if inv.vat_rate == 0:
            return CheckResult(check=name, status=Status.WARN,
                               message=f"Domestic {buy} supply with 0% VAT: confirm the exemption basis on the invoice",
                               details={})
        return CheckResult(check=name, status=Status.FAIL,
                           message=f"{inv.vat_rate:g}% is not a valid {buy} rate", details={})

    if sup in EU and buy in EU:  # intra-EU B2B
        if charged:
            return CheckResult(
                check=name, status=Status.FAIL,
                message=(f"{sup} supplier charged {inv.vat_rate:g}% VAT to {buy} entity on a cross-border B2B supply. "
                         f"Should be reverse charge / intra-Community. Request credit note and corrected invoice; "
                         f"this VAT is not deductible in the {buy} return."),
                details={"supplier_country": sup, "entity_country": buy})
        if not RC_WORDING.search(inv.notes or ""):
            return CheckResult(
                check=name, status=Status.WARN,
                message=("Zero VAT on a cross-border EU supply but no reverse-charge or exemption wording. "
                         f"Self-assess in {buy} and request a corrected invoice."),
                details={})
        return CheckResult(check=name, status=Status.PASS,
                           message=f"Intra-EU {sup}->{buy}: reverse charge applied correctly. Self-assess VAT in {buy}.",
                           details={"self_assess_country": buy})

    if sup not in EU and buy in EU:  # third-country supplier
        if charged:
            return CheckResult(
                check=name, status=Status.FAIL,
                message=(f"{sup} supplier charged {inv.vat_rate:g}% VAT to {buy} entity. Foreign VAT is not "
                         f"deductible in the {buy} return; for B2B services the {buy} entity self-assesses. "
                         f"Challenge the charge."),
                details={"supplier_country": sup})
        return CheckResult(check=name, status=Status.PASS,
                           message=f"Non-EU {sup} supplier, no VAT charged. Self-assess in {buy} if services; "
                                   f"import VAT at customs if goods.",
                           details={"self_assess_country": buy})

    return CheckResult(check=name, status=Status.WARN, message=f"Unhandled VAT scenario {sup}->{buy}", details={})


def run_vat_checks(inv: Invoice, entity: dict | None) -> list[CheckResult]:
    results = [
        check_vat_id(inv.supplier_vat_id, inv.supplier_country.upper(), "supplier"),
        check_arithmetic(inv),
        check_vat_treatment(inv, entity),
    ]
    if entity and inv.supplier_country.upper() != entity["country"]:
        # Buyer VAT ID is mandatory on cross-border invoices (Art. 226(4) VAT Directive).
        results.append(check_vat_id(inv.buyer_vat_id, entity["country"], "buyer"))
    return results
