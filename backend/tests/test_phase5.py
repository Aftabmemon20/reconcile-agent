"""Tests for llm.py, matcher.py (v1 & v2), and router.py (Phase 5)."""

from datetime import date
from decimal import Decimal
import json

from llm import LLMClient, LLMConfig
from matcher import match_v1, match_v2
from router import RouterConfig, draw_audit_sample, route_decision
from schemas import Decision, DecisionType, GRN, GRNLineItem, Invoice, LineItem, PurchaseOrder


def _sample_po():
    return PurchaseOrder(
        po_no="PO-500",
        brand="Vanaura Foods",
        supplier="GreenField Distributors Pvt Ltd",
        supplier_gstin="27AABCG1234F1Z5",
        buyer_gstin="27AAACV9999K1Z2",
        lines=[
            LineItem(
                sku="SKU-101",
                description="Organic Oat Milk 1L",
                pack_size=1,
                qty=Decimal("100"),
                unit="pcs",
                unit_price=Decimal("100.00"),
                gst_rate=Decimal("12.00"),
                line_total=Decimal("10000.00"),
            )
        ],
        agreed_freight=Decimal("500.00"),
        delivery_window_end=date(2026, 12, 31),
    )


def _sample_invoice(total_override=None, sku="SKU-101"):
    line = LineItem(
        sku=sku,
        description="Organic Oat Milk 1L",
        pack_size=1,
        qty=Decimal("100"),
        unit="pcs",
        unit_price=Decimal("100.00"),
        gst_rate=Decimal("12.00"),
        line_total=Decimal("10000.00"),
    )
    return Invoice(
        id="INV-500",
        brand="Vanaura Foods",
        supplier="GreenField Distributors Pvt Ltd",
        supplier_gstin="27AABCG1234F1Z5",
        buyer_gstin="27AAACV9999K1Z2",
        invoice_no="GF/500",
        date=date(2026, 12, 20),
        as_of_date=date(2026, 12, 22),
        po_no="PO-500",
        lines=[line],
        freight=Decimal("500.00"),
        cgst=Decimal("600.00"),
        sgst=Decimal("600.00"),
        igst=Decimal("0.00"),
        subtotal=Decimal("10000.00"),
        total=total_override or Decimal("11700.00"),
    )


def test_llm_client_retries_and_caches_on_disk(tmp_path):
    calls = {"count": 0}

    def flaky_transport(_body, _timeout):
        calls["count"] += 1
        if calls["count"] == 1:
            raise TimeoutError("simulated timeout")
        return {
            "choices": [{"message": {"content": '{"ok": true}'}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        }

    cfg = LLMConfig(model="test-model", cache_dir=tmp_path, max_retries=2)
    client = LLMClient(config=cfg, transport_fn=flaky_transport)

    r1 = client.complete_json("sys", "user", tag="t1")
    assert r1.cached is False
    assert r1.input_tokens == 100
    assert calls["count"] == 2  # 1 failure + 1 retry

    # Second identical call hits disk cache without calling transport
    r2 = client.complete_json("sys", "user", tag="t1")
    assert r2.cached is True
    assert calls["count"] == 2


def test_matcher_v1_and_v2_and_two_pass_disagreement(tmp_path):
    def mock_transport(body, _timeout):
        sys_msg = body["messages"][0]["content"]
        if "accounts payable reconciliation agent" in sys_msg:
            content = json.dumps({"decision": "MATCHED", "reason_codes": [], "evidence": []})
        elif "Map the invoice line item" in sys_msg:
            content = json.dumps({"mapped_sku": "SKU-101", "best_score": 0.90, "second_best_score": 0.40})
        elif "Independently verify which PO SKU" in sys_msg:
            content = json.dumps({"mapped_sku": "SKU-999", "best_score": 0.85, "second_best_score": 0.80})
        elif "Classify warehouse GRN remarks" in sys_msg:
            content = json.dumps({"status": "COMPLETE"})
        else:
            content = json.dumps({"status": "COMPLETE"})
        return {"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 50, "completion_tokens": 10}}

    client = LLMClient(config=LLMConfig(model="test-model", cache_dir=tmp_path), transport_fn=mock_transport)
    po = _sample_po()
    grn = GRN(grn_no="GRN-500", po_no="PO-500", date=date(2026, 12, 21), lines=[GRNLineItem(sku="SKU-101", received_qty=Decimal("100"))])

    v1_res = match_v1(_sample_invoice(), po, [grn], [], client)
    assert v1_res.decision.decision == DecisionType.MATCHED

    # Unresolved SKU where Pass A and Pass B disagree -> stays NEEDS_REVIEW and flags passes_disagree
    v2_res = match_v2(_sample_invoice(sku="ALT-SKU"), po, [grn], [], [], llm_client=client)
    assert v2_res.passes_disagree is True
    assert v2_res.decision.decision == DecisionType.NEEDS_REVIEW


def test_router_triggers_and_25_percent_audit_sample():
    cfg = RouterConfig(
        amount_threshold=Decimal("100000.00"),
        sku_margin_threshold=Decimal("0.15"),
        known_suppliers={"GreenField Distributors Pvt Ltd"},
        known_layouts={"layout_1"},
    )
    inv_high = _sample_invoice(total_override=Decimal("150000.00"))
    dec_matched = Decision(invoice_id=inv_high.id, decision=DecisionType.MATCHED)
    routed = route_decision(dec_matched, inv_high, config=cfg, layout="layout_1")
    assert routed.in_review_queue is True
    assert "HIGH_AMOUNT" in routed.queue_reasons

    # Low SKU margin + new supplier + new layout
    inv_new = _sample_invoice().model_copy(update={"supplier": "Brand New Co"})
    routed2 = route_decision(
        dec_matched,
        inv_new,
        config=cfg,
        sku_margin=Decimal("0.05"),
        layout="layout_99",
    )
    assert set(routed2.queue_reasons) >= {"LOW_SKU_MARGIN", "NEW_SUPPLIER", "NEW_LAYOUT"}

    # Seeded 2.5% audit sample from 80 unqueued invoices -> exactly 2
    unqueued = [Decision(invoice_id=f"INV-{i:03d}", decision=DecisionType.MATCHED, in_review_queue=False) for i in range(80)]
    queued = [Decision(invoice_id="INV-Q", decision=DecisionType.HOLD_PAYMENT, in_review_queue=True)]
    sample = draw_audit_sample(unqueued + queued, sample_rate=0.025, seed=42)
    assert len(sample) == 2
    assert "INV-Q" not in sample
