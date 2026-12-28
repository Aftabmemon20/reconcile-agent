# Demo Video Script (Target: ~95–105 seconds, max 110s)

> **Note:** All data shown is synthetic. Every metric cited comes directly from `backend/results/dev_eval.json`.

**[0:00 – 0:15] Problem & Core Rule**
"This is a 3-way invoice reconciliation prototype for e-commerce back-office teams. All data here is synthetic. One strict product rule: a human approves any action that moves money—the agent never pays; it only marks invoices `MATCHED` for a payment batch, or routes exceptions to a review queue."

**[0:15 – 0:40] 120 vs 108 Demo Case**
"Here is the Exception Review Queue, sorted by money at risk. Look at `INV-DEV-001`: the supplier billed 120 units, but the warehouse GRN recorded 108. Because `as_of_date` is still inside the PO delivery window, `v2` outputs `WAIT_SECOND_GRN`. On `INV-DEV-002`—same 120 vs 108—the delivery window has closed, so it outputs `HOLD_PAYMENT` and suggests a credit note. The reviewer sees the invoice, PO, and GRN side by side with the differing quantity highlighted, and records a decision in SQLite."

**[0:40 – 0:55] Caught Error**
"Every arithmetic, GST split, price-creep, and duplicate check runs deterministically in `Decimal` rules—never in an LLM. Even a valid `MATCHED` invoice over Rs 1,00,000 is still routed to the queue, which is why 19% of our dev set is queued."

**[0:55 – 1:15] Miss / Limitation**
"What's the limitation? First, all data is synthetic, and our 20-PDF set—including 4 rotated scanned PDFs—is a smoke test, not proof of extraction accuracy; without local OCR or a vision key, scanned PDFs route safely to review. Second, 100 out of 100 on dev only gives a 95% Clopper-Pearson lower bound of 97.05%, so we do *not* claim 99% yet."

**[1:15 – 1:40] Eval Table**
"In the Eval Table, `v2` hits 100% on the 100-invoice dev set with zero bad payouts missed (`Rs 0.00`), `0.36 ms` p95 latency, `$0.0000` LLM cost per 300 invoices, and a separate 2.5% random audit sample (`2` invoices) on unqueued items to monitor silent misses. Next step is running `v1` and `v2` on an unseen 300-invoice holdout."
