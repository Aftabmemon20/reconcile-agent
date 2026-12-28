"""Unit tests for deterministic rules (Phase 2), including all boundary cases."""

from datetime import date
from decimal import Decimal

from rules import (
    check_arithmetic_and_gst,
    check_duplicates,
    check_po_exists,
    check_price_and_freight,
    check_quantities,
    check_readability,
    check_sku_and_pack_size,
    check_supplier_match,
    evaluate_rules,
    normalize_invoice_no,
)
from schemas import DecisionType, GRN, GRNLineItem, Invoice, LineItem, PurchaseOrder


def _make_line(
    sku="SKU-101",
    qty=Decimal("120"),
    unit="pcs",
    pack_size=1,
    unit_price=Decimal("100.00"),
    gst_rate=Decimal("12.00"),
):
    line_total = qty * unit_price
    return LineItem(
        sku=sku,
        description="Organic Oat Milk 1L",
        pack_size=pack_size,
        qty=qty,
        unit=unit,
        unit_price=unit_price,
        gst_rate=gst_rate,
        line_total=line_total,
    )


def _make_po(**overrides):
    defaults = dict(
        po_no="PO-2026-001",
        brand="Vanaura Foods",
        supplier="GreenField Distributors Pvt Ltd",
        supplier_gstin="27AABCG1234F1Z5",
        buyer_gstin="27AAACV9999K1Z2",
        lines=[_make_line()],
        agreed_freight=Decimal("500.00"),
        delivery_window_end=date(2026, 12, 31),
    )
    defaults.update(overrides)
    return PurchaseOrder(**defaults)


def _make_invoice(**overrides):
    line = overrides.pop("line", _make_line())
    subtotal = overrides.pop("subtotal", line.line_total)
    gst_total = (subtotal * line.gst_rate / Decimal("100")).quantize(Decimal("0.01"))
    half_gst = (gst_total / Decimal("2")).quantize(Decimal("0.01"))
    freight = overrides.pop("freight", Decimal("500.00"))
    cgst = overrides.pop("cgst", half_gst)
    sgst = overrides.pop("sgst", gst_total - half_gst)
    igst = overrides.pop("igst", Decimal("0.00"))
    total = overrides.pop("total", subtotal + freight + cgst + sgst + igst)
    defaults = dict(
        id="INV-001",
        brand="Vanaura Foods",
        supplier="GreenField Distributors Pvt Ltd",
        supplier_gstin="27AABCG1234F1Z5",
        buyer_gstin="27AAACV9999K1Z2",
        invoice_no="GF/2026/001",
        date=date(2026, 12, 20),
        as_of_date=date(2026, 12, 25),
        po_no="PO-2026-001",
        lines=[line],
        freight=freight,
        cgst=cgst,
        sgst=sgst,
        igst=igst,
        subtotal=subtotal,
        total=total,
    )
    defaults.update(overrides)
    return Invoice(**defaults)


def _make_grn(grn_no="GRN-001", received=Decimal("120"), rejected=Decimal("0"), sku="SKU-101"):
    return GRN(
        grn_no=grn_no,
        po_no="PO-2026-001",
        date=date(2026, 12, 22),
        lines=[GRNLineItem(sku=sku, received_qty=received, rejected_qty=rejected)],
    )


def test_normalize_invoice_no():
    assert normalize_invoice_no("GF/2026/0001") == "GF20261"
    assert normalize_invoice_no("gf-2026-01") == "GF20261"
    assert normalize_invoice_no(" GF 2026 1 ") == "GF20261"
    assert normalize_invoice_no("000") == "0"


