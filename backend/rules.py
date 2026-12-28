"""Deterministic 3-way reconciliation rules (Phase 2).

Pure functions implementing policy.md with zero LLM or network calls.
All money uses Decimal; all date/window checks use invoice.as_of_date.
"""

from dataclasses import dataclass
from decimal import Decimal
import re
from typing import Optional

from schemas import Decision, DecisionType, Evidence, GRN, Invoice, LineItem, PurchaseOrder

ARITHMETIC_TOLERANCE = Decimal("1.00")
PRICE_TOLERANCE = Decimal("0.01")
NEAR_DUPLICATE_DAYS = 7
BULK_UNITS = {"case", "cases", "box", "boxes", "carton", "cartons", "ctn", "pack", "packs"}
BASE_UNITS = {"pcs", "pc", "unit", "units", "nos", "ea", "each"}


@dataclass(frozen=True)
class RuleFinding:
    """Single deterministic check failure with its target decision and evidence."""

    precedence: int
    decision: DecisionType
    reason_code: str
    evidence: Evidence


def normalize_invoice_no(invoice_no: str) -> str:
    """Normalize invoice numbers: uppercase, strip separators, drop leading zeros in numbers."""
    tokens = re.findall(r"[A-Za-z]+|\d+", invoice_no.upper())
    normalized = [str(int(tok)) if tok.isdigit() else tok for tok in tokens]
    return "".join(normalized)


def normalize_text(text: str) -> str:
    """Lowercase and collapse whitespace for name comparisons."""
    return " ".join(text.strip().lower().split())


def normalize_gstin(gstin: str) -> str:
    """Uppercase and strip whitespace from a GSTIN."""
    return gstin.strip().upper()


def _is_explicit_pack_conversion(inv_line: LineItem, po_line: LineItem) -> bool:
    """Return True if pack-size conversion between invoice line and PO line is explicit."""
    inv_unit = inv_line.unit.strip().lower()
    po_unit = po_line.unit.strip().lower()
    if inv_unit == po_unit and inv_line.pack_size == po_line.pack_size:
        return True
    if inv_unit in BULK_UNITS and po_unit in BASE_UNITS and inv_line.pack_size == 1:
        return False
    if po_unit in BULK_UNITS and inv_unit in BASE_UNITS and po_line.pack_size == 1:
        return False
    return True


def check_readability(invoice: Invoice) -> list[RuleFinding]:
    """Rule 1a: Flag unreadable documents."""
    if not invoice.is_readable:
        return [
            RuleFinding(
                precedence=1,
                decision=DecisionType.NEEDS_REVIEW,
                reason_code="UNREADABLE_DOCUMENT",
                evidence=Evidence(
                    document=invoice.id,
                    field="is_readable",
                    expected="True",
                    actual="False",
                ),
            )
        ]
    return []


def check_po_exists(invoice: Invoice, po: Optional[PurchaseOrder]) -> list[RuleFinding]:
    """Rule 1b: Flag missing or unknown PO reference."""
    if not invoice.po_no or po is None:
        return [
            RuleFinding(
                precedence=1,
                decision=DecisionType.NEEDS_REVIEW,
                reason_code="MISSING_OR_UNKNOWN_PO",
                evidence=Evidence(
                    document=invoice.id,
                    field="po_no",
                    expected="valid PO number",
                    actual=str(invoice.po_no or ""),
                ),
            )
        ]
    return []


def check_supplier_match(invoice: Invoice, po: PurchaseOrder) -> list[RuleFinding]:
    """Rule 1c: Check supplier name and GSTIN match between invoice and PO."""
    findings: list[RuleFinding] = []
    if normalize_text(invoice.supplier) != normalize_text(po.supplier):
        findings.append(
            RuleFinding(
                precedence=1,
                decision=DecisionType.NEEDS_REVIEW,
                reason_code="SUPPLIER_MISMATCH",
                evidence=Evidence(
                    document=invoice.id,
                    field="supplier",
                    expected=po.supplier,
                    actual=invoice.supplier,
                ),
            )
        )
    elif (
        invoice.supplier_gstin
        and po.supplier_gstin
        and normalize_gstin(invoice.supplier_gstin) != normalize_gstin(po.supplier_gstin)
    ):
        findings.append(
            RuleFinding(
                precedence=1,
                decision=DecisionType.NEEDS_REVIEW,
                reason_code="SUPPLIER_MISMATCH",
                evidence=Evidence(
                    document=invoice.id,
                    field="supplier_gstin",
                    expected=po.supplier_gstin,
                    actual=invoice.supplier_gstin,
                ),
            )
        )
    return findings


