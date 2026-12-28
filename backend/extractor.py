"""Two-pass PDF invoice extractor and cross-verification (Phase 4).

Pass A reads the PDF text layer (or OCR for image-only PDFs).
Pass B reads rendered page images with a vision model.
Both return strict Pydantic JSON with quoted snippets; any disagreement,
missing snippet, arithmetic failure, or schema error flags the invoice for review.
"""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import re
from typing import Callable, Optional

import fitz  # PyMuPDF
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from schemas import Invoice, LineItem


class ExtractedInvoicePayload(BaseModel):
    """Strict Pydantic schema returned by both Pass A and Pass B."""

    model_config = ConfigDict(extra="forbid")

    supplier: str
    supplier_gstin: str
    buyer_gstin: Optional[str] = None
    brand: Optional[str] = None
    invoice_no: str
    date: date
    po_no: Optional[str] = None
    lines: list[LineItem]
    freight: Decimal = Decimal("0.00")
    cgst: Decimal = Decimal("0.00")
    sgst: Decimal = Decimal("0.00")
    igst: Decimal = Decimal("0.00")
    subtotal: Decimal
    total: Decimal
    snippets: dict[str, str] = Field(default_factory=dict)


class ExtractionResult(BaseModel):
    """Combined result of Pass A, Pass B, and cross-verification."""

    model_config = ConfigDict(extra="forbid")

    invoice_id: str
    is_image_only: bool = False
    pass_a: Optional[ExtractedInvoicePayload] = None
    pass_b: Optional[ExtractedInvoicePayload] = None
    verified: bool = False
    in_review_queue: bool = False
    errors: list[str] = Field(default_factory=list)
    disagreements: list[str] = Field(default_factory=list)


KEY_FIELDS = (
    "supplier",
    "supplier_gstin",
    "invoice_no",
    "date",
    "po_no",
    "freight",
    "cgst",
    "sgst",
    "igst",
    "subtotal",
    "total",
)

SNIPPET_REQUIRED_FIELDS = (
    "supplier",
    "supplier_gstin",
    "invoice_no",
    "date",
    "po_no",
    "subtotal",
    "total",
)


def extract_text_layer(pdf_path: Path) -> str:
    """Extract embedded text from all pages of a PDF."""
    doc = fitz.open(str(pdf_path))
    pages = [page.get_text("text") for page in doc]
    doc.close()
    return "\n".join(pages).strip()


def render_pdf_pages(pdf_path: Path, dpi: int = 150) -> list[bytes]:
    """Render each PDF page to PNG bytes for vision or OCR."""
    doc = fitz.open(str(pdf_path))
    images = [page.get_pixmap(dpi=dpi).tobytes("png") for page in doc]
    doc.close()
    return images


def default_ocr(page_images: list[bytes]) -> str:
    """Run pytesseract OCR if available; otherwise raise RuntimeError."""
    try:
        import io
        from PIL import Image
        import pytesseract
    except ImportError as exc:
        raise RuntimeError("OCR unavailable: pytesseract is not installed") from exc

    texts = []
    for img_bytes in page_images:
        img = Image.open(io.BytesIO(img_bytes))
        texts.append(pytesseract.image_to_string(img))
    return "\n".join(texts).strip()


def _parse_date_flexible(raw: str) -> date:
    raw = raw.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y", "%b %d, %Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date format: {raw}")