def test_rule1_readability_po_and_supplier():
    po = _make_po()
    unreadable = _make_invoice(is_readable=False)
    assert check_readability(unreadable)[0].reason_code == "UNREADABLE_DOCUMENT"

    no_po = _make_invoice(po_no="PO-UNKNOWN")
    assert check_po_exists(no_po, None)[0].reason_code == "MISSING_OR_UNKNOWN_PO"

    wrong_sup = _make_invoice(supplier="Other Supplier Ltd")
    assert check_supplier_match(wrong_sup, po)[0].reason_code == "SUPPLIER_MISMATCH"


def test_rule2_duplicate_and_near_duplicate():
    inv1 = _make_invoice(id="INV-001", invoice_no="GF/2026/001", date=date(2026, 12, 20))
    exact_dup = _make_invoice(id="INV-002", invoice_no="gf-2026-1", date=date(2026, 12, 28))
    assert check_duplicates(exact_dup, [inv1])[0].reason_code == "DUPLICATE_INVOICE"

    near_dup = _make_invoice(id="INV-003", invoice_no="GF/2026/009", date=date(2026, 12, 27))
    assert check_duplicates(near_dup, [inv1])[0].reason_code == "NEAR_DUPLICATE_INVOICE"

    outside_window = _make_invoice(id="INV-004", invoice_no="GF/2026/010", date=date(2026, 12, 28))
    assert check_duplicates(outside_window, [inv1]) == []


def test_rule3_arithmetic_gst_and_tax_split_boundaries():
    # Exactly at Rs 1.00 tolerance -> passes
    inv_at_tol = _make_invoice(total=Decimal("13941.00"))
    assert check_arithmetic_and_gst(inv_at_tol) == []

    # Above Rs 1.00 tolerance -> fails
    inv_over_tol = _make_invoice(total=Decimal("13941.01"))
    assert check_arithmetic_and_gst(inv_over_tol)[0].reason_code == "GRAND_TOTAL_MISMATCH"

    # Inter-state GSTINs using CGST/SGST instead of IGST -> fails
    wrong_split = _make_invoice(supplier_gstin="29AABCG1234F1Z5", buyer_gstin="27AAACV9999K1Z2")
    assert any(f.reason_code == "WRONG_TAX_SPLIT" for f in check_arithmetic_and_gst(wrong_split))

    # Inter-state with IGST -> passes
    good_igst = _make_invoice(
        supplier_gstin="29AABCG1234F1Z5",
        buyer_gstin="27AAACV9999K1Z2",
        cgst=Decimal("0.00"),
        sgst=Decimal("0.00"),
        igst=Decimal("1440.00"),
    )
    assert check_arithmetic_and_gst(good_igst) == []


def test_rule4_price_and_freight_boundaries():
    po = _make_po()
    # Exactly at Rs 0.01 tolerance -> passes
    line_at_tol = _make_line(unit_price=Decimal("100.01"))
    inv_at_tol = _make_invoice(line=line_at_tol, freight=Decimal("500.01"))
    assert check_price_and_freight(inv_at_tol, po) == []

    # Above Rs 0.01 tolerance -> fails both price and freight
    line_over = _make_line(unit_price=Decimal("100.02"))
    inv_over = _make_invoice(line=line_over, freight=Decimal("500.02"))
    codes = {f.reason_code for f in check_price_and_freight(inv_over, po)}
    assert codes == {"UNIT_PRICE_ABOVE_PO", "UNAPPROVED_FREIGHT"}


def test_rule5_sku_and_pack_size_ambiguity():
    po = _make_po()
    unknown_sku = _make_invoice(line=_make_line(sku="SKU-999"))
    assert check_sku_and_pack_size(unknown_sku, po)[0].reason_code == "AMBIGUOUS_SKU_OR_PACK_SIZE"

    # Implicit case without pack_size multiplier
    implicit_pack = _make_invoice(line=_make_line(qty=Decimal("10"), unit="case", pack_size=1))
    assert check_sku_and_pack_size(implicit_pack, po)[0].reason_code == "AMBIGUOUS_SKU_OR_PACK_SIZE"

    # Explicit case with pack_size=12 -> passes
    explicit_pack = _make_invoice(
        line=_make_line(qty=Decimal("10"), unit="case", pack_size=12, unit_price=Decimal("1200.00"))
    )
    assert check_sku_and_pack_size(explicit_pack, po) == []