def _line_signature(lines: list[LineItem]) -> list[tuple[str, Decimal]]:
    return sorted((l.sku, l.qty * Decimal(l.pack_size)) for l in lines)


def check_duplicates(invoice: Invoice, prior_invoices: list[Invoice]) -> list[RuleFinding]:
    """Rule 2: Detect exact duplicates and near-duplicates within 7 days."""
    findings: list[RuleFinding] = []
    inv_no_norm = normalize_invoice_no(invoice.invoice_no)
    inv_gstin_norm = normalize_gstin(invoice.supplier_gstin)
    inv_sig = _line_signature(invoice.lines)

    for prior in prior_invoices:
        if prior.id == invoice.id:
            continue

        same_gstin = (
            bool(inv_gstin_norm)
            and bool(prior.supplier_gstin)
            and inv_gstin_norm == normalize_gstin(prior.supplier_gstin)
        )
        if same_gstin and inv_no_norm == normalize_invoice_no(prior.invoice_no):
            findings.append(
                RuleFinding(
                    precedence=2,
                    decision=DecisionType.HOLD_PAYMENT,
                    reason_code="DUPLICATE_INVOICE",
                    evidence=Evidence(
                        document=invoice.id,
                        field="invoice_no",
                        expected=f"unique invoice (matches {prior.id})",
                        actual=invoice.invoice_no,
                    ),
                )
            )
            break

        same_supplier = same_gstin or (
            normalize_text(invoice.supplier) == normalize_text(prior.supplier)
        )
        same_po = bool(invoice.po_no) and invoice.po_no == prior.po_no
        same_amount = abs(invoice.total - prior.total) <= ARITHMETIC_TOLERANCE
        within_days = abs((invoice.date - prior.date).days) <= NEAR_DUPLICATE_DAYS
        if same_supplier and same_po and same_amount and within_days and inv_sig == _line_signature(prior.lines):
            findings.append(
                RuleFinding(
                    precedence=2,
                    decision=DecisionType.HOLD_PAYMENT,
                    reason_code="NEAR_DUPLICATE_INVOICE",
                    evidence=Evidence(
                        document=invoice.id,
                        field="total+lines+date",
                        expected=f"distinct from {prior.id} ({prior.invoice_no})",
                        actual=f"{invoice.invoice_no} total={invoice.total} date={invoice.date.isoformat()}",
                    ),
                )
            )
            break

    return findings


