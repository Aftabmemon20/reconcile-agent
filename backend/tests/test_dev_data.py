"""Tests for synthetic dev dataset generation (Phase 3)."""

import json

from generate_dev import generate_dev_dataset
from rules import evaluate_rules
from schemas import DecisionType, GRN, Invoice, PurchaseOrder


def test_generate_dev_dataset_counts_and_policy_alignment(tmp_path):
    summary = generate_dev_dataset(seed=42, output_dir=tmp_path)
    assert summary["invoices"] == 100

    pos = {p.po_no: p for p in (PurchaseOrder.model_validate(x) for x in json.loads((tmp_path / "pos.json").read_text()))}
    grns_list = [GRN.model_validate(x) for x in json.loads((tmp_path / "grns.json").read_text())]
    invoices = [Invoice.model_validate(x) for x in json.loads((tmp_path / "invoices.json").read_text())]
    labels = {x["invoice_id"]: x for x in json.loads((tmp_path / "labels.json").read_text())}

    assert len({inv.brand for inv in invoices}) == 4
    non_matched = [x for x in labels.values() if x["expected_decision"] != DecisionType.MATCHED.value]
    assert len(non_matched) == 18

    scenarios = {x["scenario"] for x in labels.values()}
    assert "demo_120_vs_108_window_open" in scenarios
    assert "demo_120_vs_108_window_closed" in scenarios
    assert "valid_split_grn_sums_correctly" in scenarios
    assert "valid_rounding_within_tolerance" in scenarios
    assert "valid_legitimate_repeat_order" in scenarios

    # Verify rules.py agrees with every scenario-intended label
    prior: list[Invoice] = []
    accepted: list[Invoice] = []
    for inv in invoices:
        po = pos.get(inv.po_no) if inv.po_no else None
        po_grns = [g for g in grns_list if g.po_no == inv.po_no]
        dec = evaluate_rules(inv, po, po_grns, prior_invoices=prior, accepted_prior_invoices=accepted)
        expected = labels[inv.id]["expected_decision"]
        assert dec.decision.value == expected, f"{inv.id} ({labels[inv.id]['scenario']}): got {dec.decision.value}, expected {expected}"
        prior.append(inv)
        if dec.decision == DecisionType.MATCHED:
            accepted.append(inv)
