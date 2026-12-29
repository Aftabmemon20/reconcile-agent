"""Evaluation harness running v1 and v2 on a frozen dataset and writing results/*.json (Phase 6)."""

import argparse
from collections import defaultdict
from decimal import Decimal
import json
import math
from pathlib import Path
from typing import Optional

from llm import LLMClient
from matcher import MatchMetadata, match_v1, match_v2
from router import RouterConfig, draw_audit_sample, route_decision
from schemas import Decision, DecisionType, GRN, Invoice, PurchaseOrder
from stats import clopper_pearson_lower_bound

BACKEND_DIR = Path(__file__).resolve().parent
RESULTS_DIR = BACKEND_DIR / "results"


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    sorted_vals = sorted(values)
    idx = max(0, math.ceil(0.95 * len(sorted_vals)) - 1)
    return round(sorted_vals[idx], 2)


def compute_metrics(
    records: list[dict],
    audit_seed: int = 42,
) -> dict:
    """Compute all required evaluation metrics from prediction records."""
    n = len(records)
    if n == 0:
        raise ValueError("Cannot compute metrics on empty dataset")

    correct = sum(1 for r in records if r["predicted"] == r["expected"])
    accuracy = correct / n
    lower_bound = clopper_pearson_lower_bound(correct, n, confidence=0.95)

    bad_payout_types = {DecisionType.HOLD_PAYMENT.value, DecisionType.WAIT_SECOND_GRN.value}
    bad_payouts = [
        r for r in records
        if r["expected"] in bad_payout_types and r["predicted"] == DecisionType.MATCHED.value
    ]
    bad_payouts_rupees = sum((Decimal(r["invoice_total"]) for r in bad_payouts), Decimal("0.00"))

    wrong = [r for r in records if r["predicted"] != r["expected"]]
    captured_errors = [r for r in wrong if r["in_review_queue"]]
    silent_misses = [r for r in wrong if not r["in_review_queue"]]

    queued_count = sum(1 for r in records if r["in_review_queue"])
    decisions_objs = [
        Decision(
            invoice_id=r["invoice_id"],
            decision=DecisionType(r["predicted"]),
            in_review_queue=r["in_review_queue"],
        )
        for r in records
    ]
    audit_sample = draw_audit_sample(decisions_objs, sample_rate=0.025, seed=audit_seed)

    # Precision and recall per decision class
    per_class: dict[str, dict[str, float | int]] = {}
    for dt in DecisionType:
        cls = dt.value
        tp = sum(1 for r in records if r["predicted"] == cls and r["expected"] == cls)
        fp = sum(1 for r in records if r["predicted"] == cls and r["expected"] != cls)
        fn = sum(1 for r in records if r["predicted"] != cls and r["expected"] == cls)
        precision = round(tp / (tp + fp), 4) if (tp + fp) else 0.0
        recall = round(tp / (tp + fn), 4) if (tp + fn) else 0.0
        per_class[cls] = {
            "support": tp + fn,
            "tp": tp,
            "fp": fp,
            "fn": fn,
            "precision": precision,
            "recall": recall,
        }

    latencies = [float(r["latency_ms"]) for r in records]
    llm_calls_made = sum(int(r.get("llm_calls_made", 0)) for r in records)
    total_cost = sum((Decimal(r["cost_usd"]) for r in records), Decimal("0.000000"))
    cost_per_300 = (total_cost * Decimal("300") / Decimal(n)).quantize(Decimal("0.0001"))

    # Per-brand table (file only, no chart)
    brand_groups: dict[str, list[dict]] = defaultdict(list)
    for r in records:
        brand_groups[r["brand"]].append(r)
    per_brand = {}
    for brand, items in sorted(brand_groups.items()):
        b_correct = sum(1 for x in items if x["predicted"] == x["expected"])
        b_bad = sum(
            1 for x in items
            if x["expected"] in bad_payout_types and x["predicted"] == DecisionType.MATCHED.value
        )
        per_brand[brand] = {
            "count": len(items),
            "accuracy": round(b_correct / len(items), 4),
            "bad_payouts_missed": b_bad,
        }

    failures_by_cause: dict[str, int] = defaultdict(int)
    for r in wrong:
        cause = r.get("scenario") or (r["reason_codes"][0] if r.get("reason_codes") else "UNKNOWN")
        failures_by_cause[cause] += 1

    return {
        "sample_size": n,
        "correct": correct,
        "decision_accuracy": round(accuracy, 4),
        "accuracy_lower_bound_95": round(lower_bound, 4),
        "claims_99_percent": lower_bound >= 0.99,
        "bad_payouts_missed_count": len(bad_payouts),
        "bad_payouts_missed_rupees": str(bad_payouts_rupees),
        "wrong_count": len(wrong),
        "error_capture_count": len(captured_errors),
        "error_capture_rate": round(len(captured_errors) / len(wrong), 4) if wrong else 1.0,
        "silent_misses_count": len(silent_misses),
        "silent_miss_ids": [r["invoice_id"] for r in silent_misses],
        "audit_sample_ids": audit_sample,
        "audit_sample_count": len(audit_sample),
        "review_queue_count": queued_count,
        "review_queue_pct": round((queued_count / n) * 100, 2),
        "per_class": per_class,
        "p95_latency_ms": _p95(latencies),
        "llm_calls_made": llm_calls_made,
        "cost_per_300_usd": str(cost_per_300),
        "per_brand": per_brand,
        "failures_by_cause": dict(failures_by_cause),
    }