def parse_text_layer_fallback(text: str) -> ExtractedInvoicePayload:
    """Deterministic parser for synthetic text-layer PDFs (used when no text LLM is injected)."""
    def find(pattern: str, label: str) -> tuple[str, str]:
        m = re.search(pattern, text, re.MULTILINE)
        if not m:
            raise ValueError(f"Missing field {label}")
        return m.group(1).strip(), m.group(0).strip()

    supplier, sup_snip = find(r"TAX INVOICE \(SYNTHETIC\) - (.+)", "supplier")
    sup_gstin, gstin_snip = find(r"Supplier GSTIN:\s*([A-Z0-9]+)", "supplier_gstin")
    buyer_match = re.search(r"Buyer:\s*(.+?)\s*\(([A-Z0-9]+)\)", text)
    brand = buyer_match.group(1).strip() if buyer_match else None
    buyer_gstin = buyer_match.group(2).strip() if buyer_match else None

    inv_no, inv_snip = find(r"Invoice No:\s*([^\s|]+)", "invoice_no")
    date_raw, date_snip = find(r"Date:\s*([A-Za-z0-9,\-/ ]+?)\s*\|", "date")
    po_no, po_snip = find(r"PO No:\s*([^\s|]+)", "po_no")
    subtotal_s, sub_snip = find(r"Subtotal:\s*([0-9.]+)", "subtotal")
    freight_s, _ = find(r"Freight:\s*([0-9.]+)", "freight")
    cgst_s, _ = find(r"CGST:\s*([0-9.]+)", "cgst")
    sgst_s, _ = find(r"SGST:\s*([0-9.]+)", "sgst")
    igst_s, _ = find(r"IGST:\s*([0-9.]+)", "igst")
    total_s, tot_snip = find(r"Grand Total \(INR\):\s*([0-9.]+)", "total")

    # Parse line items: SKU  Description (GST X%)  qty  unit_price  line_total
    lines: list[LineItem] = []
    line_pattern = re.compile(
        r"^(SKU-\d+)\s*\n(.+?)\s*\(GST\s*([0-9.]+)%\)\s*\n([0-9.]+)\s*\n([0-9.]+)\s*\n([0-9.]+)",
        re.MULTILINE,
    )
    for m in line_pattern.finditer(text):
        lines.append(
            LineItem(
                sku=m.group(1).strip(),
                description=m.group(2).strip(),
                pack_size=1,
                qty=Decimal(m.group(4)),
                unit="pcs",
                unit_price=Decimal(m.group(5)),
                gst_rate=Decimal(m.group(3)),
                line_total=Decimal(m.group(6)),
            )
        )

    if not lines:
        # Alternative single-line-per-row text extraction
        row_pattern = re.compile(
            r"(SKU-\d+)\s+(.+?)\s+\(GST\s*([0-9.]+)%\)\s+([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)"
        )
        for m in row_pattern.finditer(text):
            lines.append(
                LineItem(
                    sku=m.group(1).strip(),
                    description=m.group(2).strip(),
                    pack_size=1,
                    qty=Decimal(m.group(4)),
                    unit="pcs",
                    unit_price=Decimal(m.group(5)),
                    gst_rate=Decimal(m.group(3)),
                    line_total=Decimal(m.group(6)),
                )
            )

    if not lines:
        raise ValueError("No line items parsed from text layer")

    return ExtractedInvoicePayload(
        supplier=supplier,
        supplier_gstin=sup_gstin,
        buyer_gstin=buyer_gstin,
        brand=brand,
        invoice_no=inv_no,
        date=_parse_date_flexible(date_raw),
        po_no=po_no,
        lines=lines,
        freight=Decimal(freight_s),
        cgst=Decimal(cgst_s),
        sgst=Decimal(sgst_s),
        igst=Decimal(igst_s),
        subtotal=Decimal(subtotal_s),
        total=Decimal(total_s),
        snippets={
            "supplier": sup_snip,
            "supplier_gstin": gstin_snip,
            "invoice_no": inv_snip,
            "date": date_snip,
            "po_no": po_snip,
            "subtotal": sub_snip,
            "total": tot_snip,
        },
    )


def _norm_ws(s: str) -> str:
    return " ".join(s.split())


def verify_single_pass(payload: ExtractedInvoicePayload, source_text: Optional[str]) -> list[str]:
    """Verify quoted snippets exist in source_text (if given) and line sums equal totals."""
    errors: list[str] = []
    if source_text is not None:
        norm_source = _norm_ws(source_text)
        for field in SNIPPET_REQUIRED_FIELDS:
            snippet = payload.snippets.get(field, "").strip()
            if not snippet:
                errors.append(f"MISSING_SNIPPET:{field}")
            elif _norm_ws(snippet) not in norm_source:
                errors.append(f"SNIPPET_NOT_IN_SOURCE:{field}")

    line_sum = sum((l.line_total for l in payload.lines), Decimal("0.00"))
    if abs(line_sum - payload.subtotal) > Decimal("1.00"):
        errors.append(f"LINE_SUM_MISMATCH:expected={line_sum},actual={payload.subtotal}")

    expected_total = payload.subtotal + payload.freight + payload.cgst + payload.sgst + payload.igst
    if abs(expected_total - payload.total) > Decimal("1.00"):
        errors.append(f"TOTAL_MISMATCH:expected={expected_total},actual={payload.total}")

    return errors


def compare_passes(pass_a: ExtractedInvoicePayload, pass_b: ExtractedInvoicePayload) -> list[str]:
    """Compare Pass A and Pass B on all key fields and line items. Never picks a winner."""
    disagreements: list[str] = []
    for field in KEY_FIELDS:
        val_a = getattr(pass_a, field)
        val_b = getattr(pass_b, field)
        if val_a != val_b:
            disagreements.append(f"{field}:pass_a={val_a}|pass_b={val_b}")

    if len(pass_a.lines) != len(pass_b.lines):
        disagreements.append(f"lines_count:pass_a={len(pass_a.lines)}|pass_b={len(pass_b.lines)}")
    else:
        for idx, (la, lb) in enumerate(zip(pass_a.lines, pass_b.lines)):
            if la.sku != lb.sku or la.qty != lb.qty or la.unit_price != lb.unit_price or la.line_total != lb.line_total:
                disagreements.append(f"lines[{idx}]:pass_a={la.sku}:{la.qty}@{la.unit_price}|pass_b={lb.sku}:{lb.qty}@{lb.unit_price}")

    return disagreements


