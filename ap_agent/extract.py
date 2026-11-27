"""Invoice data extraction.

Two extractors with the same output (an `Invoice`):

* `extract_with_claude` sends the PDF to Claude and asks for structured JSON.
  This is what you use on real, messy supplier invoices.
* `extract_offline` parses the text layer of the demo PDFs with regexes. It
  needs no API key, so tests and CI can run the full pipeline.
"""
from __future__ import annotations

import base64
import re
from pathlib import Path

import pdfplumber

from . import config
from .models import Invoice, LineItem

_FIELDS = {
    "supplier_name": r"Supplier:\s*(.+)",
    "supplier_country": r"Supplier country:\s*([A-Z]{2})",
    "supplier_vat_id": r"Supplier VAT ID:\s*(\S+)",
    "buyer_name": r"Bill to:\s*(.+)",
    "buyer_vat_id": r"Buyer VAT ID:\s*(\S+)",
    "invoice_number": r"Invoice number:\s*(.+)",
    "invoice_date": r"Invoice date:\s*(\d{4}-\d{2}-\d{2})",
    "due_date": r"Due date:\s*(\d{4}-\d{2}-\d{2})",
    "po_number": r"PO number:\s*(\S+)",
    "currency": r"Currency:\s*([A-Z]{3})",
    "net_total": r"Net total:\s*([\d.,]+)",
    "vat_rate": r"VAT rate:\s*([\d.]+)%",
    "vat_amount": r"VAT amount:\s*([\d.,]+)",
    "gross_total": r"Gross total:\s*([\d.,]+)",
    "notes": r"Notes:\s*(.+)",
}
_NUMERIC = {"net_total", "vat_rate", "vat_amount", "gross_total"}
_LINE = re.compile(r"^(.+?) \| ([\d.]+) \| ([\d.,]+) \| ([\d.,]+)$")


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def pdf_text(path: Path) -> str:
    with pdfplumber.open(path) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def extract_offline(path: Path) -> Invoice:
    text = pdf_text(path)
    data: dict = {"source_file": path.name}
    for field, pattern in _FIELDS.items():
        m = re.search(pattern, text)
        value = m.group(1).strip() if m else ""
        data[field] = _num(value) if field in _NUMERIC and value else value
    if data.get("po_number") == "-":
        data["po_number"] = ""
    lines = []
    for raw in text.splitlines():
        m = _LINE.match(raw.strip())
        if m and m.group(1) != "Description":
            lines.append(LineItem(description=m.group(1), qty=_num(m.group(2)),
                                  unit_price=_num(m.group(3)), net=_num(m.group(4))))
    data["lines"] = lines
    return Invoice(**data)


EXTRACTION_PROMPT = """Extract this supplier invoice.
Rules:
- Copy values exactly as printed. Do not correct arithmetic, VAT IDs or rates.
- If a field is not on the invoice, use an empty string (or 0 for numbers).
- Dates as YYYY-MM-DD. vat_rate as a percent number (21 for 21%).
- notes: any VAT wording such as reverse charge or exemption references, verbatim."""


def extract_with_claude(path: Path, client=None) -> Invoice:
    """Structured outputs: the API constrains the reply to the Invoice schema and
    the SDK validates it, so there is no free-text JSON to parse."""
    import anthropic

    client = client or anthropic.Anthropic()
    pdf_b64 = base64.standard_b64encode(path.read_bytes()).decode()
    resp = client.messages.parse(
        model=config.MODEL,
        max_tokens=16000,  # room for adaptive thinking plus the JSON
        messages=[{
            "role": "user",
            "content": [
                {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": pdf_b64}},
                {"type": "text", "text": EXTRACTION_PROMPT},
            ],
        }],
        output_format=Invoice,
    )
    if resp.stop_reason != "end_turn" or resp.parsed_output is None:
        raise ValueError(f"extraction of {path.name} stopped with {resp.stop_reason}")
    return resp.parsed_output.model_copy(update={"source_file": path.name})