def check_arithmetic_and_gst(invoice: Invoice) -> list[RuleFinding]:
    """Rule 3: Check line totals, subtotal, GST drift, grand total, and CGST/SGST vs IGST split."""
    findings: list[RuleFinding] = []

    for idx, line in enumerate(invoice.lines):
        expected_line = line.qty * line.unit_price
        if abs(expected_line - line.line_total) > ARITHMETIC_TOLERANCE:
            findings.append(
                RuleFinding(
                    precedence=3,
                    decision=DecisionType.HOLD_PAYMENT,
                    reason_code="LINE_TOTAL_MISMATCH",
                    evidence=Evidence(
                        document=invoice.id,
                        field=f"lines[{idx}].line_total",
                        expected=str(expected_line),
                        actual=str(line.line_total),
                    ),
                )
            )

    expected_subtotal = sum((l.line_total for l in invoice.lines), Decimal("0.00"))
    if abs(expected_subtotal - invoice.subtotal) > ARITHMETIC_TOLERANCE:
        findings.append(
            RuleFinding(
                precedence=3,
                decision=DecisionType.HOLD_PAYMENT,
                reason_code="SUBTOTAL_MISMATCH",
                evidence=Evidence(
                    document=invoice.id,
                    field="subtotal",
                    expected=str(expected_subtotal),
                    actual=str(invoice.subtotal),
                ),
            )
        )

    expected_gst = sum(
        (l.line_total * l.gst_rate / Decimal("100") for l in invoice.lines),
        Decimal("0.00"),
    )
    actual_gst = invoice.cgst + invoice.sgst + invoice.igst
    if abs(expected_gst - actual_gst) > ARITHMETIC_TOLERANCE:
        findings.append(
            RuleFinding(
                precedence=3,
                decision=DecisionType.HOLD_PAYMENT,
                reason_code="GST_DRIFT",
                evidence=Evidence(
                    document=invoice.id,
                    field="gst_total",
                    expected=str(expected_gst.quantize(Decimal("0.01"))),
                    actual=str(actual_gst),
                ),
            )
        )

    expected_total = invoice.subtotal + invoice.freight + actual_gst
    if abs(expected_total - invoice.total) > ARITHMETIC_TOLERANCE:
        findings.append(
            RuleFinding(
                precedence=3,
                decision=DecisionType.HOLD_PAYMENT,
                reason_code="GRAND_TOTAL_MISMATCH",
                evidence=Evidence(
                    document=invoice.id,
                    field="total",
                    expected=str(expected_total),
                    actual=str(invoice.total),
                ),
            )
        )

    if (
        invoice.supplier_gstin
        and invoice.buyer_gstin
        and len(invoice.supplier_gstin.strip()) >= 2
        and len(invoice.buyer_gstin.strip()) >= 2
    ):
        same_state = invoice.supplier_gstin.strip()[:2] == invoice.buyer_gstin.strip()[:2]
        if same_state:
            if invoice.igst > ARITHMETIC_TOLERANCE or abs(invoice.cgst - invoice.sgst) > ARITHMETIC_TOLERANCE:
                findings.append(
                    RuleFinding(
                        precedence=3,
                        decision=DecisionType.HOLD_PAYMENT,
                        reason_code="WRONG_TAX_SPLIT",
                        evidence=Evidence(
                            document=invoice.id,
                            field="cgst/sgst/igst",
                            expected="intra-state CGST=SGST, IGST=0",
                            actual=f"cgst={invoice.cgst}, sgst={invoice.sgst}, igst={invoice.igst}",
                        ),
                    )
                )
        else:
            if invoice.cgst > ARITHMETIC_TOLERANCE or invoice.sgst > ARITHMETIC_TOLERANCE:
                findings.append(
                    RuleFinding(
                        precedence=3,
                        decision=DecisionType.HOLD_PAYMENT,
                        reason_code="WRONG_TAX_SPLIT",
                        evidence=Evidence(
                            document=invoice.id,
                            field="cgst/sgst/igst",
                            expected="inter-state IGST only, CGST=0, SGST=0",
                            actual=f"cgst={invoice.cgst}, sgst={invoice.sgst}, igst={invoice.igst}",
                        ),
                    )
                )

    return findings


def check_sku_and_pack_size(invoice: Invoice, po: PurchaseOrder) -> list[RuleFinding]:
    """Rule 5: Check that every invoice line maps unambiguously to a PO SKU with explicit pack size."""
    findings: list[RuleFinding] = []
    po_by_sku = {line.sku: line for line in po.lines}

    for idx, line in enumerate(invoice.lines):
        po_line = po_by_sku.get(line.sku)
        if po_line is None:
            findings.append(
                RuleFinding(
                    precedence=5,
                    decision=DecisionType.NEEDS_REVIEW,
                    reason_code="AMBIGUOUS_SKU_OR_PACK_SIZE",
                    evidence=Evidence(
                        document=invoice.id,
                        field=f"lines[{idx}].sku",
                        expected=f"one of {sorted(po_by_sku.keys())}",
                        actual=line.sku,
                    ),
                )
            )
            continue

        if not _is_explicit_pack_conversion(line, po_line):
            findings.append(
                RuleFinding(
                    precedence=5,
                    decision=DecisionType.NEEDS_REVIEW,
                    reason_code="AMBIGUOUS_SKU_OR_PACK_SIZE",
                    evidence=Evidence(
                        document=invoice.id,
                        field=f"lines[{idx}].pack_size",
                        expected=f"explicit pack_size for {line.unit} vs PO {po_line.unit} (pack_size={po_line.pack_size})",
                        actual=f"unit={line.unit}, pack_size={line.pack_size}",
                    ),
                )
            )

    return findings


