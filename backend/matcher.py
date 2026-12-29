"""v1 (single-call LLM baseline) and v2 (rules-first + 2-pass LLM) matchers (Phase 5)."""

from dataclasses import dataclass
from decimal import Decimal
import json
from pathlib import Path
import time
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from llm import LLMClient
from rules import check_sku_and_pack_size, evaluate_rules
from schemas import Decision, DecisionType, Evidence, GRN, Invoice, PurchaseOrder

POLICY_PATH = Path(__file__).resolve().parent / "policy.md"


class V1LLMOutput(BaseModel):
    """Strict JSON schema for v1 baseline single-call LLM decision."""

    model_config = ConfigDict(extra="forbid")

    decision: DecisionType
    reason_codes: list[str] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)


class SKUMapOutput(BaseModel):
    """Strict JSON schema for v2 SKU mapping pass."""

    model_config = ConfigDict(extra="forbid")

    mapped_sku: Optional[str] = None
    best_score: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    second_best_score: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("1"))


class RemarksClassOutput(BaseModel):
    """Strict JSON schema for v2 GRN free-text remarks classification."""

    model_config = ConfigDict(extra="forbid")

    status: str  # COMPLETE | PARTIAL_PENDING | DAMAGED_SHORT | FINAL_SHORT


@dataclass
class MatchMetadata:
    """Telemetry and routing signals produced by v1 or v2 matching."""

    decision: Decision
    rule_failed: bool = False
    passes_disagree: bool = False
    sku_margin: Optional[Decimal] = None
    llm_calls_made: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = Decimal("0.000000")
    latency_ms: float = 0.0


def match_v1(
    invoice: Invoice,
    po: Optional[PurchaseOrder],
    grns: list[GRN],
    prior_invoices: list[Invoice],
    llm_client: LLMClient,
) -> MatchMetadata:
    """v1 baseline: genuine single LLM call with full policy and documents, strict JSON output."""
    start = time.perf_counter()
    policy_text = POLICY_PATH.read_text(encoding="utf-8")
    system_prompt = (
        "You are an e-commerce accounts payable reconciliation agent. "
        "Follow the decision policy below strictly and output ONLY valid JSON with keys: "
        "decision (MATCHED|HOLD_PAYMENT|WAIT_SECOND_GRN|NEEDS_REVIEW), reason_codes (list[str]), "
        "and evidence (list of {document, field, expected, actual}).\n\n"
        f"{policy_text}"
    )
    user_payload = {
        "invoice": invoice.model_dump(mode="json"),
        "purchase_order": po.model_dump(mode="json") if po else None,
        "grns": [g.model_dump(mode="json") for g in grns],
        "prior_invoices_summary": [
            {
                "id": p.id,
                "invoice_no": p.invoice_no,
                "supplier_gstin": p.supplier_gstin,
                "po_no": p.po_no,
                "date": p.date.isoformat(),
                "total": str(p.total),
            }
            for p in prior_invoices
            if p.po_no == invoice.po_no or p.supplier_gstin == invoice.supplier_gstin
        ],
    }

    try:
        resp = llm_client.complete_json(system_prompt, json.dumps(user_payload), tag=f"v1_{invoice.id}")
        parsed = V1LLMOutput.model_validate_json(resp.text)
        decision = Decision(
            invoice_id=invoice.id,
            decision=parsed.decision,
            reason_codes=parsed.reason_codes,
            evidence=parsed.evidence,
            money_at_risk=Decimal("0.00") if parsed.decision == DecisionType.MATCHED else invoice.total,
            in_review_queue=parsed.decision != DecisionType.MATCHED,
            queue_reasons=[f"DECISION_{parsed.decision.value}"] if parsed.decision != DecisionType.MATCHED else [],
        )
        return MatchMetadata(
            decision=decision,
            rule_failed=parsed.decision != DecisionType.MATCHED,
            llm_calls_made=1,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            cost_usd=resp.cost_usd,
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
        )
    except (ValidationError, RuntimeError, json.JSONDecodeError) as exc:
        fallback = Decision(
            invoice_id=invoice.id,
            decision=DecisionType.NEEDS_REVIEW,
            reason_codes=["V1_LLM_OR_SCHEMA_ERROR"],
            evidence=[Evidence(document=invoice.id, field="llm_output", expected="valid JSON", actual=str(exc))],
            money_at_risk=invoice.total,
            in_review_queue=True,
            queue_reasons=["V1_LLM_OR_SCHEMA_ERROR"],
        )
        return MatchMetadata(
            decision=fallback,
            rule_failed=True,
            llm_calls_made=1,
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
        )


def _two_pass_sku_map(
    inv_line_desc: str,
    inv_sku: str,
    po: PurchaseOrder,
    llm_client: LLMClient,
) -> tuple[Optional[str], Optional[Decimal], bool, int, int, Decimal]:
    """Run two independent LLM passes to map an unresolved SKU/description to a PO SKU."""
    candidates = [{"sku": l.sku, "description": l.description} for l in po.lines]
    sys_a = (
        "Map the invoice line item to one of the PO candidate SKUs. "
        "Return strict JSON: {mapped_sku: str|null, best_score: float 0-1, second_best_score: float 0-1}."
    )
    sys_b = (
        "Independently verify which PO SKU best matches the invoice item description. "
        "Return strict JSON: {mapped_sku: str|null, best_score: float 0-1, second_best_score: float 0-1}."
    )
    prompt = json.dumps({"invoice_sku": inv_sku, "invoice_description": inv_line_desc, "po_candidates": candidates})

    resp_a = llm_client.complete_json(sys_a, prompt, tag=f"v2_sku_a_{inv_sku}")
    resp_b = llm_client.complete_json(sys_b, prompt, tag=f"v2_sku_b_{inv_sku}")

    out_a = SKUMapOutput.model_validate_json(resp_a.text)
    out_b = SKUMapOutput.model_validate_json(resp_b.text)
    disagree = out_a.mapped_sku != out_b.mapped_sku
    margin = min(out_a.best_score - out_a.second_best_score, out_b.best_score - out_b.second_best_score)

    in_tok = resp_a.input_tokens + resp_b.input_tokens
    out_tok = resp_a.output_tokens + resp_b.output_tokens
    cost = resp_a.cost_usd + resp_b.cost_usd
    return (None if disagree else out_a.mapped_sku), margin, disagree, in_tok, out_tok, cost