def _stratified_subset(
    invoices: list[Invoice],
    labels: dict[str, dict],
    limit: int,
    seed: int = 42,
) -> list[Invoice]:
    """Select a deterministic stratified slice preserving class proportions."""
    import random

    if limit <= 0 or limit >= len(invoices):
        return invoices
    rng = random.Random(seed)
    by_cls: dict[str, list[Invoice]] = defaultdict(list)
    for inv in invoices:
        lbl = labels[inv.id]
        cls = lbl.get("expected_decision") or lbl["decision"]
        by_cls[cls].append(inv)

    selected: list[Invoice] = []
    for cls, group in sorted(by_cls.items()):
        k = max(1, round(len(group) * limit / len(invoices)))
        selected.extend(rng.sample(group, min(k, len(group))))

    # Trim or pad deterministically to exact limit
    selected_ids = {inv.id for inv in selected}
    if len(selected) > limit:
        selected = selected[:limit]
    elif len(selected) < limit:
        remaining = [inv for inv in invoices if inv.id not in selected_ids]
        selected.extend(remaining[: limit - len(selected)])
    order = {inv.id: idx for idx, inv in enumerate(invoices)}
    selected.sort(key=lambda inv: order[inv.id])
    return selected


def run_eval(
    dataset_dir: Path,
    results_dir: Path = RESULTS_DIR,
    run_v1: bool = True,
    llm_client: Optional[LLMClient] = None,
    label_tag: str = "holdout",
    v1_limit: Optional[int] = None,
    v2_use_llm: bool = True,
) -> dict:
    """Run v1 (if enabled/LLM available) and v2 on the identical dataset and save results/*.json."""
    results_dir.mkdir(parents=True, exist_ok=True)
    pos = {p.po_no: p for p in (PurchaseOrder.model_validate(x) for x in json.loads((dataset_dir / "pos.json").read_text(encoding="utf-8")))}
    grns_list = [GRN.model_validate(x) for x in json.loads((dataset_dir / "grns.json").read_text(encoding="utf-8"))]
    invoices = [Invoice.model_validate(x) for x in json.loads((dataset_dir / "invoices.json").read_text(encoding="utf-8"))]
    labels = {x["invoice_id"]: x for x in json.loads((dataset_dir / "labels.json").read_text(encoding="utf-8"))}

    sorted_suppliers = sorted({inv.supplier for inv in invoices})
    known_count = max(1, round(len(sorted_suppliers) * 0.9))
    router_cfg = RouterConfig(
        amount_threshold=Decimal("100000.00"),
        sku_margin_threshold=Decimal("0.15"),
        known_suppliers=set(sorted_suppliers[:known_count]),
    )

    def _run_model(version: str, subset: list[Invoice]) -> tuple[dict, list[dict]]:
        records: list[dict] = []
        decisions_dump: list[dict] = []
        prior: list[Invoice] = []
        accepted: list[Invoice] = []

        for inv in subset:
            po = pos.get(inv.po_no) if inv.po_no else None
            po_grns = [g for g in grns_list if g.po_no == inv.po_no]

            if version == "v1":
                assert llm_client is not None
                meta: MatchMetadata = match_v1(inv, po, po_grns, prior, llm_client)
            else:
                meta = match_v2(
                    inv,
                    po,
                    po_grns,
                    prior_invoices=prior,
                    accepted_prior_invoices=accepted,
                    llm_client=llm_client if v2_use_llm else None,
                )

            routed = route_decision(
                meta.decision,
                inv,
                config=router_cfg,
                rule_failed=meta.rule_failed,
                passes_disagree=meta.passes_disagree,
                sku_margin=meta.sku_margin,
            )
            lbl = labels[inv.id]
            expected_dec = lbl.get("expected_decision") or lbl["decision"]
            records.append(
                {
                    "invoice_id": inv.id,
                    "brand": inv.brand,
                    "invoice_total": str(inv.total),
                    "expected": expected_dec,
                    "scenario": lbl.get("scenario", ""),
                    "predicted": routed.decision.value,
                    "in_review_queue": routed.in_review_queue,
                    "reason_codes": routed.reason_codes,
                    "latency_ms": meta.latency_ms,
                    "llm_calls_made": meta.llm_calls_made,
                    "cost_usd": str(meta.cost_usd),
                }
            )
            decisions_dump.append(routed.model_dump(mode="json"))

            prior.append(inv)
            if routed.decision == DecisionType.MATCHED:
                accepted.append(inv)

        metrics = compute_metrics(records)
        return metrics, decisions_dump

    summary: dict = {"dataset": str(dataset_dir), "label_tag": label_tag}
    if run_v1 and llm_client is not None:
        v1_subset = _stratified_subset(invoices, labels, v1_limit) if v1_limit else invoices
        v1_metrics, v1_decs = _run_model("v1", v1_subset)
        if v1_limit and v1_limit < len(invoices):
            v1_metrics["stratified_slice"] = True
            v1_metrics["full_dataset_size"] = len(invoices)
        summary["v1"] = v1_metrics
        (results_dir / f"{label_tag}_v1_decisions.json").write_text(json.dumps(v1_decs, indent=2), encoding="utf-8")

    v2_metrics, v2_decs = _run_model("v2", invoices)
    summary["v2"] = v2_metrics
    (results_dir / f"{label_tag}_v2_decisions.json").write_text(json.dumps(v2_decs, indent=2), encoding="utf-8")
    (results_dir / f"{label_tag}_eval.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", type=Path, default=BACKEND_DIR / "data" / "holdout")
    parser.add_argument("--tag", type=str, default="holdout")
    parser.add_argument("--no-v1", action="store_true")
    parser.add_argument("--v1-limit", type=int, default=None)
    parser.add_argument("--no-v2-llm", action="store_true")
    args = parser.parse_args()

    client = None if (args.no_v1 and args.no_v2_llm) else LLMClient()
    res = run_eval(
        args.dataset,
        run_v1=not args.no_v1,
        llm_client=client,
        label_tag=args.tag,
        v1_limit=args.v1_limit,
        v2_use_llm=not args.no_v2_llm,
    )
    print(json.dumps(res, indent=2))
