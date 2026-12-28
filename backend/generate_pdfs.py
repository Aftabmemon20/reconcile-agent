"""Generate 20 synthetic PDF invoices across 4+ layouts (Phase 4).

Includes multi-line items, GST tables, varied column names and date formats,
a two-page invoice, and 4 image-only (scanned-looking, slightly rotated) PDFs.
Saves ground-truth Invoice records to backend/data/pdfs/ground_truth.json.
"""

from datetime import date, timedelta
from decimal import Decimal
import io
import json
from pathlib import Path
import random

import fitz  # PyMuPDF
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from schemas import Invoice, LineItem

PDF_DIR = Path(__file__).resolve().parent / "data" / "pdfs"

BRANDS = [
    ("Vanaura Foods", "27AAACV9999K1Z2"),
    ("Kaveri Botanics", "29AAACK8888M1Z4"),
    ("Solis Homecare", "07AAACS7777P1Z1"),
    ("Noor Pantry", "24AAACN6666Q1Z9"),
]

SUPPLIERS = [
    ("GreenField Distributors Pvt Ltd", "27AABCG1234F1Z5"),
    ("Deccan Spice & Grain Co", "29AABCD5678G1Z3"),
    ("Indus Packaging Works", "07AABCI4321H1Z8"),
    ("Saffron Ridge Exports", "27AABCS9876J1Z1"),
]

CATALOG = [
    ("SKU-101", "Organic Oat Milk 1L", Decimal("100.00"), Decimal("12.00")),
    ("SKU-102", "Cold Pressed Sesame Oil 500ml", Decimal("220.00"), Decimal("5.00")),
    ("SKU-103", "Roasted Almond Butter 250g", Decimal("340.00"), Decimal("12.00")),
    ("SKU-104", "Himalayan Pink Salt 1kg", Decimal("85.00"), Decimal("5.00")),
    ("SKU-105", "Bamboo Dish Scrub Pack", Decimal("60.00"), Decimal("18.00")),
    ("SKU-106", "Herbal Vetiver Mist 200ml", Decimal("195.00"), Decimal("18.00")),
]

DATE_FORMATS = [
    lambda d: d.strftime("%Y-%m-%d"),
    lambda d: d.strftime("%d/%m/%Y"),
    lambda d: d.strftime("%d-%b-%Y"),
    lambda d: d.strftime("%b %d, %Y"),
]

COLUMN_SETS = [
    ("SKU", "Description", "Qty", "Rate", "Line Total"),
    ("Product Code", "Particulars", "Quantity", "Unit Price", "Taxable Value"),
    ("Item Code", "Material", "Units", "Price", "Amount"),
    ("Code", "Item Name", "Pcs", "Rate (INR)", "Net Amt"),
]


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"))


def _build_pdf_invoices(seed: int = 101) -> list[Invoice]:
    rng = random.Random(seed)
    invoices: list[Invoice] = []
    base_date = date(2026, 11, 5)

    for i in range(1, 21):
        brand_name, buyer_gstin = BRANDS[(i - 1) % len(BRANDS)]
        sup_name, sup_gstin = SUPPLIERS[(i - 1) % len(SUPPLIERS)]
        inv_date = base_date + timedelta(days=i)
        n_lines = 8 if i == 10 else rng.randint(2, 4)  # Invoice 10 is 2-page

        lines: list[LineItem] = []
        for j in range(n_lines):
            sku, desc, price, gst_rate = CATALOG[(i + j) % len(CATALOG)]
            qty = Decimal(rng.randint(10, 60))
            line_total = _q2(qty * price)
            lines.append(
                LineItem(
                    sku=sku,
                    description=desc,
                    pack_size=1,
                    qty=qty,
                    unit="pcs",
                    unit_price=price,
                    gst_rate=gst_rate,
                    line_total=line_total,
                )
            )

        subtotal = sum((l.line_total for l in lines), Decimal("0.00"))
        gst_total = _q2(sum((l.line_total * l.gst_rate / Decimal("100") for l in lines), Decimal("0.00")))
        freight = Decimal("350.00") if i % 2 == 0 else Decimal("0.00")

        if sup_gstin[:2] == buyer_gstin[:2]:
            cgst = _q2(gst_total / Decimal("2"))
            sgst = _q2(gst_total - cgst)
            igst = Decimal("0.00")
        else:
            cgst = Decimal("0.00")
            sgst = Decimal("0.00")
            igst = gst_total

        total = _q2(subtotal + freight + cgst + sgst + igst)
        invoices.append(
            Invoice(
                id=f"INV-PDF-{i:03d}",
                brand=brand_name,
                supplier=sup_name,
                supplier_gstin=sup_gstin,
                buyer_gstin=buyer_gstin,
                invoice_no=f"PDF/{2026}/{i:03d}",
                date=inv_date,
                as_of_date=inv_date + timedelta(days=3),
                po_no=f"PO-PDF-{i:03d}",
                lines=lines,
                freight=freight,
                cgst=cgst,
                sgst=sgst,
                igst=igst,
                subtotal=subtotal,
                total=total,
            )
        )
    return invoices


