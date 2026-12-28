"""Tests for PDF generation and 2-pass extraction + verification (Phase 4)."""

import json

import fitz

from extractor import evaluate_pdf_extraction, extract_invoice_two_pass, parse_text_layer_fallback
from generate_pdfs import generate_pdfs
from schemas import Invoice


def test_generate_20_pdfs_with_layouts_twopage_and_scanned(tmp_path):
    summary = generate_pdfs(output_dir=tmp_path, seed=101)
    assert summary["total_pdfs"] == 20
    assert summary["image_only"] == 4
    assert summary["two_page"] == 1

    manifest = json.loads((tmp_path / "ground_truth.json").read_text(encoding="utf-8"))
    assert len({m["layout"] for m in manifest}) == 4

    # Verify two-page invoice actually has 2 pages
    doc_2p = fitz.open(str(tmp_path / "INV-PDF-010.pdf"))
    assert len(doc_2p) == 2
    doc_2p.close()

    # Verify image-only PDFs have no text layer
    for m in manifest:
        if m["is_image_only"]:
            doc = fitz.open(str(tmp_path / m["pdf_file"]))
            assert doc[0].get_text("text").strip() == ""
            doc.close()


def test_two_pass_agreement_and_disagreement_flags_review_queue(tmp_path):
    generate_pdfs(output_dir=tmp_path, seed=101)
    manifest = json.loads((tmp_path / "ground_truth.json").read_text(encoding="utf-8"))
    truth_by_id = {m["invoice_id"]: Invoice.model_validate(m["ground_truth"]) for m in manifest}

    # Case 1: Vision pass agrees with Pass A on INV-PDF-001 -> verified, not queued
    def agreeing_vision(_images):
        t = truth_by_id["INV-PDF-001"]
        return {
            "supplier": t.supplier,
            "supplier_gstin": t.supplier_gstin,
            "buyer_gstin": t.buyer_gstin,
            "brand": t.brand,
            "invoice_no": t.invoice_no,
            "date": t.date.isoformat(),
            "po_no": t.po_no,
            "lines": [l.model_dump(mode="json") for l in t.lines],
            "freight": str(t.freight),
            "cgst": str(t.cgst),
            "sgst": str(t.sgst),
            "igst": str(t.igst),
            "subtotal": str(t.subtotal),
            "total": str(t.total),
            "snippets": {},
        }

    res_ok = extract_invoice_two_pass(
        tmp_path / "INV-PDF-001.pdf",
        invoice_id="INV-PDF-001",
        vision_extractor_fn=agreeing_vision,
    )
    assert res_ok.verified is True
    assert res_ok.in_review_queue is False

    # Case 2: Vision pass disagrees on total -> queued, never silently picks a winner
    def disagreeing_vision(_images):
        data = agreeing_vision(_images)
        data["total"] = "99999.00"
        return data

    res_diff = extract_invoice_two_pass(
        tmp_path / "INV-PDF-001.pdf",
        invoice_id="INV-PDF-001",
        vision_extractor_fn=disagreeing_vision,
    )
    assert res_diff.verified is False
    assert res_diff.in_review_queue is True
    assert any("total:" in d for d in res_diff.disagreements)


def test_smoke_eval_reports_field_accuracy_on_16_text_pdfs(tmp_path):
    generate_pdfs(output_dir=tmp_path, seed=101)
    manifest = json.loads((tmp_path / "ground_truth.json").read_text(encoding="utf-8"))
    truth_by_id = {m["invoice_id"]: Invoice.model_validate(m["ground_truth"]) for m in manifest}

    # Check Pass A text-layer extraction accuracy across all 16 text-layer PDFs
    report = evaluate_pdf_extraction(tmp_path, tmp_path / "ground_truth.json")
    assert report["sample_size"] == 20
    assert "smoke test" in report["note"]
    # 16/20 text-layer PDFs should match all key fields accurately (>= 0.80); 4 image-only have no local OCR binary
    assert report["field_accuracy"]["invoice_no"] >= 0.80
    assert report["field_accuracy"]["total"] >= 0.80
    assert report["review_queue_count"] == 20  # Since no vision model was passed, Pass B is unavailable
