"""Typed data models shared by the pipeline, the agent and the MCP server."""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: str
    qty: float
    unit_price: float
    net: float


class Invoice(BaseModel):
    source_file: str = ""
    supplier_name: str
    supplier_country: str = Field(description="ISO 3166-1 alpha-2 country of the supplier")
    supplier_vat_id: str
    buyer_name: str
    buyer_vat_id: str
    invoice_number: str
    invoice_date: str = Field(description="YYYY-MM-DD")
    due_date: str = ""
    po_number: str = ""
    currency: str
    lines: list[LineItem]
    net_total: float
    vat_rate: float = Field(description="Percent, e.g. 21 for 21%")
    vat_amount: float
    gross_total: float
    notes: str = ""


class Status(str, Enum):
    PASS = "PASS"
    WARN = "WARN"   # needs a human look, does not block
    FAIL = "FAIL"   # blocks payment until resolved


class CheckResult(BaseModel):
    check: str
    status: Status
    message: str
    details: dict = Field(default_factory=dict)


class Decision(str, Enum):
    READY_FOR_APPROVAL = "READY_FOR_APPROVAL"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    ON_HOLD = "ON_HOLD"


class InvoiceOutcome(BaseModel):
    source_file: str
    entity_id: str | None
    vendor_id: str | None
    invoice_number: str
    gross_total: float
    currency: str
    decision: Decision
    approver: str | None
    checks: list[CheckResult]
    agent_summary: str = ""