def extract_invoice_two_pass(
    pdf_path: Path,
    invoice_id: str,
    text_extractor_fn: Optional[Callable[[str], ExtractedInvoicePayload | dict | str]] = None,
    vision_extractor_fn: Optional[Callable[[list[bytes]], ExtractedInvoicePayload | dict | str]] = None,
    ocr_fn: Optional[Callable[[list[bytes]], str]] = None,
) -> ExtractionResult:
    """Run Pass A (text layer or OCR) and Pass B (rendered page images) and cross-verify."""
    errors: list[str] = []
    text_layer = extract_text_layer(pdf_path)
    is_image_only = len(text_layer) == 0
    page_images = render_pdf_pages(pdf_path)

    source_text: Optional[str] = text_layer
    if is_image_only:
        try:
            source_text = (ocr_fn or default_ocr)(page_images)
        except Exception as exc:
            errors.append(f"PASS_A_OCR_ERROR:{exc}")
            source_text = None

    pass_a: Optional[ExtractedInvoicePayload] = None
    if source_text:
        try:
            raw_a = text_extractor_fn(source_text) if text_extractor_fn else parse_text_layer_fallback(source_text)
            if isinstance(raw_a, str):
                pass_a = ExtractedInvoicePayload.model_validate_json(raw_a)
            elif isinstance(raw_a, dict):
                pass_a = ExtractedInvoicePayload.model_validate(raw_a)
            else:
                pass_a = raw_a
            errors.extend(f"PASS_A_{e}" for e in verify_single_pass(pass_a, source_text))
        except (ValidationError, ValueError, InvalidOperation) as exc:
            errors.append(f"PASS_A_ERROR:{exc}")

    pass_b: Optional[ExtractedInvoicePayload] = None
    if vision_extractor_fn is not None:
        try:
            raw_b = vision_extractor_fn(page_images)
            if isinstance(raw_b, str):
                pass_b = ExtractedInvoicePayload.model_validate_json(raw_b)
            elif isinstance(raw_b, dict):
                pass_b = ExtractedInvoicePayload.model_validate(raw_b)
            else:
                pass_b = raw_b
            errors.extend(f"PASS_B_{e}" for e in verify_single_pass(pass_b, None))
        except (ValidationError, ValueError, InvalidOperation) as exc:
            errors.append(f"PASS_B_ERROR:{exc}")
    else:
        errors.append("PASS_B_UNAVAILABLE:no_vision_model_configured")

    disagreements: list[str] = []
    if pass_a is not None and pass_b is not None:
        disagreements = compare_passes(pass_a, pass_b)

    verified = pass_a is not None and pass_b is not None and not errors and not disagreements
    return ExtractionResult(
        invoice_id=invoice_id,
        is_image_only=is_image_only,
        pass_a=pass_a,
        pass_b=pass_b,
        verified=verified,
        in_review_queue=not verified,
        errors=errors,
        disagreements=disagreements,
    )


def evaluate_pdf_extraction(
    pdf_dir: Path,
    truth_path: Path,
    text_extractor_fn: Optional[Callable[[str], ExtractedInvoicePayload | dict | str]] = None,
    vision_extractor_fn: Optional[Callable[[list[bytes]], ExtractedInvoicePayload | dict | str]] = None,
    ocr_fn: Optional[Callable[[list[bytes]], str]] = None,
) -> dict:
    """Compute field-level extraction accuracy across the 20-PDF smoke test."""
    manifest = json.loads(truth_path.read_text(encoding="utf-8"))
    field_hits = {f: 0 for f in KEY_FIELDS}
    field_totals = {f: 0 for f in KEY_FIELDS}
    results: list[dict] = []

    for item in manifest:
        truth = Invoice.model_validate(item["ground_truth"])
        res = extract_invoice_two_pass(
            pdf_dir / item["pdf_file"],
            invoice_id=truth.id,
            text_extractor_fn=text_extractor_fn,
            vision_extractor_fn=vision_extractor_fn,
            ocr_fn=ocr_fn,
        )
        candidate = res.pass_a if res.pass_a is not None else res.pass_b
        for f in KEY_FIELDS:
            field_totals[f] += 1
            if candidate is not None and getattr(candidate, f) == getattr(truth, f):
                field_hits[f] += 1
        results.append(res.model_dump(mode="json"))

    field_accuracy = {
        f: round(field_hits[f] / field_totals[f], 4) if field_totals[f] else 0.0
        for f in KEY_FIELDS
    }
    return {
        "sample_size": len(manifest),
        "note": "20 PDFs is a smoke test, not proof of accuracy.",
        "field_accuracy": field_accuracy,
        "verified_count": sum(1 for r in results if r["verified"]),
        "review_queue_count": sum(1 for r in results if r["in_review_queue"]),
        "results": results,
    }