def _render_vector_pdf(inv: Invoice, path: Path, layout_idx: int, force_two_pages: bool = False) -> None:
    pagesize = landscape(A4) if layout_idx == 3 else A4
    width, height = pagesize
    c = canvas.Canvas(str(path), pagesize=pagesize)

    date_str = DATE_FORMATS[layout_idx % len(DATE_FORMATS)](inv.date)
    col_headers = COLUMN_SETS[layout_idx % len(COLUMN_SETS)]

    # Header styling varies by layout
    y = height - 22 * mm
    c.setFont("Helvetica-Bold", 15 if layout_idx != 2 else 13)
    if layout_idx == 1:
        c.setFillColor(colors.HexColor("#1e3a5f"))
    elif layout_idx == 2:
        c.setFillColor(colors.HexColor("#2f5233"))
    else:
        c.setFillColor(colors.black)
    c.drawString(20 * mm, y, f"TAX INVOICE (SYNTHETIC) - {inv.supplier}")

    c.setFillColor(colors.black)
    c.setFont("Helvetica", 9.5)
    y -= 7 * mm
    c.drawString(20 * mm, y, f"Supplier GSTIN: {inv.supplier_gstin}   |   Buyer: {inv.brand} ({inv.buyer_gstin})")
    y -= 5.5 * mm
    c.drawString(20 * mm, y, f"Invoice No: {inv.invoice_no}   |   Date: {date_str}   |   PO No: {inv.po_no}")

    y -= 10 * mm
    # Table header
    xs = [20 * mm, 48 * mm, 118 * mm, 138 * mm, 162 * mm]
    if layout_idx == 3:
        xs = [20 * mm, 55 * mm, 155 * mm, 185 * mm, 225 * mm]

    c.setFont("Helvetica-Bold", 9.5)
    for x, h in zip(xs, col_headers):
        c.drawString(x, y, h)
    y -= 2 * mm
    c.line(20 * mm, y, width - 20 * mm, y)
    y -= 5.5 * mm

    c.setFont("Helvetica", 9)
    split_at = 4 if force_two_pages else len(inv.lines)
    for idx, line in enumerate(inv.lines):
        if force_two_pages and idx == split_at:
            c.setFont("Helvetica-Oblique", 8.5)
            c.drawString(20 * mm, 18 * mm, "Continued on Page 2...")
            c.showPage()
            y = height - 25 * mm
            c.setFont("Helvetica-Bold", 9.5)
            c.drawString(20 * mm, y, f"Invoice No: {inv.invoice_no} (Page 2)")
            y -= 8 * mm
            for x, h in zip(xs, col_headers):
                c.drawString(x, y, h)
            y -= 2 * mm
            c.line(20 * mm, y, width - 20 * mm, y)
            y -= 5.5 * mm
            c.setFont("Helvetica", 9)

        c.drawString(xs[0], y, line.sku)
        c.drawString(xs[1], y, f"{line.description} (GST {line.gst_rate}%)")
        c.drawString(xs[2], y, str(line.qty))
        c.drawString(xs[3], y, str(line.unit_price))
        c.drawString(xs[4], y, str(line.line_total))
        y -= 5.5 * mm

    y -= 4 * mm
    c.line(20 * mm, y, width - 20 * mm, y)
    y -= 6 * mm
    c.setFont("Helvetica", 9.5)
    c.drawString(20 * mm, y, f"Subtotal: {inv.subtotal}   |   Freight: {inv.freight}")
    y -= 5.5 * mm
    c.drawString(20 * mm, y, f"CGST: {inv.cgst}   |   SGST: {inv.sgst}   |   IGST: {inv.igst}")
    y -= 6.5 * mm
    c.setFont("Helvetica-Bold", 11)
    c.drawString(20 * mm, y, f"Grand Total (INR): {inv.total}")

    c.save()


