"""Entity, vendor and purchase-order matching (2-way and 3-way)."""
from __future__ import annotations

from difflib import SequenceMatcher

from .. import config, data
from ..models import CheckResult, Invoice, Status


def _similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def match_entity(inv: Invoice) -> tuple[CheckResult, dict | None]:
    ent = data.entity_by_vat(inv.buyer_vat_id)
    if ent:
        return CheckResult(check="entity_match", status=Status.PASS,
                           message=f"Billed to {ent['entity_id']} ({ent['name']})",
                           details={"entity_id": ent["entity_id"]}), ent
    return CheckResult(check="entity_match", status=Status.FAIL,
                       message=f"Buyer VAT ID {inv.buyer_vat_id} is not a group entity",
                       details={"buyer_vat_id": inv.buyer_vat_id}), None


def match_vendor(inv: Invoice) -> tuple[CheckResult, dict | None]:
    key = data.normalize_vat(inv.supplier_vat_id)
    for v in data.vendors():
        if data.normalize_vat(v["vat_id"]) == key:
            return CheckResult(check="vendor_match", status=Status.PASS,
                               message=f"Matched vendor {v['vendor_id']} by VAT ID",
                               details={"vendor_id": v["vendor_id"]}), v

    best = max(data.vendors(), key=lambda v: _similar(v["name"], inv.supplier_name), default=None)
    if best and _similar(best["name"], inv.supplier_name) >= 0.85:
        # Name matches but VAT ID differs: classic master-data or fraud signal.
        return CheckResult(
            check="vendor_match", status=Status.FAIL,
            message=(f"Name matches {best['vendor_id']} but invoice VAT ID {inv.supplier_vat_id} "
                     f"differs from master {best['vat_id']}. Verify with vendor before paying."),
            details={"vendor_id": best["vendor_id"], "master_vat_id": best["vat_id"]}), best

    return CheckResult(check="vendor_match", status=Status.FAIL,
                       message=f"'{inv.supplier_name}' is not in the vendor master. Start vendor onboarding.",
                       details={}), None


def match_po(inv: Invoice, entity: dict | None, vendor: dict | None) -> list[CheckResult]:
    if not inv.po_number:
        return [CheckResult(check="po_match", status=Status.WARN,
                            message="Non-PO invoice: needs budget owner sign-off", details={})]

    lines = [l for l in data.po_lines() if l["po_number"] == inv.po_number]
    if not lines:
        return [CheckResult(check="po_match", status=Status.FAIL,
                            message=f"PO {inv.po_number} not found", details={})]

    results: list[CheckResult] = []
    header = lines[0]
    if vendor and header["vendor_id"] != vendor["vendor_id"]:
        results.append(CheckResult(check="po_match", status=Status.FAIL,
                                   message=f"PO {inv.po_number} belongs to vendor {header['vendor_id']}",
                                   details={}))
    if entity and header["entity_id"] != entity["entity_id"]:
        results.append(CheckResult(check="po_match", status=Status.FAIL,
                                   message=f"PO {inv.po_number} belongs to entity {header['entity_id']}",
                                   details={}))

    received = {(r["po_number"], r["line"]): r["qty_received"] for r in data.receipts()}
    for il in inv.lines:
        po_line = max(lines, key=lambda l: _similar(l["description"], il.description))
        ref = f"{inv.po_number}/{po_line['line']}"

        # 2-way: invoice vs PO (price and ordered quantity)
        limit = po_line["unit_price"] * (1 + config.PRICE_TOLERANCE_PCT / 100)
        if il.unit_price > limit + 1e-9:
            pct = (il.unit_price / po_line["unit_price"] - 1) * 100
            results.append(CheckResult(
                check="two_way_match", status=Status.FAIL,
                message=f"{ref}: unit price {il.unit_price:.2f} is {pct:.1f}% above PO {po_line['unit_price']:.2f}",
                details={"po_line": ref, "invoice_price": il.unit_price, "po_price": po_line["unit_price"]}))
        elif il.qty > po_line["qty"]:
            results.append(CheckResult(
                check="two_way_match", status=Status.FAIL,
                message=f"{ref}: invoiced qty {il.qty:g} exceeds ordered {po_line['qty']:g}",
                details={"po_line": ref}))
        else:
            results.append(CheckResult(check="two_way_match", status=Status.PASS,
                                       message=f"{ref}: price and qty within PO", details={"po_line": ref}))

        # 3-way: invoice vs goods receipt
        got = received.get((inv.po_number, po_line["line"]), 0.0)
        if il.qty > got + config.QTY_TOLERANCE:
            results.append(CheckResult(
                check="three_way_match", status=Status.FAIL,
                message=f"{ref}: invoiced qty {il.qty:g} but only {got:g} received",
                details={"po_line": ref, "invoiced": il.qty, "received": got}))
        else:
            results.append(CheckResult(check="three_way_match", status=Status.PASS,
                                       message=f"{ref}: receipt covers invoiced qty", details={"po_line": ref}))
    return results
