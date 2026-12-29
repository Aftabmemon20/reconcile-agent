# Demo Video Script (Target: ~95–105 seconds, max 110s)

> **Note:** All data shown is synthetic. Every metric cited comes directly from `backend/results/holdout_eval.json`.

**[0:00 – 0:15] Problem & Core Rule**
"This is a 3-way invoice reconciliation prototype for e-commerce back-office teams. All data here is synthetic. One strict product rule: a human approves any action that moves money—the agent never pays; it only marks invoices `MATCHED` for a payment batch, or routes exceptions to a review queue."

**[0:15 – 0:40] 120 vs 108 Demo Case**
"Here is the Exception Review Queue, sorted by money at risk. On the 120-billed vs 108-received case: when `as_of_date` is inside the PO delivery window, `v2` outputs `WAIT_SECOND_GRN`. Once the window closes, it outputs `HOLD_PAYMENT` and suggests a credit note. The reviewer sees the invoice, PO, and GRN side by side with the differing quantity highlighted, and records a decision in SQLite."

**[0:40 – 0:55] Caught Error**
"Every arithmetic, GST split, price-creep, and duplicate check runs deterministically in `Decimal` rules—never in an LLM. On the 300-invoice unseen holdout, `v2` caught all 38 `HOLD_PAYMENT` and 4 `WAIT_SECOND_GRN` cases with zero bad payouts missed (`Rs 0.00`)."

**[0:55 – 1:15] Miss / Limitation**
"What failed or is limited? On the 300-invoice holdout, 1 `HOLD_PAYMENT` invoice was routed to `NEEDS_REVIEW` (`AMBIGUOUS_SKU_OR_PACK_SIZE`)—still captured in the queue, so `0` silent misses, but `299/300` gives a 95% Clopper-Pearson lower bound of `98.43%`, below `99%`, so we do *not* claim 99%. Also, all data is synthetic and our 20-PDF set is only a smoke test."

**[1:15 – 1:40] Eval Table**
"In the Eval Table, `v1`—a single-call LLM on a stratified 60-invoice holdout slice—got `75%` accuracy (`45/60`), missed `5` bad payouts worth `Rs 96,762.49`, had `6` silent misses, and took `14s` p95. `v2` hit `99.67%` (`299/300`) with `0` bad payouts missed, `100%` error capture, `0.42 ms` p95 latency, `$0.0000` cost, and a `2.5%` audit sample (`5` unqueued invoices)."
