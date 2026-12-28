"""Pydantic v2 schemas for 3-way invoice reconciliation (PO, GRN, Invoice, Decision).

All monetary values use Decimal (never float). All dates use ISO 8601 (YYYY-MM-DD).
"""

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class DecisionType(str, Enum):
    """Allowed reconciliation outcomes. Never triggers payment directly."""

    MATCHED = "MATCHED"
    HOLD_PAYMENT = "HOLD_PAYMENT"
    WAIT_SECOND_GRN = "WAIT_SECOND_GRN"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class Evidence(BaseModel):
    """Structured proof for a rule finding or discrepancy."""

    model_config = ConfigDict(extra="forbid")

    document: str
    field: str
    expected: str
    actual: str
    snippet: Optional[str] = None


class LineItem(BaseModel):
    """A single line item on an Invoice or Purchase Order."""

    model_config = ConfigDict(extra="forbid")

    sku: str
    description: str
    pack_size: int = Field(default=1, ge=1)
    qty: Decimal = Field(ge=Decimal("0"))
    unit: str = "pcs"
    unit_price: Decimal = Field(ge=Decimal("0"))
    gst_rate: Decimal = Field(ge=Decimal("0"))
    line_total: Decimal = Field(ge=Decimal("0"))


class Invoice(BaseModel):
    """Supplier invoice to be reconciled against a PO and one or more GRNs."""

    model_config = ConfigDict(extra="forbid")

    id: str
    brand: str
    supplier: str
    supplier_gstin: str
    buyer_gstin: Optional[str] = None
    invoice_no: str
    date: date
    as_of_date: date
    po_no: Optional[str] = None
    lines: list[LineItem] = Field(default_factory=list)
    freight: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    cgst: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    sgst: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    igst: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    subtotal: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    total: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    is_readable: bool = True


class PurchaseOrder(BaseModel):
    """Approved Purchase Order defining agreed prices, quantities, freight, and window."""

    model_config = ConfigDict(extra="forbid")

    po_no: str
    brand: str
    supplier: str
    supplier_gstin: Optional[str] = None
    buyer_gstin: Optional[str] = None
    lines: list[LineItem]
    agreed_freight: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    delivery_window_end: date


class GRNLineItem(BaseModel):
    """Warehouse receipt line item for a SKU."""

    model_config = ConfigDict(extra="forbid")

    sku: str
    description: Optional[str] = None
    pack_size: int = Field(default=1, ge=1)
    unit: str = "pcs"
    received_qty: Decimal = Field(ge=Decimal("0"))
    rejected_qty: Decimal = Field(default=Decimal("0"), ge=Decimal("0"))
    remarks: Optional[str] = None


class GRN(BaseModel):
    """Goods Receipt Note recorded by the warehouse against a PO."""

    model_config = ConfigDict(extra="forbid")

    grn_no: str
    po_no: str
    date: date
    lines: list[GRNLineItem]
    remarks: Optional[str] = None


class Decision(BaseModel):
    """Final reconciliation decision and audit metadata for an invoice."""

    model_config = ConfigDict(extra="forbid")

    invoice_id: str
    decision: DecisionType
    reason_codes: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    money_at_risk: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    in_review_queue: bool = False
    queue_reasons: list[str] = Field(default_factory=list)
