"""Tests for Clopper-Pearson lower bound and eval harness (Phase 6)."""

from decimal import Decimal
import json
from pathlib import Path

from eval import compute_metrics, run_eval
from llm import LLMClient, LLMConfig
from stats import clopper_pearson_lower_bound


def test_clopper_pearson_reference_values():
    lb_300 = clopper_pearson_lower_bound(300, 300, confidence=0.95)
    assert abs(lb_300 - 0.9901) < 0.001

    lb_299 = clopper_pearson_lower_bound(299, 300, confidence=0.95)
    assert abs(lb_299 - 0.9843) < 0.001

    lb_100 = clopper_pearson_lower_bound(100, 100, confidence=0.95)
    assert abs(lb_100 - 0.9705) < 0.001


def test_compute_metrics_bad_payouts_and_error_capture():
    records = [
        {
            "invoice_id": "I1",
            "brand": "BrandA",
            "invoice_total": "1000.00",
            "expected": "HOLD_PAYMENT",
            "predicted": "MATCHED",
            "in_review_queue": False,
            "reason_codes": [],
            "latency_ms": 10.0,
            "cost_usd": "0.001",
            "scenario": "missed_hold",
        },
        {
            "invoice_id": "I2",
            "brand": "BrandA",
            "invoice_total": "2000.00",
            "expected": "MATCHED",
            "predicted": "MATCHED",
            "in_review_queue": False,
            "reason_codes": [],
            "latency_ms": 20.0,
            "cost_usd": "0.001",
            "scenario": "ok",
        },
    ]
    m = compute_metrics(records)
    assert m["bad_payouts_missed_count"] == 1
    assert m["bad_payouts_missed_rupees"] == "1000.00"
    assert m["silent_misses_count"] == 1
    assert m["error_capture_rate"] == 0.0
    assert m["claims_99_percent"] is False


def test_run_eval_on_dev_dataset_with_mock_v1_and_v2(tmp_path):
    dev_dir = Path(__file__).resolve().parent.parent / "data" / "dev"

    def mock_v1_transport(_body, _timeout):
        return {
            "choices": [{"message": {"content": json.dumps({"decision": "MATCHED", "reason_codes": [], "evidence": []})}}],
            "usage": {"prompt_tokens": 500, "completion_tokens": 50},
        }

    client = LLMClient(config=LLMConfig(model="mock-v1", cache_dir=tmp_path / "cache"), transport_fn=mock_v1_transport)
    summary = run_eval(dev_dir, results_dir=tmp_path / "results", run_v1=True, llm_client=client, label_tag="dev_smoke")
    assert summary["v1"]["sample_size"] == 100
    assert summary["v1"]["bad_payouts_missed_count"] > 0
    assert summary["v2"]["sample_size"] == 100
    assert summary["v2"]["decision_accuracy"] == 1.0
    assert summary["v2"]["bad_payouts_missed_count"] == 0
    assert (tmp_path / "results" / "dev_smoke_eval.json").exists()
