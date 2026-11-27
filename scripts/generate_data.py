"""Generate a synthetic, fully fictional multi-entity AP dataset.

Creates:
  data/master/entities.csv        group companies (NL, DE, IT, ES)
  data/master/vendors.csv         vendor master
  data/master/purchase_orders.csv PO lines
  data/master/goods_receipts.csv  goods received / services accepted
  data/ledger/invoice_history.csv invoices already booked (for duplicate checks)
  data/inbox/*.pdf                incoming supplier invoices, each with a scenario

All names, VAT numbers and amounts are invented. VAT IDs follow the national
format but are not real registrations.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent
MASTER = ROOT / "data" / "master"
INBOX = ROOT / "data" / "inbox"
LEDGER = ROOT / "data" / "ledger"

RC_NOTE = "Reverse charge - VAT to be accounted for by the recipient (Art. 196 Directive 2006/112/EC)"

ENTITIES = [
    {"entity_id": "NL01", "name": "Demo Group B.V.", "country": "NL", "vat_id": "NL123456789B01", "currency": "EUR"},
    {"entity_id": "DE01", "name": "Demo Group GmbH", "country": "DE", "vat_id": "DE123456789", "currency": "EUR"},
    {"entity_id": "IT01", "name": "Demo Group S.r.l.", "country": "IT", "vat_id": "IT12345678901", "currency": "EUR"},
    {"entity_id": "ES01", "name": "Demo Group S.L.", "country": "ES", "vat_id": "ESB12345678", "currency": "EUR"},
]

VENDORS = [
    {"vendor_id": "V001", "name": "Polder Office Supplies B.V.", "country": "NL", "vat_id": "NL987654321B01", "iban": "NL00DEMO0000000001", "payment_terms_days": 30},
    {"vendor_id": "V002", "name": "Rheinland IT Services GmbH", "country": "DE", "vat_id": "DE987654321", "iban": "DE00DEMO0000000002", "payment_terms_days": 30},
    {"vendor_id": "V003", "name": "Milano Cloud Consulting S.r.l.", "country": "IT", "vat_id": "IT98765432109", "iban": "IT00DEMO0000000003", "payment_terms_days": 45},
    {"vendor_id": "V004", "name": "Iberia Logistica S.L.", "country": "ES", "vat_id": "ESB87654321", "iban": "ES00DEMO0000000004", "payment_terms_days": 30},
    {"vendor_id": "V005", "name": "Thames Data Analytics Ltd", "country": "GB", "vat_id": "GB123456789", "iban": "GB00DEMO0000000005", "payment_terms_days": 30},
    {"vendor_id": "V006", "name": "Bavaria Hardware AG", "country": "DE", "vat_id": "DE111222333", "iban": "DE00DEMO0000000006", "payment_terms_days": 14},
]

# po_number, line, entity, vendor, description, qty, unit_price
PO_LINES = [
    ("PO-NL-1001", 1, "NL01", "V001", "Ergonomic office chairs", 10, 245.00),
    ("PO-NL-1001", 2, "NL01", "V001", "Standing desks", 5, 520.00),
    ("PO-DE-2001", 1, "DE01", "V002", "Managed IT support - November", 1, 4800.00),
    ("PO-NL-1002", 1, "NL01", "V003", "Cloud architecture consulting (days)", 8, 950.00),
    ("PO-DE-2002", 1, "DE01", "V003", "Data migration workshop", 1, 6200.00),
    ("PO-NL-1003", 1, "NL01", "V001", "Printer toner cartridges", 40, 62.50),
    ("PO-DE-2003", 1, "DE01", "V006", "Laptops 14in", 12, 1350.00),
    ("PO-ES-4001", 1, "ES01", "V004", "Warehouse storage - November (pallets)", 60, 18.00),
    ("PO-ES-4002", 1, "ES01", "V005", "Customer analytics dashboard build", 1, 9500.00),
    ("PO-DE-2004", 1, "DE01", "V006", "Server rack and switches", 1, 48500.00),
    ("PO-IT-3001", 1, "IT01", "V003", "Consulting - process review", 5, 900.00),
    ("PO-NL-1004", 1, "NL01", "V002", "Security audit", 1, 7500.00),
    ("PO-IT-3002", 1, "IT01", "V006", "Docking stations", 20, 189.00),
]

# po_number, line, qty_received, receipt_date
RECEIPTS = [
    ("PO-NL-1001", 1, 10, "2026-11-03"),
    ("PO-NL-1001", 2, 5, "2026-11-03"),
    ("PO-DE-2001", 1, 1, "2026-11-30"),
    ("PO-NL-1002", 1, 8, "2026-11-14"),
    ("PO-DE-2002", 1, 1, "2026-11-12"),
    ("PO-NL-1003", 1, 40, "2026-11-05"),
    ("PO-DE-2003", 1, 10, "2026-11-10"),  # 2 laptops not yet delivered
    ("PO-ES-4001", 1, 60, "2026-11-30"),
    ("PO-ES-4002", 1, 1, "2026-11-20"),
    ("PO-DE-2004", 1, 1, "2026-11-18"),
    ("PO-IT-3001", 1, 5, "2026-11-19"),
    ("PO-NL-1004", 1, 1, "2026-11-21"),
    ("PO-IT-3002", 1, 20, "2026-11-11"),
]

# Already booked in the ledger: used for duplicate detection.
HISTORY = [
    {"entity_id": "NL01", "vendor_id": "V001", "invoice_number": "POS-2026-0871", "invoice_date": "2026-10-06", "gross": 1512.50, "currency": "EUR"},
    {"entity_id": "DE01", "vendor_id": "V002", "invoice_number": "RIT-10422", "invoice_date": "2026-10-31", "gross": 5712.00, "currency": "EUR"},
    {"entity_id": "NL01", "vendor_id": "V001", "invoice_number": "POS-2026-0950", "invoice_date": "2026-11-05", "gross": 3025.00, "currency": "EUR"},
]

ENT = {e["entity_id"]: e for e in ENTITIES}
VEN = {v["vendor_id"]: v for v in VENDORS}


def inv(file, scenario, vendor, entity, number, date, due, po, lines, rate, notes="",
        vat_override=None, gross_override=None, supplier_vat_override=None, supplier_name_override=None,
        supplier_country_override=None):
    v = VEN.get(vendor, {})
    net = round(sum(q * p for _, q, p in lines), 2)
    vat = round(net * rate / 100, 2) if vat_override is None else vat_override
    gross = round(net + vat, 2) if gross_override is None else gross_override
    return {
        "file": file, "scenario": scenario,
        "supplier_name": supplier_name_override or v["name"],
        "supplier_country": supplier_country_override or v["country"],
        "supplier_vat_id": supplier_vat_override or v["vat_id"],
        "buyer_name": ENT[entity]["name"], "buyer_vat_id": ENT[entity]["vat_id"],
        "invoice_number": number, "invoice_date": date, "due_date": due,
        "po_number": po, "currency": "EUR",
        "lines": [{"description": d, "qty": q, "unit_price": p, "net": round(q * p, 2)} for d, q, p in lines],
        "net_total": net, "vat_rate": rate, "vat_amount": vat, "gross_total": gross, "notes": notes,
    }


INVOICES = [
    inv("01_clean_domestic_nl.pdf", "Clean NL domestic, 3-way match", "V001", "NL01", "POS-2026-1012", "2026-11-06", "2026-12-06",
        "PO-NL-1001", [("Ergonomic office chairs", 10, 245.00), ("Standing desks", 5, 520.00)], 21),
    inv("02_clean_domestic_de.pdf", "Clean DE domestic services", "V002", "DE01", "RIT-10501", "2026-11-30", "2026-12-30",
        "PO-DE-2001", [("Managed IT support - November", 1, 4800.00)], 19),
    inv("03_reverse_charge_ok.pdf", "IT supplier to NL entity, correct reverse charge", "V003", "NL01", "MCC-26-0311", "2026-11-15", "2026-12-30",
        "PO-NL-1002", [("Cloud architecture consulting (days)", 8, 950.00)], 0, notes=RC_NOTE),
    inv("04_wrong_foreign_vat.pdf", "IT supplier charged Italian VAT to DE entity", "V003", "DE01", "MCC-26-0312", "2026-11-13", "2026-12-28",
        "PO-DE-2002", [("Data migration workshop", 1, 6200.00)], 22),
    inv("05_duplicate_resubmission.pdf", "Resubmission of a booked invoice, number reformatted", "V001", "NL01", "POS 2026/0950", "2026-11-05", "2026-12-05",
        "PO-NL-1003", [("Printer toner cartridges", 40, 62.50)], 21),
    inv("06_qty_not_received.pdf", "Invoiced 12 laptops, only 10 received", "V006", "DE01", "BHW-77810", "2026-11-11", "2026-11-25",
        "PO-DE-2003", [("Laptops 14in", 12, 1350.00)], 19),
    inv("07_price_variance.pdf", "Unit price 9% above PO", "V004", "ES01", "IL-2026-1188", "2026-11-30", "2026-12-30",
        "PO-ES-4001", [("Warehouse storage - November (pallets)", 60, 19.62)], 21),
    inv("08_unknown_vendor.pdf", "Supplier not in vendor master", "V001", "NL01", "GC-0042", "2026-11-18", "2026-12-18",
        "", [("Event catering", 1, 1850.00)], 9,
        supplier_name_override="Grachten Catering V.O.F.", supplier_vat_override="NL555666777B01", supplier_country_override="NL"),
    inv("09_vat_arithmetic_error.pdf", "VAT amount does not equal net x rate", "V003", "IT01", "MCC-26-0330", "2026-11-20", "2027-01-04",
        "PO-IT-3001", [("Consulting - process review", 5, 900.00)], 22, vat_override=900.00),
    inv("10_invalid_vat_id.pdf", "Supplier VAT ID has wrong format", "V002", "NL01", "RIT-10530", "2026-11-22", "2026-12-22",
        "PO-NL-1004", [("Security audit", 1, 7500.00)], 0, notes=RC_NOTE, supplier_vat_override="DE98765432"),
    inv("11_rc_note_missing.pdf", "Cross-border, zero VAT, but no reverse-charge wording", "V006", "IT01", "BHW-77902", "2026-11-12", "2026-11-26",
        "PO-IT-3002", [("Docking stations", 20, 189.00)], 0),
    inv("12_uk_vat_charged.pdf", "UK supplier charged 20% UK VAT to ES entity", "V005", "ES01", "TDA-3391", "2026-11-21", "2026-12-21",
        "PO-ES-4002", [("Customer analytics dashboard build", 1, 9500.00)], 20),
    inv("13_large_clean_de.pdf", "Clean but above CFO approval threshold", "V006", "DE01", "BHW-78000", "2026-11-19", "2026-12-03",
        "PO-DE-2004", [("Server rack and switches", 1, 48500.00)], 19),
    inv("14_non_po_reduced_rate.pdf", "Non-PO invoice at reduced 10% ES rate", "V004", "ES01", "IL-2026-1201", "2026-11-25", "2026-12-25",
        "", [("Staff canteen meals - November", 1, 2400.00)], 10),
]


def write_csv(path: Path, rows: list[dict]):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def render_pdf(path: Path, d: dict):
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800

    def line(text, size=10, dy=16, bold=False):
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.drawString(50, y, text)
        y -= dy

    line("INVOICE", 18, 30, bold=True)
    line(f"Supplier: {d['supplier_name']}")
    line(f"Supplier country: {d['supplier_country']}")
    line(f"Supplier VAT ID: {d['supplier_vat_id']}", dy=26)
    line(f"Bill to: {d['buyer_name']}")
    line(f"Buyer VAT ID: {d['buyer_vat_id']}", dy=26)
    line(f"Invoice number: {d['invoice_number']}")
    line(f"Invoice date: {d['invoice_date']}")
    line(f"Due date: {d['due_date']}")
    line(f"PO number: {d['po_number'] or '-'}")
    line(f"Currency: {d['currency']}", dy=26)
    line("Description | Qty | Unit price | Net", bold=True)
    for ln in d["lines"]:
        line(f"{ln['description']} | {ln['qty']} | {ln['unit_price']:.2f} | {ln['net']:.2f}")
    y -= 10
    line(f"Net total: {d['net_total']:.2f}")
    line(f"VAT rate: {d['vat_rate']}%")
    line(f"VAT amount: {d['vat_amount']:.2f}")
    line(f"Gross total: {d['gross_total']:.2f}", bold=True, dy=26)
    if d["notes"]:
        line(f"Notes: {d['notes']}", size=8)
    c.save()


def main():
    for p in (MASTER, INBOX, LEDGER):
        p.mkdir(parents=True, exist_ok=True)
    for old in INBOX.glob("*.pdf"):
        old.unlink()

    write_csv(MASTER / "entities.csv", ENTITIES)
    write_csv(MASTER / "vendors.csv", VENDORS)
    write_csv(MASTER / "purchase_orders.csv", [
        {"po_number": a, "line": b, "entity_id": c, "vendor_id": d, "description": e, "qty": f, "unit_price": g}
        for a, b, c, d, e, f, g in PO_LINES])
    write_csv(MASTER / "goods_receipts.csv", [
        {"po_number": a, "line": b, "qty_received": c, "receipt_date": d} for a, b, c, d in RECEIPTS])
    write_csv(LEDGER / "invoice_history.csv", HISTORY)

    manifest = []
    for d in INVOICES:
        render_pdf(INBOX / d["file"], d)
        manifest.append({"file": d["file"], "scenario": d["scenario"]})
    (ROOT / "data" / "scenarios.json").write_text(json.dumps(manifest, indent=2))
    print(f"Wrote {len(INVOICES)} invoices to {INBOX}")


if __name__ == "__main__":
    main()
