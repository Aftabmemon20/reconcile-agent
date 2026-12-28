"""Seeded synthetic development dataset generator (Phase 3).

Generates 100 invoices across 4 invented brands with POs, GRNs, and ground-truth
labels derived directly from the intended scenario per policy.md (never from rules.py).
"""

from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import random

from schemas import DecisionType, GRN, GRNLineItem, Invoice, LineItem, PurchaseOrder

DATA_DIR = Path(__file__).resolve().parent / "data" / "dev"

BRANDS = [
    {"name": "Vanaura Foods", "gstin": "27AAACV9999K1Z2"},
    {"name": "Kaveri Botanics", "gstin": "29AAACK8888M1Z4"},
    {"name": "Solis Homecare", "gstin": "07AAACS7777P1Z1"},
    {"name": "Noor Pantry", "gstin": "24AAACN6666Q1Z9"},
]

SUPPLIERS = [
    {"name": "GreenField Distributors Pvt Ltd", "gstin": "27AABCG1234F1Z5"},
    {"name": "Deccan Spice & Grain Co", "gstin": "29AABCD5678G1Z3"},
    {"name": "Indus Packaging Works", "gstin": "07AABCI4321H1Z8"},
    {"name": "Saffron Ridge Exports", "gstin": "27AABCS9876J1Z1"},
]

CATALOG = [
    ("SKU-101", "Organic Oat Milk 1L", Decimal("100.00"), Decimal("12.00"), 12),
    ("SKU-102", "Cold Pressed Sesame Oil 500ml", Decimal("220.00"), Decimal("5.00"), 6),
    ("SKU-103", "Roasted Almond Butter 250g", Decimal("340.00"), Decimal("12.00"), 12),
    ("SKU-104", "Himalayan Pink Salt 1kg", Decimal("85.00"), Decimal("5.00"), 20),
    ("SKU-105", "Bamboo Dish Scrub Pack", Decimal("60.00"), Decimal("18.00"), 24),
    ("SKU-106", "Herbal Vetiver Mist 200ml", Decimal("195.00"), Decimal("18.00"), 12),
]


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"))


def _compute_taxes(
    subtotal: Decimal,
    gst_amount: Decimal,
    supplier_gstin: str,
    buyer_gstin: str,
) -> tuple[Decimal, Decimal, Decimal]:
    if supplier_gstin[:2] == buyer_gstin[:2]:
        half = _q2(gst_amount / Decimal("2"))
        return half, _q2(gst_amount - half), Decimal("0.00")
    return Decimal("0.00"), Decimal("0.00"), _q2(gst_amount)


def _make_line(sku: str, desc: str, qty: Decimal, unit: str, pack_size: int, unit_price: Decimal, gst_rate: Decimal) -> LineItem:
    return LineItem(
        sku=sku,
        description=desc,
        pack_size=pack_size,
        qty=qty,
        unit=unit,
        unit_price=unit_price,
        gst_rate=gst_rate,
        line_total=_q2(qty * unit_price),
    )


