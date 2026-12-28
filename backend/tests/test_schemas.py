"""Unit tests for schemas.py (Phase 1)."""

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from schemas import (
    Decision,
    DecisionType,
    Evidence,
    GRN,
    GRNLineItem,
    Invoice,
    LineItem,
    PurchaseOrder,
)


def test_line_item_uses_decimal_and_validates():
    item = LineItem(
        sku="SKU-101",
        description="Organic Oat Milk 1L",
        pack_size=12,
        qty=Decimal("10"),
        unit="case",
        unit_price=Decimal("1200.00"),
        gst_rate=Decimal("12.00"),
        line_total=Decimal("12000.00"),
    )
    assert item.unit_price == Decimal("1200.00")
    assert item.pack_size == 12


def test_invoice_and_po_and_grn_roundtrip_json():
    line = LineItem(
        sku="SKU-101",
        description="Organic Oat Milk 1L",
        pack_size=1,
        qty=Decimal("120"),
        unit="pcs",
        unit_price=Decimal("100.00"),
        gst_rate=Decimal("12.00"),
        line_total=Decimal("12000.00"),
    )
    po = PurchaseOrder(
        po_no="PO-2026-001",
        brand="Vanaura Foods",
        supplier="GreenField Distributors Pvt Ltd",
        supplier_gstin="27AABCG1234F1Z5",
        buyer_gstin="27AAACV9999K1Z2",
        lines=[line],
        agreed_freight=Decimal("500.00"),
        delivery_window_end=date(2026, 12, 31),
    )
    inv = Invoice(
        id="INV-001",
        brand="Vanaura Foods",
        supplier="GreenField Distributors Pvt Ltd",
        supplier_gstin="27AABCG1234F1Z5",
        buyer_gstin="27AAACV9999K1Z2",
        invoice_no="GF/2026/001",
        date=date(2026, 12, 20),
        as_of_date=date(2026, 12, 22),
        po_no="PO-2026-001",
        lines=[line],
        freight=Decimal("500.00"),
        cgst=Decimal("720.00"),
        sgst=Decimal("720.00"),
        igst=Decimal("0.00"),
        subtotal=Decimal("12000.00"),
        total=Decimal("13940.00"),
    )
    grn = GRN(
        grn_no="GRN-001",
        po_no="PO-2026-001",
        date=date(2026, 12, 21),
        lines=[
            GRNLineItem(
                sku="SKU-101",
                received_qty=Decimal("108"),
                rejected_qty=Decimal("0"),
                remarks="12 units pending next truck",
            )
        ],
    )

    dumped = inv.model_dump_json()
    reloaded = Invoice.model_validate_json(dumped)
    assert reloaded == inv
    assert reloaded.as_of_date == date(2026, 12, 22)
    assert po.agreed_freight == Decimal("500.00")
    assert grn.lines[0].received_qty == Decimal("108")


def test_decision_schema_and_forbid_extra():
    dec = Decision(
        invoice_id="INV-001",
        decision=DecisionType.WAIT_SECOND_GRN,
        reason_codes=["SHORT_RECEIPT_WINDOW_OPEN"],
        evidence=[
            Evidence(
                document="GRN-001",
                field="received_qty",
                expected="120",
                actual="108",
            )
        ],
        money_at_risk=Decimal("13940.00"),
        in_review_queue=True,
        queue_reasons=["DECISION_NOT_MATCHED"],
    )
    assert dec.decision == DecisionType.WAIT_SECOND_GRN
    assert dec.money_at_risk == Decimal("13940.00")

    with pytest.raises(ValidationError):
        Decision(
            invoice_id="INV-001",
            decision=DecisionType.MATCHED,
            unexpected_field="nope",
        )