def check_price_and_freight(invoice: Invoice, po: PurchaseOrder) -> list[RuleFinding]:
    """Rule 4: Check unit price overcharge (> Rs 0.01) and unapproved freight (> Rs 0.01)."""
    findings: list[RuleFinding] = []
    po_by_sku = {line.sku: line for line in po.lines}

    for idx, line in enumerate(invoice.lines):
        po_line = po_by_sku.get(line.sku)
        if po_line is None or not _is_explicit_pack_conversion(line, po_line):
            continue

        inv_base_price = line.unit_price / Decimal(line.pack_size)
        po_base_price = po_line.unit_price / Decimal(po_line.pack_size)
        if inv_base_price - po_base_price > PRICE_TOLERANCE:
            findings.append(
                RuleFinding(
                    precedence=4,
                    decision=DecisionType.HOLD_PAYMENT,
                    reason_code="UNIT_PRICE_ABOVE_PO",
                    evidence=Evidence(
                        document=invoice.id,
                        field=f"lines[{idx}].unit_price",
                        expected=str(po_base_price.quantize(Decimal("0.01"))),
                        actual=str(inv_base_price.quantize(Decimal("0.01"))),
                    ),
                )
            )

    if invoice.freight - po.agreed_freight > PRICE_TOLERANCE:
        findings.append(
            RuleFinding(
                precedence=4,
                decision=DecisionType.HOLD_PAYMENT,
                reason_code="UNAPPROVED_FREIGHT",
                evidence=Evidence(
                    document=invoice.id,
                    field="freight",
                    expected=str(po.agreed_freight),
                    actual=str(invoice.freight),
                ),
            )
        )

    return findings