def _convert_pdf_to_scanned_image_pdf(src_pdf: Path, dst_pdf: Path, angle: float, seed: int) -> None:
    """Render a PDF to a slightly rotated, noisy raster image and save as an image-only PDF."""
    doc = fitz.open(str(src_pdf))
    page = doc[0]
    pix = page.get_pixmap(dpi=150)
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    doc.close()

    # Slight rotation + subtle blur/speckle to simulate a scan
    rotated = img.rotate(angle, expand=True, fillcolor=(248, 248, 245))
    rng = random.Random(seed)
    draw = ImageDraw.Draw(rotated)
    for _ in range(180):
        rx = rng.randint(0, rotated.width - 1)
        ry = rng.randint(0, rotated.height - 1)
        draw.point((rx, ry), fill=(190, 190, 190))
    scanned = rotated.filter(ImageFilter.GaussianBlur(radius=0.35))

    buf = io.BytesIO()
    scanned.save(buf, format="PNG")
    img_doc = fitz.open()
    pdf_page = img_doc.new_page(width=A4[0], height=A4[1])
    pdf_page.insert_image(pdf_page.rect, stream=buf.getvalue())
    img_doc.save(str(dst_pdf))
    img_doc.close()


def generate_pdfs(output_dir: Path = PDF_DIR, seed: int = 101) -> dict:
    """Generate 20 synthetic PDFs (16 text-layer across 4 layouts + 4 image-only) and ground truth."""
    output_dir.mkdir(parents=True, exist_ok=True)
    invoices = _build_pdf_invoices(seed=seed)
    manifest: list[dict] = []

    for idx, inv in enumerate(invoices):
        layout_idx = idx % 4
        pdf_path = output_dir / f"{inv.id}.pdf"
        is_image_only = idx >= 16  # Last 4 are image-only scanned PDFs
        is_two_page = inv.id == "INV-PDF-010"

        if is_image_only:
            tmp_pdf = output_dir / f"_tmp_{inv.id}.pdf"
            _render_vector_pdf(inv, tmp_pdf, layout_idx=layout_idx, force_two_pages=False)
            angle = 1.4 if idx % 2 == 0 else -1.3
            _convert_pdf_to_scanned_image_pdf(tmp_pdf, pdf_path, angle=angle, seed=seed + idx)
            tmp_pdf.unlink(missing_ok=True)
        else:
            _render_vector_pdf(inv, pdf_path, layout_idx=layout_idx, force_two_pages=is_two_page)

        manifest.append(
            {
                "invoice_id": inv.id,
                "pdf_file": pdf_path.name,
                "layout": f"layout_{layout_idx + 1}",
                "is_image_only": is_image_only,
                "is_two_page": is_two_page,
                "ground_truth": inv.model_dump(mode="json"),
            }
        )

    (output_dir / "ground_truth.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {
        "total_pdfs": len(manifest),
        "image_only": sum(1 for m in manifest if m["is_image_only"]),
        "two_page": sum(1 for m in manifest if m["is_two_page"]),
    }


if __name__ == "__main__":
    summary = generate_pdfs()
    print(f"Generated PDFs: {summary}")
