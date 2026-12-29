# 3-Way Invoice Reconciliation Agent + Eval Harness

> **Synthetic Data Notice:** All brands, suppliers, GSTINs, POs, GRNs, invoices, and metrics in this repository are **100% synthetic**.
> **Core Product Rule:** A human approves any action that moves money. The agent never initiates payments; `MATCHED` means ready for a human-approved payment batch.

## Problem

E-commerce finance teams match supplier invoices against Purchase Orders (POs) and Goods Receipt Notes (GRNs). Two key questions:
1. **How do we find the agent's wrong decisions without reviewing every invoice?** Route every non-`MATCHED` decision, rule failure, two-pass disagreement, low SKU-mapping margin, new supplier/layout, and high-value invoice (`> Rs 1,00,000`) to a human review queue, and separately draw a seeded `2.5%` random audit sample from unqueued invoices to estimate the silent miss rate.
2. **How do we test whether a new version really reaches 99%?** Evaluate against an unseen 300-invoice holdout and require the **one-sided 95% Clopper-Pearson lower bound** to be `>= 99.0%` (`300/300` -> `99.01%`, `299/300` -> `98.43%`).

## Architecture

```mermaid
flowchart LR
    PDF["Invoice PDF / JSON"] --> EXT["2-Pass Extractor (Text/OCR + Vision)"]
    EXT -->|"Disagreement / Error"| QUEUE["Human Review Queue"]
    EXT -->|"Verified"| RULES["Deterministic Rules (Decimal, policy.md)"]
    RULES -->|"Unresolved SKU / GRN Remarks"| LLM["2-Pass LLM Helper"]
    LLM --> ROUTER["Router + 2.5% Audit Sample"]
    RULES --> ROUTER
    ROUTER -->|"Queued"| QUEUE
    ROUTER -->|"Unqueued"| BATCH["Ready for Human Payment Batch"]
```

## Why Rules vs. LLM

- **Deterministic rules (`rules.py`)** handle all arithmetic, GST splits (CGST/SGST vs IGST), tolerances (`Rs 1.00` arithmetic/GST, `Rs 0.01` price/freight), normalized duplicate detection, and delivery-window checks (`as_of_date <= delivery_window_end`) using exact `Decimal` math.
- **LLMs (`matcher.py` v2)** are called in **two independent passes** *only* when rules cannot resolve a SKU description or when GRNs contain free-text remarks. The LLM never performs arithmetic, and LLM self-reported confidence is never used as a routing gate.

## Decision Policy

See [backend/policy.md](backend/policy.md) for the full 7-level precedence (`NEEDS_REVIEW`, `HOLD_PAYMENT`, `WAIT_SECOND_GRN`, `MATCHED`).

Example demo case (**120 billed vs 108 received**):
- If `as_of_date <= delivery_window_end` -> `WAIT_SECOND_GRN`
- If `as_of_date > delivery_window_end` -> `HOLD_PAYMENT` (suggest credit note)

## Measured Results

Results below come directly from [backend/results/holdout_eval.json](backend/results/holdout_eval.json) (`eval.py --dataset data/holdout --tag holdout --no-v1` on the 300-invoice unseen holdout).

| Metric | v1 (Single-Call LLM) | v2 (Rules-First + 2-Pass) |
| --- | --- | --- |
| Sample Size | Not completed (Gemini free-tier `429` RPM limit) | `300` |
| Decision Accuracy | — | `99.67%` (`299/300`) |
| 95% Clopper-Pearson Lower Bound | — | `98.43%` (`claims_99_percent: false`) |
| Bad Payouts Missed | — | `0` (`Rs 0.00`) |
| Error Capture Rate | — | `100.00%` (`1/1` wrong) |
| Silent Misses | — | `0` |
| Review Queue % | — | `66.67%` (`200` invoices; `NEW_SUPPLIER` flagged after first 10) |
| 2.5% Seeded Audit Sample | — | `2` invoices (`INV-HLD-0192`, `INV-HLD-0023`) |
| p95 Latency | — | `0.46 ms` |
| Cost / 300 Invoices | — | `$0.0000` |

> **Public Demo Note:** Public demo serves precomputed outputs from `eval.py` (synthetic data); full runnable LLM pipeline is in the repo.

## What Failed / Open Gaps

- **1 holdout failure (`299/300`):** 1 `HOLD_PAYMENT` invoice was classified as `NEEDS_REVIEW` (`AMBIGUOUS_SKU_OR_PACK_SIZE`) — it was still captured in the review queue (`error_capture_rate: 1.0`, `0` bad payouts missed). Because the 95% Clopper-Pearson lower bound is `98.43%` (`< 99.0%`), we do **not** claim 99%.
- **`v1` baseline on 300 holdout:** Gemini free-tier rate limits (`HTTP 429 Too Many Requests`) prevented completing all 300 sequential `v1` calls in one run.
- **Image-only PDFs:** Local `tesseract` is not installed in this environment, so the 4 scanned/rotated PDFs trigger `PASS_A_OCR_ERROR` and route safely to the review queue rather than failing silently.

## Limitations

1. **Synthetic data:** All invoices, POs, GRNs, brands, and GSTINs are synthetic.
2. **Small PDF set:** 20 PDFs is a smoke test, not proof of extraction accuracy.
3. **Same author:** The same team wrote `policy.md` and the dev data generator.
4. **No real users:** Reviewer actions have not been tested with an actual AP team.
5. **Ephemeral SQLite on free hosting:** Free Render instances can wipe local SQLite (`review_actions.db`) on restart.

## How to Run Locally

### Backend (FastAPI, zero runtime LLM calls)
```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

### Run Backend Tests
```bash
cd backend
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=. python -m pytest tests -v
```

### Frontend (Next.js)
```bash
cd frontend
npm install
NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev
```

## Deploy

- **Backend (Render):** Use [render.yaml](render.yaml) (`uvicorn main:app --host 0.0.0.0 --port $PORT --workers 1` keeps memory well under 512 MB).
- **Frontend (Vercel):** Set root directory to `frontend` and `NEXT_PUBLIC_API_URL` to the Render URL.