def _two_pass_grn_remarks(
    remarks: list[str],
    llm_client: LLMClient,
    invoice_id: str,
) -> tuple[bool, int, int, Decimal]:
    """Classify free-text GRN remarks in two independent passes; returns (passes_disagree, tokens, cost)."""
    sys_a = (
        "Classify warehouse GRN remarks as COMPLETE, PARTIAL_PENDING, DAMAGED_SHORT, or FINAL_SHORT. "
        "Return strict JSON: {status: str}."
    )
    sys_b = (
        "Independently interpret the GRN remarks into COMPLETE, PARTIAL_PENDING, DAMAGED_SHORT, or FINAL_SHORT. "
        "Return strict JSON: {status: str}."
    )
    prompt = json.dumps({"grn_remarks": remarks})
    resp_a = llm_client.complete_json(sys_a, prompt, tag=f"v2_rem_a_{invoice_id}")
    resp_b = llm_client.complete_json(sys_b, prompt, tag=f"v2_rem_b_{invoice_id}")
    out_a = RemarksClassOutput.model_validate_json(resp_a.text)
    out_b = RemarksClassOutput.model_validate_json(resp_b.text)
    disagree = out_a.status != out_b.status
    return (
        disagree,
        resp_a.input_tokens + resp_b.input_tokens,
        resp_a.output_tokens + resp_b.output_tokens,
        resp_a.cost_usd + resp_b.cost_usd,
    )


def match_v2(
    invoice: Invoice,
    po: Optional[PurchaseOrder],
    grns: list[GRN],
    prior_invoices: list[Invoice],
    accepted_prior_invoices: list[Invoice],
    llm_client: Optional[LLMClient] = None,
    sku_margin_threshold: Decimal = Decimal("0.15"),
) -> MatchMetadata:
    """v2: deterministic rules first; LLM only for unresolved SKU mapping and GRN free-text remarks (2 passes)."""
    start = time.perf_counter()
    llm_calls = 0
    in_tok = 0
    out_tok = 0
    cost = Decimal("0.000000")
    passes_disagree = False
    min_sku_margin: Optional[Decimal] = None

    working_invoice = invoice

    # Step 1: Check if rules can resolve all SKUs; if not and LLM client is provided, try 2-pass SKU mapping
    if po is not None and llm_client is not None:
        sku_findings = check_sku_and_pack_size(invoice, po)
        po_skus = {l.sku for l in po.lines}
        if sku_findings:
            updated_lines = []
            for line in invoice.lines:
                if line.sku not in po_skus:
                    try:
                        llm_calls += 2
                        mapped, margin, disagree, t_in, t_out, c = _two_pass_sku_map(
                            line.description, line.sku, po, llm_client
                        )
                        in_tok += t_in
                        out_tok += t_out
                        cost += c
                        if margin is not None:
                            min_sku_margin = margin if min_sku_margin is None else min(min_sku_margin, margin)
                        if disagree:
                            passes_disagree = True
                            updated_lines.append(line)
                        elif mapped and mapped in po_skus and margin is not None and margin >= sku_margin_threshold:
                            updated_lines.append(line.model_copy(update={"sku": mapped}))
                        else:
                            updated_lines.append(line)
                    except (ValidationError, RuntimeError, json.JSONDecodeError):
                        passes_disagree = True
                        updated_lines.append(line)
                else:
                    updated_lines.append(line)
            working_invoice = invoice.model_copy(update={"lines": updated_lines})

    # Step 2: Check free-text GRN remarks in 2 independent passes if present
    remarks = []
    for g in grns:
        if g.remarks:
            remarks.append(g.remarks)
        for gl in g.lines:
            if gl.remarks:
                remarks.append(gl.remarks)
    if remarks and llm_client is not None:
        try:
            llm_calls += 2
            rem_disagree, t_in, t_out, c = _two_pass_grn_remarks(remarks, llm_client, invoice.id)
            in_tok += t_in
            out_tok += t_out
            cost += c
            if rem_disagree:
                passes_disagree = True
        except (ValidationError, RuntimeError, json.JSONDecodeError):
            passes_disagree = True

    # Step 3: Deterministic rules always make the final arithmetic and policy decision
    decision = evaluate_rules(
        working_invoice,
        po,
        grns,
        prior_invoices=prior_invoices,
        accepted_prior_invoices=accepted_prior_invoices,
    )

    return MatchMetadata(
        decision=decision,
        rule_failed=bool(decision.reason_codes),
        passes_disagree=passes_disagree,
        sku_margin=min_sku_margin,
        llm_calls_made=llm_calls,
        input_tokens=in_tok,
        output_tokens=out_tok,
        cost_usd=cost,
        latency_ms=round((time.perf_counter() - start) * 1000, 2),
    )
