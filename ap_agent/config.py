"""Central configuration: paths, tolerances, approval matrix, model."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("AP_AGENT_ROOT", Path(__file__).resolve().parent.parent))
DATA_DIR = ROOT / "data"
MASTER_DIR = DATA_DIR / "master"
INBOX_DIR = DATA_DIR / "inbox"
LEDGER_DIR = DATA_DIR / "ledger"
OUTPUT_DIR = ROOT / "output"

# Model used by the agent. Override with AP_AGENT_MODEL.
MODEL = os.environ.get("AP_AGENT_MODEL", "claude-sonnet-5-5")

# Matching tolerances
PRICE_TOLERANCE_PCT = 2.0      # unit price may exceed PO by up to 2%
QTY_TOLERANCE = 0              # invoiced qty may not exceed received qty
AMOUNT_ROUNDING_TOLERANCE = 0.02  # EUR, for VAT and total arithmetic

# Duplicate detection
DUPLICATE_WINDOW_DAYS = 7      # same vendor + same gross within N days = possible duplicate

# Approval matrix (gross amount, entity currency): first matching row wins
APPROVAL_MATRIX = [
    (5_000, "Budget owner"),
    (25_000, "Finance manager"),
    (float("inf"), "CFO"),
]
NON_PO_APPROVER = "Budget owner + Finance manager"
