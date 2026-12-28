"""Review queue router and seeded 2.5% unqueued audit sampler (Phase 5)."""

from dataclasses import dataclass, field
from decimal import Decimal
import random
from typing import Optional

from schemas import Decision, DecisionType, Invoice


@dataclass
class RouterConfig:
    """Configuration for routing invoices to the human review queue."""

    amount_threshold: Decimal = Decimal("100000.00")
    sku_margin_threshold: Decimal = Decimal("0.15")
    known_suppliers: set[str] = field(default_factory=set)
    known_layouts: set[str] = field(default_factory=set)


def route_decision(
    decision: Decision,
    invoice: Invoice,
    config: Optional[RouterConfig] = None,
    rule_failed: bool = False,
    passes_disagree: bool = False,
    sku_margin: Optional[Decimal] = None,
    layout: Optional[str] = None,
) -> Decision:
    """Determine in_review_queue and queue_reasons. Never uses LLM confidence as a gate."""
    cfg = config or RouterConfig()
    reasons: list[str] = []

    if decision.decision != DecisionType.MATCHED:
        reasons.append(f"DECISION_{decision.decision.value}")
    if rule_failed:
        reasons.append("RULE_FAILED")
    if passes_disagree:
        reasons.append("PASSES_DISAGREE")
    if sku_margin is not None and sku_margin < cfg.sku_margin_threshold:
        reasons.append("LOW_SKU_MARGIN")
    if cfg.known_suppliers and invoice.supplier not in cfg.known_suppliers:
        reasons.append("NEW_SUPPLIER")
    if layout is not None and cfg.known_layouts and layout not in cfg.known_layouts:
        reasons.append("NEW_LAYOUT")
    if invoice.total > cfg.amount_threshold:
        reasons.append("HIGH_AMOUNT")

    # Deduplicate while preserving order
    unique_reasons: list[str] = []
    for r in reasons:
        if r not in unique_reasons:
            unique_reasons.append(r)

    return decision.model_copy(
        update={
            "in_review_queue": len(unique_reasons) > 0,
            "queue_reasons": unique_reasons,
        }
    )


def draw_audit_sample(
    decisions: list[Decision],
    sample_rate: float = 0.025,
    seed: int = 42,
) -> list[str]:
    """Draw a seeded 2.5% random audit sample from unqueued invoices only.

    Reported separately to estimate silent miss rate; never counted as detection.
    """
    unqueued = [d.invoice_id for d in decisions if not d.in_review_queue]
    if not unqueued or sample_rate <= 0:
        return []
    k = round(len(unqueued) * sample_rate)
    if k <= 0:
        return []
    rng = random.Random(seed)
    return rng.sample(unqueued, min(k, len(unqueued)))
