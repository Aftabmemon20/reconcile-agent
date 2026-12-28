# 3-Way Reconciliation Decision Policy

This document is the **single source of truth** for invoice reconciliation decisions.
Every invoice is evaluated against its Purchase Order (PO), all Goods Receipt Notes (GRNs) for that PO, and previously accepted invoices for that PO.

## Core Principles

1. **Human-in-the-loop for money movement:** The agent never initiates payments. `MATCHED` means the invoice is ready to enter a payment batch that a human approves.
2. **All money is exact (`Decimal`), all dates are ISO 8601 (`YYYY-MM-DD`).**
3. **Deterministic window checks:** Delivery window checks use the invoice's `as_of_date`, never the system clock.
   - Window **open**: `as_of_date <= po.delivery_window_end` (inclusive of the last day).
   - Window **closed**: `as_of_date > po.delivery_window_end`.
4. **Precedence:** Evaluate all rules and record **all** applicable `reason_codes` and `evidence`. The final `decision` is determined by the **first matching rule** in the precedence order below.
5. **`in_review_queue` is independent of `decision`:** Even a `MATCHED` invoice can be flagged `in_review_queue = True` (for example, high invoice amount, extractor disagreement, or low SKU match margin).
6. **`money_at_risk`:** Set to `Decimal("0.00")` when `decision == MATCHED`, and `invoice.total` for `HOLD_PAYMENT`, `WAIT_SECOND_GRN`, or `NEEDS_REVIEW`.

---

## Decision Precedence (First Match Wins)

### 1. Document Readability, PO Existence, and Supplier Identity -> `NEEDS_REVIEW`
Trigger `NEEDS_REVIEW` if any of the following hold:
- **Unreadable document** (`is_readable == False`, missing/corrupt required fields, or extraction failure).
- **Missing or unknown PO** (`invoice.po_no` is empty or does not match any known PO).
- **Supplier mismatch**:
  - Normalized supplier name on the invoice does not match the PO supplier name, OR
  - Both invoice and PO carry `supplier_gstin` and they do not match (after stripping/uppercasing).

### 2. Duplicate or Near-Duplicate Invoice -> `HOLD_PAYMENT`
Trigger `HOLD_PAYMENT` if the invoice matches any prior invoice in the batch/history:
- **Exact duplicate:** Same normalized `supplier_gstin` AND same normalized `invoice_no` (case-insensitive, ignoring spaces, hyphens, slashes, and leading zeros in numeric segments).
- **Near-duplicate:** Same supplier (by `supplier_gstin` or normalized name), same `po_no`, same `total` (within Rs 1.00), matching line items (same SKUs and quantities), and invoice dates within **7 days** of each other (`abs(inv.date - prior.date) <= 7 days`).

### 3. Arithmetic, GST Drift, or Tax Split Error -> `HOLD_PAYMENT`
Trigger `HOLD_PAYMENT` if any of the following exceed **Rs 1.00** tolerance (`abs(expected - actual) > Decimal("1.00")`):
- **Line total mismatch:** `line.qty * line.unit_price` vs `line.line_total`.
- **Subtotal mismatch:** `sum(line.line_total)` vs `invoice.subtotal`.
- **GST amount drift:** Expected GST across lines (`sum(line.line_total * line.gst_rate / 100)`) plus GST on freight (if applicable, or line GST sum when freight is untaxed/separately stated — see note below) vs `invoice.cgst + invoice.sgst + invoice.igst`.
  - *Note on freight GST:* Expected total tax = `sum(line.line_total * line.gst_rate / 100)`. Expected grand total = `invoice.subtotal + invoice.freight + invoice.cgst + invoice.sgst + invoice.igst`.
- **Grand total mismatch:** `invoice.subtotal + invoice.freight + invoice.cgst + invoice.sgst + invoice.igst` vs `invoice.total`.
- **Wrong CGST/SGST vs IGST split:** When both `supplier_gstin` and `buyer_gstin` are present:
  - First 2 digits match (intra-state): `igst` must be `0` (within Rs 1.00) and `cgst` and `sgst` must each be ~half of total GST (within Rs 1.00 of each other and total).
  - First 2 digits differ (inter-state): `cgst` and `sgst` must both be `0` (within Rs 1.00) and `igst` must carry the total GST.

### 4. Unit Price Overcharge or Unapproved Freight -> `HOLD_PAYMENT`
Trigger `HOLD_PAYMENT` if:
- **Unit price above PO price:** For any matched SKU (per base unit), `invoice_base_unit_price - po_base_unit_price > Decimal("0.01")`. (Prices at or below PO price are allowed.)
- **Unapproved freight:** `invoice.freight - po.agreed_freight > Decimal("0.01")`.

### 5. Ambiguous SKU or Pack-Size Mapping -> `NEEDS_REVIEW`
Trigger `NEEDS_REVIEW` if:
- An invoice line's SKU/description cannot be unambiguously mapped to a single SKU on the PO, OR
- Pack-size conversion between invoice, PO, and GRN is not explicit (for example, invoice bills in `case` or `box` without an explicit `pack_size` multiplier to base units, or `pack_size` differs from PO without an explicit conversion).

### 6. Quantity Reconciliation (Per SKU, in Base Units)
Convert all quantities to base units (`qty * pack_size` when conversion is explicit). For each SKU on the PO:
- `ordered` = PO ordered quantity in base units.
- `billed_total` = sum of base units on previously accepted (`MATCHED`) invoices for this PO + base units on this invoice.
- `accepted` = `sum(grn_line.received_qty * grn_line.pack_size) - sum(grn_line.rejected_qty * grn_line.pack_size)` across all GRNs for this PO.

Apply in order:
1. **`billed_total > ordered`** -> `HOLD_PAYMENT` (over-billed beyond PO quantity).
2. **`billed_total > accepted` and delivery window is OPEN** (`as_of_date <= po.delivery_window_end`) -> `WAIT_SECOND_GRN` (partial receipt; wait for remaining delivery/GRN within window).
3. **`billed_total > accepted` and delivery window is CLOSED** (`as_of_date > po.delivery_window_end`) -> `HOLD_PAYMENT` (short shipment after window close; suggest credit note).

### 7. Otherwise -> `MATCHED`
If none of Rules 1–6 triggered:
- Decision is `MATCHED`.
- Ready for human-approved payment batch.