def check_quantities(
    invoice: Invoice,
    po: PurchaseOrder,
    grns: list[GRN],
    accepted_prior_invoices: list[Invoice],
) -> list[RuleFinding]:
    """Rule 6: Reconcile billed base units against PO ordered and GRN accepted quantities."""
    findings: list[RuleFinding] = []
    po_by_sku = {line.sku: line for line in po.lines}

    ordered_by_sku: dict[str, Decimal] = {}
    for l in po.lines:
        ordered_by_sku[l.sku] = ordered_by_sku.get(l.sku, Decimal("0")) + l.qty * Decimal(l.pack_size)

    this_billed_by_sku: dict[str, Decimal] = {}
    for l in invoice.lines:
        po_line = po_by_sku.get(l.sku)
        if po_line is None or not _is_explicit_pack_conversion(l, po_line):
            continue
        this_billed_by_sku[l.sku] = this_billed_by_sku.get(l.sku, Decimal("0")) + l.qty * Decimal(l.pack_size)

    prior_billed_by_sku: dict[str, Decimal] = {}
    for prior in accepted_prior_invoices:
        if prior.id == invoice.id or prior.po_no != po.po_no:
            continue
        for l in prior.lines:
            prior_billed_by_sku[l.sku] = prior_billed_by_sku.get(l.sku, Decimal("0")) + l.qty * Decimal(l.pack_size)

    accepted_by_sku: dict[str, Decimal] = {}
    for grn in grns:
        if grn.po_no != po.po_no:
            continue
        for gl in grn.lines:
            net = (gl.received_qty - gl.rejected_qty) * Decimal(gl.pack_size)
            accepted_by_sku[gl.sku] = accepted_by_sku.get(gl.sku, Decimal("0")) + net

    for sku, this_qty in this_billed_by_sku.items():
        if this_qty <= 0:
            continue
        ordered = ordered_by_sku.get(sku, Decimal("0"))
        billed_total = prior_billed_by_sku.get(sku, Decimal("0")) + this_qty
        accepted = accepted_by_sku.get(sku, Decimal("0"))

        if billed_total > ordered:
            findings.append(
                RuleFinding(
                    precedence=6,
                    decision=DecisionType.HOLD_PAYMENT,
                    reason_code="OVERBILLED_BEYOND_PO",
                    evidence=Evidence(
                        document=invoice.id,
                        field=f"qty[{sku}]",
                        expected=f"<= ordered {ordered}",
                        actual=str(billed_total),
                    ),
                )
            )
        elif billed_total > accepted:
            if invoice.as_of_date <= po.delivery_window_end:
                findings.append(
                    RuleFinding(
                        precedence=6,
                        decision=DecisionType.WAIT_SECOND_GRN,
                        reason_code="SHORT_RECEIPT_WINDOW_OPEN",
                        evidence=Evidence(
                            document=po.po_no,
                            field=f"accepted_qty[{sku}]",
                            expected=f"billed={billed_total} (window ends {po.delivery_window_end.isoformat()})",
                            actual=f"accepted={accepted} (as_of={invoice.as_of_date.isoformat()})",
                        ),
                    )
                )
            else:
                findings.append(
                    RuleFinding(
                        precedence=6,
                        decision=DecisionType.HOLD_PAYMENT,
                        reason_code="SHORT_RECEIPT_WINDOW_CLOSED",
                        evidence=Evidence(
                            document=po.po_no,
                            field=f"accepted_qty[{sku}]",
                            expected=f"billed={billed_total} (window ended {po.delivery_window_end.isoformat()}; suggest credit note)",
                            actual=f"accepted={accepted} (as_of={invoice.as_of_date.isoformat()})",
                        ),
                    )
                )

    return findings


def evaluate_rules(
    invoice: Invoice,
    po: Optional[PurchaseOrder],
    grns: list[GRN],
    prior_invoices: Optional[list[Invoice]] = None,
    accepted_prior_invoices: Optional[list[Invoice]] = None,
) -> Decision:
    """Evaluate all deterministic policy rules and return a Decision by precedence."""
    prior_invoices = prior_invoices or []
    accepted_prior_invoices = accepted_prior_invoices or []

    findings: list[RuleFinding] = []
    findings.extend(check_readability(invoice))
    findings.extend(check_po_exists(invoice, po))
    findings.extend(check_duplicates(invoice, prior_invoices))
    findings.extend(check_arithmetic_and_gst(invoice))

    if po is not None:
        findings.extend(check_supplier_match(invoice, po))
        findings.extend(check_sku_and_pack_size(invoice, po))
        findings.extend(check_price_and_freight(invoice, po))
        findings.extend(check_quantities(invoice, po, grns, accepted_prior_invoices))

    if not findings:
        return Decision(
            invoice_id=invoice.id,
            decision=DecisionType.MATCHED,
            reason_codes=[],
            evidence=[],
            money_at_risk=Decimal("0.00"),
            in_review_queue=False,
            queue_reasons=[],
        )

    findings.sort(key=lambda f: f.precedence)
    top_decision = findings[0].decision

    seen_codes: list[str] = []
    for f in findings:
        if f.reason_code not in seen_codes:
            seen_codes.append(f.reason_code)

    return Decision(
        invoice_id=invoice.id,
        decision=top_decision,
        reason_codes=seen_codes,
        evidence=[f.evidence for f in findings],
        money_at_risk=Decimal("0.00") if top_decision == DecisionType.MATCHED else invoice.total,
        in_review_queue=top_decision != DecisionType.MATCHED,
        queue_reasons=[f"DECISION_{top_decision.value}"] if top_decision != DecisionType.MATCHED else [],
    )
