"""Read-only access to master data and the invoice ledger."""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

from . import config


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


@lru_cache
def entities() -> list[dict]:
    return _read(config.MASTER_DIR / "entities.csv")


@lru_cache
def vendors() -> list[dict]:
    return _read(config.MASTER_DIR / "vendors.csv")


@lru_cache
def po_lines() -> list[dict]:
    rows = _read(config.MASTER_DIR / "purchase_orders.csv")
    for r in rows:
        r["line"] = int(r["line"])
        r["qty"] = float(r["qty"])
        r["unit_price"] = float(r["unit_price"])
    return rows


@lru_cache
def receipts() -> list[dict]:
    rows = _read(config.MASTER_DIR / "goods_receipts.csv")
    for r in rows:
        r["line"] = int(r["line"])
        r["qty_received"] = float(r["qty_received"])
    return rows


def invoice_history() -> list[dict]:
    """Not cached: the ledger grows while a batch runs."""
    rows = _read(config.LEDGER_DIR / "invoice_history.csv")
    for r in rows:
        r["gross"] = float(r["gross"])
    return rows


def entity_by_vat(vat_id: str) -> dict | None:
    key = normalize_vat(vat_id)
    return next((e for e in entities() if normalize_vat(e["vat_id"]) == key), None)


def normalize_vat(vat_id: str) -> str:
    return "".join(ch for ch in (vat_id or "").upper() if ch.isalnum())


def clear_caches():
    for fn in (entities, vendors, po_lines, receipts):
        fn.cache_clear()
