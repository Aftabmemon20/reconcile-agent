# Demo Video Script (Target: ~95–105 seconds, max 110s)

> **Note:** All data shown is synthetic. Every metric cited comes directly from `backend/results/holdout_eval.json`.

**[0:00 – 0:15] Problem & Core Rule**
"This is a 3-way invoice reconciliation prototype for e-commerce back-office teams. All data here is synthetic. One strict product rule: a human approves any action that moves money—the agent never pays; it only marks invoices `MATCHED` for a payment batch, or routes exceptions to a review queue."

**[0:15 – 0:40] 120 vs 108 Demo Case**
"Here is the Exception Review Queue, sorted by money at risk. On the 120-billed vs 108-received case: when `as_of_date` is inside the PO delivery window, `v2` outputs `WAIT_SECOND_GRN`. Once the window closes, it outputs `HOLD_PAYMENT` and suggests a credit note. The reviewer sees the invoice, PO, and GRN side by side with the differing quantity highlighted, and records a decision in SQLite."

**[0:40 – 0:55] Caught Error**
"Every arithmetic, GST split, price-creep, and duplicate check runs deterministically in `Decimal` rules—never in an LLM. On the 300-invoice unseen holdout, `v2` caught all 38 `HOLD_PAYMENT` and 4 `WAIT_SECOND_GRN` cases with zero bad payouts missed (`Rs 0.00`)."

**[0:55 – 1:15] Miss / Limitation**
"What failed or is limited? On the 300-invoice holdout, 1 `HOLD_PAYMENT` invoice was routed to `NEEDS_REVIEW` (`AMBIGUOUS_SKU_OR_PACK_SIZE`)—still captured in the queue, so `0` silent misses, but `299/300` gives a 95% Clopper-Pearson lower bound of `98.43%`, below `99%`, so we do *not* claim 99%. Also, `v1` hit Gemini free-tier `429` rate limits, and all data is synthetic."

**[1:15 – 1:40] Eval Table**
"In the Eval Table, `v2` hits `99.67%` accuracy (`299/300`) with `100%` error capture, `0` bad payouts missed, `0.46 ms` p95 latency, `$0.0000` rules-first cost, and a separate `2.5%` audit sample (`2` unqueued invoices) to monitor silent misses."