def generate_dev_dataset(seed: int = 42, output_dir: Path = DATA_DIR) -> dict:
    """Generate 100 synthetic dev invoices, POs, GRNs, and scenario-based labels."""
    rng = random.Random(seed)
    output_dir.mkdir(parents=True, exist_ok=True)

    pos: list[PurchaseOrder] = []
    grns: list[GRN] = []
    invoices: list[Invoice] = []
    labels: list[dict] = []

    base_date = date(2026, 11, 1)

    def add_record(
        inv: Invoice,
        po: PurchaseOrder | None,
        po_grns: list[GRN],
        expected_decision: DecisionType,
        scenario: str,
    ) -> None:
        if po is not None and all(existing.po_no != po.po_no for existing in pos):
            pos.append(po)
        for g in po_grns:
            if all(existing.grn_no != g.grn_no for existing in grns):
                grns.append(g)
        invoices.append(inv)
        labels.append(
            {
                "invoice_id": inv.id,
                "expected_decision": expected_decision.value,
                "scenario": scenario,
            }
        )

    # --- 1. Planted 18 exceptions (including both 120 vs 108 demo cases) ---
    # Case 1: 120 vs 108 (window OPEN) -> WAIT_SECOND_GRN
    b0, s0 = BRANDS[0], SUPPLIERS[0]
    po1 = PurchaseOrder(
        po_no="PO-DEV-001",
        brand=b0["name"],
        supplier=s0["name"],
        supplier_gstin=s0["gstin"],
        buyer_gstin=b0["gstin"],
        lines=[_make_line("SKU-101", "Organic Oat Milk 1L", Decimal("120"), "pcs", 1, Decimal("100.00"), Decimal("12.00"))],
        agreed_freight=Decimal("500.00"),
        delivery_window_end=date(2026, 11, 30),
    )
    grn1 = GRN(
        grn_no="GRN-DEV-001",
        po_no="PO-DEV-001",
        date=date(2026, 11, 18),
        lines=[GRNLineItem(sku="SKU-101", received_qty=Decimal("108"), rejected_qty=Decimal("0"), remarks="12 units short on truck 1")],
    )
    inv1_line = _make_line("SKU-101", "Organic Oat Milk 1L", Decimal("120"), "pcs", 1, Decimal("100.00"), Decimal("12.00"))
    cgst, sgst, igst = _compute_taxes(inv1_line.line_total, Decimal("1440.00"), s0["gstin"], b0["gstin"])
    inv1 = Invoice(
        id="INV-DEV-001",
        brand=b0["name"],
        supplier=s0["name"],
        supplier_gstin=s0["gstin"],
        buyer_gstin=b0["gstin"],
        invoice_no="GF/2026/001",
        date=date(2026, 11, 17),
        as_of_date=date(2026, 11, 22),
        po_no="PO-DEV-001",
        lines=[inv1_line],
        freight=Decimal("500.00"),
        cgst=cgst,
        sgst=sgst,
        igst=igst,
        subtotal=inv1_line.line_total,
        total=inv1_line.line_total + Decimal("500.00") + cgst + sgst + igst,
    )
    add_record(inv1, po1, [grn1], DecisionType.WAIT_SECOND_GRN, "demo_120_vs_108_window_open")

    # Case 2: 120 vs 108 (window CLOSED) -> HOLD_PAYMENT
    po2 = PurchaseOrder(
        po_no="PO-DEV-002",
        brand=b0["name"],
        supplier=s0["name"],
        supplier_gstin=s0["gstin"],
        buyer_gstin=b0["gstin"],
        lines=[_make_line("SKU-101", "Organic Oat Milk 1L", Decimal("120"), "pcs", 1, Decimal("100.00"), Decimal("12.00"))],
        agreed_freight=Decimal("500.00"),
        delivery_window_end=date(2026, 11, 20),
    )
    grn2 = GRN(
        grn_no="GRN-DEV-002",
        po_no="PO-DEV-002",
        date=date(2026, 11, 18),
        lines=[GRNLineItem(sku="SKU-101", received_qty=Decimal("108"), rejected_qty=Decimal("0"), remarks="Final delivery received")],
    )
    inv2 = inv1.model_copy(
        update={
            "id": "INV-DEV-002",
            "invoice_no": "GF/2026/002",
            "po_no": "PO-DEV-002",
            "as_of_date": date(2026, 11, 25),
        }
    )
    add_record(inv2, po2, [grn2], DecisionType.HOLD_PAYMENT, "demo_120_vs_108_window_closed")

    # Helper to build standard PO + Invoice + GRN for remaining scenarios
    def std_bundle(idx: int, brand_idx: int, sup_idx: int, cat_idx: int, qty: int, window_end: date, as_of: date):
        b = BRANDS[brand_idx]
        s = SUPPLIERS[sup_idx]
        sku, desc, price, gst_rate, _ = CATALOG[cat_idx]
        po_no = f"PO-DEV-{idx:03d}"
        line = _make_line(sku, desc, Decimal(qty), "pcs", 1, price, gst_rate)
        po = PurchaseOrder(
            po_no=po_no,
            brand=b["name"],
            supplier=s["name"],
            supplier_gstin=s["gstin"],
            buyer_gstin=b["gstin"],
            lines=[line],
            agreed_freight=Decimal("400.00"),
            delivery_window_end=window_end,
        )
        grn = GRN(
            grn_no=f"GRN-DEV-{idx:03d}",
            po_no=po_no,
            date=as_of - timedelta(days=1),
            lines=[GRNLineItem(sku=sku, received_qty=Decimal(qty), rejected_qty=Decimal("0"))],
        )
        gst_amt = _q2(line.line_total * gst_rate / Decimal("100"))
        c, sg, ig = _compute_taxes(line.line_total, gst_amt, s["gstin"], b["gstin"])
        inv = Invoice(
            id=f"INV-DEV-{idx:03d}",
            brand=b["name"],
            supplier=s["name"],
            supplier_gstin=s["gstin"],
            buyer_gstin=b["gstin"],
            invoice_no=f"INV/{idx:04d}",
            date=as_of - timedelta(days=2),
            as_of_date=as_of,
            po_no=po_no,
            lines=[line],
            freight=Decimal("400.00"),
            cgst=c,
            sgst=sg,
            igst=ig,
            subtotal=line.line_total,
            total=line.line_total + Decimal("400.00") + c + sg + ig,
        )
        return po, grn, inv

    # Case 3: Split GRN still short, window open -> WAIT_SECOND_GRN
    po3, _, inv3 = std_bundle(3, 1, 1, 1, 200, date(2026, 12, 10), date(2026, 12, 5))
    grn3a = GRN(grn_no="GRN-DEV-003A", po_no="PO-DEV-003", date=date(2026, 12, 2), lines=[GRNLineItem(sku="SKU-102", received_qty=Decimal("100"))])
    grn3b = GRN(grn_no="GRN-DEV-003B", po_no="PO-DEV-003", date=date(2026, 12, 4), lines=[GRNLineItem(sku="SKU-102", received_qty=Decimal("50"))])
    add_record(inv3, po3, [grn3a, grn3b], DecisionType.WAIT_SECOND_GRN, "split_grn_short_window_open")

    # Case 4: Rejected units cause short accepted qty, window closed -> HOLD_PAYMENT
    po4, _, inv4 = std_bundle(4, 2, 2, 2, 100, date(2026, 11, 20), date(2026, 11, 25))
    grn4 = GRN(grn_no="GRN-DEV-004", po_no="PO-DEV-004", date=date(2026, 11, 19), lines=[GRNLineItem(sku="SKU-103", received_qty=Decimal("100"), rejected_qty=Decimal("10"), remarks="10 damaged jars")])
    add_record(inv4, po4, [grn4], DecisionType.HOLD_PAYMENT, "rejected_units_window_closed")

    # Case 5: Overbilled beyond PO -> HOLD_PAYMENT
    po5, grn5, inv5 = std_bundle(5, 3, 3, 3, 100, date(2026, 12, 15), date(2026, 11, 25))
    over_line = _make_line("SKU-104", "Himalayan Pink Salt 1kg", Decimal("110"), "pcs", 1, Decimal("85.00"), Decimal("5.00"))
    c5, s5, i5 = _compute_taxes(over_line.line_total, _q2(over_line.line_total * Decimal("0.05")), SUPPLIERS[3]["gstin"], BRANDS[3]["gstin"])
    inv5 = inv5.model_copy(update={"lines": [over_line], "subtotal": over_line.line_total, "cgst": c5, "sgst": s5, "igst": i5, "total": over_line.line_total + Decimal("400.00") + c5 + s5 + i5})
    add_record(inv5, po5, [grn5], DecisionType.HOLD_PAYMENT, "overbilled_beyond_po")

    # Case 6: Unit price creep (large) -> HOLD_PAYMENT
    po6, grn6, inv6 = std_bundle(6, 0, 0, 0, 80, date(2026, 12, 15), date(2026, 11, 20))
    l6 = _make_line("SKU-101", "Organic Oat Milk 1L", Decimal("80"), "pcs", 1, Decimal("104.00"), Decimal("12.00"))
    c6, s6, i6 = _compute_taxes(l6.line_total, _q2(l6.line_total * Decimal("0.12")), SUPPLIERS[0]["gstin"], BRANDS[0]["gstin"])
    inv6 = inv6.model_copy(update={"lines": [l6], "subtotal": l6.line_total, "cgst": c6, "sgst": s6, "igst": i6, "total": l6.line_total + Decimal("400.00") + c6 + s6 + i6})
    add_record(inv6, po6, [grn6], DecisionType.HOLD_PAYMENT, "unit_price_creep_large")

    # Case 7: Unit price creep (just above Rs 0.01 tolerance) -> HOLD_PAYMENT
    po7, grn7, inv7 = std_bundle(7, 1, 1, 1, 50, date(2026, 12, 15), date(2026, 11, 20))
    l7 = _make_line("SKU-102", "Cold Pressed Sesame Oil 500ml", Decimal("50"), "pcs", 1, Decimal("220.05"), Decimal("5.00"))
    c7, s7, i7 = _compute_taxes(l7.line_total, _q2(l7.line_total * Decimal("0.05")), SUPPLIERS[1]["gstin"], BRANDS[1]["gstin"])
    inv7 = inv7.model_copy(update={"lines": [l7], "subtotal": l7.line_total, "cgst": c7, "sgst": s7, "igst": i7, "total": l7.line_total + Decimal("400.00") + c7 + s7 + i7})
    add_record(inv7, po7, [grn7], DecisionType.HOLD_PAYMENT, "unit_price_creep_subtle")

    # Case 8: Exact duplicate (normalized invoice_no) of INV-DEV-008A -> HOLD_PAYMENT
    po8, grn8, inv8a = std_bundle(8, 2, 2, 4, 60, date(2026, 12, 15), date(2026, 11, 20))
    add_record(inv8a, po8, [grn8], DecisionType.MATCHED, "valid_original_for_dup")
    inv8_dup = inv8a.model_copy(update={"id": "INV-DEV-009", "invoice_no": "inv-0008"})
    add_record(inv8_dup, po8, [], DecisionType.HOLD_PAYMENT, "exact_duplicate_normalized")

    # Case 9: Near-duplicate (within 7 days, same PO/amount/lines, new invoice_no) -> HOLD_PAYMENT
    inv8_near = inv8a.model_copy(update={"id": "INV-DEV-010", "invoice_no": "INV/0008-R", "date": inv8a.date + timedelta(days=3)})
    add_record(inv8_near, po8, [], DecisionType.HOLD_PAYMENT, "near_duplicate_within_7_days")

    # Case 10: GST drift (> Rs 1.00) -> HOLD_PAYMENT
    po11, grn11, inv11 = std_bundle(11, 0, 1, 2, 40, date(2026, 12, 15), date(2026, 11, 22))
    inv11 = inv11.model_copy(update={"igst": inv11.igst + Decimal("25.00"), "total": inv11.total + Decimal("25.00")})
    add_record(inv11, po11, [grn11], DecisionType.HOLD_PAYMENT, "gst_drift")

    # Case 11: Grand total arithmetic drift (> Rs 1.00) -> HOLD_PAYMENT
    po12, grn12, inv12 = std_bundle(12, 1, 0, 3, 90, date(2026, 12, 15), date(2026, 11, 22))
    inv12 = inv12.model_copy(update={"total": inv12.total + Decimal("15.00")})
    add_record(inv12, po12, [grn12], DecisionType.HOLD_PAYMENT, "arithmetic_total_drift")

    # Case 12: Wrong CGST/SGST vs IGST split -> HOLD_PAYMENT
    po13, grn13, inv13 = std_bundle(13, 1, 0, 0, 50, date(2026, 12, 15), date(2026, 11, 22))  # 29 vs 27 (inter-state)
    half13 = _q2(inv13.igst / Decimal("2"))
    inv13 = inv13.model_copy(update={"cgst": half13, "sgst": inv13.igst - half13, "igst": Decimal("0.00")})
    add_record(inv13, po13, [grn13], DecisionType.HOLD_PAYMENT, "wrong_tax_split")

    # Case 13: Unapproved freight -> HOLD_PAYMENT
    po14, grn14, inv14 = std_bundle(14, 2, 2, 5, 45, date(2026, 12, 15), date(2026, 11, 22))
    inv14 = inv14.model_copy(update={"freight": Decimal("1150.00"), "total": inv14.total + Decimal("750.00")})
    add_record(inv14, po14, [grn14], DecisionType.HOLD_PAYMENT, "unapproved_freight")

    # Case 14: SKU substitution -> NEEDS_REVIEW
    po15, grn15, inv15 = std_bundle(15, 3, 3, 0, 60, date(2026, 12, 15), date(2026, 11, 22))
    sub_line = inv15.lines[0].model_copy(update={"sku": "SKU-999", "description": "Almond Milk Unsweetened 1L"})
    inv15 = inv15.model_copy(update={"lines": [sub_line]})
    add_record(inv15, po15, [grn15], DecisionType.NEEDS_REVIEW, "sku_substitution")

    # Case 15: Ambiguous pack-size substitution -> NEEDS_REVIEW
    po16, grn16, inv16 = std_bundle(16, 0, 0, 4, 120, date(2026, 12, 15), date(2026, 11, 22))
    ambig_line = _make_line("SKU-105", "Bamboo Dish Scrub Pack", Decimal("5"), "case", 1, Decimal("1440.00"), Decimal("18.00"))
    c16, s16, i16 = _compute_taxes(ambig_line.line_total, _q2(ambig_line.line_total * Decimal("0.18")), SUPPLIERS[0]["gstin"], BRANDS[0]["gstin"])
    inv16 = inv16.model_copy(update={"lines": [ambig_line], "subtotal": ambig_line.line_total, "cgst": c16, "sgst": s16, "igst": i16, "total": ambig_line.line_total + Decimal("400.00") + c16 + s16 + i16})
    add_record(inv16, po16, [grn16], DecisionType.NEEDS_REVIEW, "ambiguous_pack_size")

    # Case 16: Invalid / unknown PO -> NEEDS_REVIEW
    _, _, inv17 = std_bundle(17, 1, 1, 1, 30, date(2026, 12, 15), date(2026, 11, 22))
    inv17 = inv17.model_copy(update={"po_no": "PO-UNKNOWN-999"})
    add_record(inv17, None, [], DecisionType.NEEDS_REVIEW, "invalid_po")

    # Case 17: Supplier mismatch -> NEEDS_REVIEW
    po18, grn18, inv18 = std_bundle(18, 2, 2, 2, 40, date(2026, 12, 15), date(2026, 11, 22))
    inv18 = inv18.model_copy(update={"supplier": "Rogue Traders LLP"})
    add_record(inv18, po18, [grn18], DecisionType.NEEDS_REVIEW, "supplier_mismatch")

    # Case 18: Unreadable document -> NEEDS_REVIEW
    po19, grn19, inv19 = std_bundle(19, 3, 3, 5, 25, date(2026, 12, 15), date(2026, 11, 22))
    inv19 = inv19.model_copy(update={"is_readable": False})
    add_record(inv19, po19, [grn19], DecisionType.NEEDS_REVIEW, "unreadable_document")

    # --- 2. Tricky but valid MATCHED invoices ---
    # 20: Rounding within Rs 1.00 tolerance (+0.45)
    po20, grn20, inv20 = std_bundle(20, 0, 0, 1, 37, date(2026, 12, 20), date(2026, 11, 24))
    inv20 = inv20.model_copy(update={"total": inv20.total + Decimal("0.45")})
    add_record(inv20, po20, [grn20], DecisionType.MATCHED, "valid_rounding_within_tolerance")

    # 21: Split GRN that sums correctly (70 + 50 = 120)
    po21, _, inv21 = std_bundle(21, 1, 1, 0, 120, date(2026, 12, 20), date(2026, 11, 24))
    grn21a = GRN(grn_no="GRN-DEV-021A", po_no="PO-DEV-021", date=date(2026, 11, 21), lines=[GRNLineItem(sku="SKU-101", received_qty=Decimal("70"))])
    grn21b = GRN(grn_no="GRN-DEV-021B", po_no="PO-DEV-021", date=date(2026, 11, 23), lines=[GRNLineItem(sku="SKU-101", received_qty=Decimal("50"))])
    add_record(inv21, po21, [grn21a, grn21b], DecisionType.MATCHED, "valid_split_grn_sums_correctly")

    # 22: Legitimate repeat order (>7 days later, different PO)
    po22, grn22, inv22 = std_bundle(22, 2, 2, 4, 60, date(2026, 12, 30), date(2026, 12, 5))
    inv22 = inv22.model_copy(update={"date": inv8a.date + timedelta(days=15)})
    add_record(inv22, po22, [grn22], DecisionType.MATCHED, "valid_legitimate_repeat_order")

    # 23: High-value valid invoice (> Rs 1,00,000)
    po23, grn23, inv23 = std_bundle(23, 0, 3, 2, 400, date(2026, 12, 30), date(2026, 11, 26))
    add_record(inv23, po23, [grn23], DecisionType.MATCHED, "valid_high_value_above_1lakh")

    # --- 3. Fill remaining invoices to reach exactly 100 ---
    idx = 24
    while len(invoices) < 100:
        b_idx = rng.randrange(len(BRANDS))
        s_idx = rng.randrange(len(SUPPLIERS))
        c_idx = rng.randrange(len(CATALOG))
        qty = rng.randint(20, 150)
        as_of = base_date + timedelta(days=rng.randint(10, 40))
        window_end = as_of + timedelta(days=rng.randint(5, 20))
        po_n, grn_n, inv_n = std_bundle(idx, b_idx, s_idx, c_idx, qty, window_end, as_of)
        add_record(inv_n, po_n, [grn_n], DecisionType.MATCHED, "valid_standard")
        idx += 1

    # Write JSON files
    (output_dir / "pos.json").write_text(json.dumps([p.model_dump(mode="json") for p in pos], indent=2), encoding="utf-8")
    (output_dir / "grns.json").write_text(json.dumps([g.model_dump(mode="json") for g in grns], indent=2), encoding="utf-8")
    (output_dir / "invoices.json").write_text(json.dumps([i.model_dump(mode="json") for i in invoices], indent=2), encoding="utf-8")
    (output_dir / "labels.json").write_text(json.dumps(labels, indent=2), encoding="utf-8")

    return {"pos": len(pos), "grns": len(grns), "invoices": len(invoices), "labels": len(labels)}


if __name__ == "__main__":
    summary = generate_dev_dataset()
    print(f"Generated dev dataset: {summary}")