def test_rule6_120_vs_108_window_open_last_day_and_closed():
    po = _make_po(delivery_window_end=date(2026, 12, 31))
    grn = _make_grn(received=Decimal("108"), rejected=Decimal("0"))

    # Last day of window -> still open -> WAIT_SECOND_GRN
    inv_last_day = _make_invoice(as_of_date=date(2026, 12, 31))
    dec_open = evaluate_rules(inv_last_day, po, [grn])
    assert dec_open.decision == DecisionType.WAIT_SECOND_GRN
    assert dec_open.reason_codes == ["SHORT_RECEIPT_WINDOW_OPEN"]

    # Day after window closes -> HOLD_PAYMENT (suggest credit note)
    inv_closed = _make_invoice(as_of_date=date(2027, 1, 1))
    dec_closed = evaluate_rules(inv_closed, po, [grn])
    assert dec_closed.decision == DecisionType.HOLD_PAYMENT
    assert dec_closed.reason_codes == ["SHORT_RECEIPT_WINDOW_CLOSED"]


def test_rule6_two_grns_rejected_units_and_second_invoice():
    po = _make_po()
    # Two GRNs: 60 + (65 - 5 rejected) = 120 accepted -> MATCHED
    grn1 = _make_grn("GRN-001", received=Decimal("60"), rejected=Decimal("0"))
    grn2 = _make_grn("GRN-002", received=Decimal("65"), rejected=Decimal("5"))
    inv1 = _make_invoice(id="INV-001", line=_make_line(qty=Decimal("70")))
    dec1 = evaluate_rules(inv1, po, [grn1, grn2])
    assert dec1.decision == DecisionType.MATCHED
    assert dec1.money_at_risk == Decimal("0.00")

    # Second invoice for remaining 50 -> 70 + 50 = 120 <= 120 -> MATCHED
    inv2 = _make_invoice(
        id="INV-002",
        invoice_no="GF/2026/002",
        date=date(2026, 12, 29),
        line=_make_line(qty=Decimal("50")),
    )
    dec2 = evaluate_rules(inv2, po, [grn1, grn2], prior_invoices=[inv1], accepted_prior_invoices=[inv1])
    assert dec2.decision == DecisionType.MATCHED

    # Second invoice for 51 -> 70 + 51 = 121 > 120 ordered -> HOLD_PAYMENT
    inv_over = _make_invoice(
        id="INV-003",
        invoice_no="GF/2026/003",
        date=date(2026, 12, 29),
        line=_make_line(qty=Decimal("51")),
    )
    dec_over = evaluate_rules(
        inv_over, po, [grn1, grn2], prior_invoices=[inv1], accepted_prior_invoices=[inv1]
    )
    assert dec_over.decision == DecisionType.HOLD_PAYMENT
    assert "OVERBILLED_BEYOND_PO" in dec_over.reason_codes


def test_precedence_first_match_wins_while_recording_all_reasons():
    po = _make_po()
    grn = _make_grn(received=Decimal("108"))
    # Supplier mismatch (precedence 1 -> NEEDS_REVIEW) + price above PO (precedence 4 -> HOLD_PAYMENT)
    bad_line = _make_line(unit_price=Decimal("105.00"))
    inv = _make_invoice(supplier="Wrong Co", line=bad_line)
    dec = evaluate_rules(inv, po, [grn])
    assert dec.decision == DecisionType.NEEDS_REVIEW
    assert "SUPPLIER_MISMATCH" in dec.reason_codes
    assert "UNIT_PRICE_ABOVE_PO" in dec.reason_codes
    assert "SHORT_RECEIPT_WINDOW_OPEN" in dec.reason_codes
