export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

export interface QueueItem {
  invoice_id: string;
  invoice_no: string;
  brand: string;
  supplier: string;
  po_no: string | null;
  date: string;
  as_of_date: string;
  total: string;
  decision: "MATCHED" | "HOLD_PAYMENT" | "WAIT_SECOND_GRN" | "NEEDS_REVIEW";
  money_at_risk: string;
  reason_codes: string[];
  queue_reasons: string[];
  in_review_queue: boolean;
  latest_review_action: ReviewAction | null;
}

export interface LineItem {
  sku: string;
  description: string;
  pack_size: number;
  qty: string;
  unit: string;
  unit_price: string;
  gst_rate: string;
  line_total: string;
}

export interface Evidence {
  document: string;
  field: string;
  expected: string;
  actual: string;
  snippet?: string | null;
}

export interface ReviewAction {
  id: number;
  invoice_id: string;
  action: "approve" | "hold" | "wait_for_grn" | "request_credit_note";
  reviewer_note: string;
  timestamp: string;
}

export interface InvoiceDetailResponse {
  synthetic_data: boolean;
  invoice: {
    id: string;
    brand: string;
    supplier: string;
    supplier_gstin: string;
    buyer_gstin: string | null;
    invoice_no: string;
    date: string;
    as_of_date: string;
    po_no: string | null;
    lines: LineItem[];
    freight: string;
    cgst: string;
    sgst: string;
    igst: string;
    subtotal: string;
    total: string;
    is_readable: boolean;
  };
  purchase_order: {
    po_no: string;
    brand: string;
    supplier: string;
    supplier_gstin: string | null;
    buyer_gstin: string | null;
    lines: LineItem[];
    agreed_freight: string;
    delivery_window_end: string;
  } | null;
  grns: Array<{
    grn_no: string;
    po_no: string;
    date: string;
    remarks: string | null;
    lines: Array<{
      sku: string;
      received_qty: string;
      rejected_qty: string;
      pack_size: number;
      remarks: string | null;
    }>;
  }>;
  decision: {
    invoice_id: string;
    decision: string;
    reason_codes: string[];
    evidence: Evidence[];
    money_at_risk: string;
    in_review_queue: boolean;
    queue_reasons: string[];
  } | null;
  pdf_url: string | null;
  review_history: ReviewAction[];
}

export interface EvalModelMetrics {
  sample_size: number;
  correct: number;
  decision_accuracy: number;
  accuracy_lower_bound_95: number;
  claims_99_percent: boolean;
  bad_payouts_missed_count: number;
  bad_payouts_missed_rupees: string;
  wrong_count: number;
  error_capture_count: number;
  error_capture_rate: number;
  silent_misses_count: number;
  audit_sample_count: number;
  review_queue_count: number;
  review_queue_pct: number;
  p95_latency_ms: number;
  llm_calls_made?: number;
  cost_per_300_usd: string;
  stratified_slice?: boolean;
  full_dataset_size?: number;
  per_class: Record<
    string,
    { support: number; precision: number; recall: number }
  >;
}

export interface PDFSmokeEval {
  sample_size: number;
  note: string;
  field_accuracy: Record<string, number>;
  verified_count: number;
  review_queue_count: number;
}

export interface EvalResponse {
  synthetic_data: boolean;
  dataset: string;
  label_tag?: string;
  v1?: EvalModelMetrics;
  v2?: EvalModelMetrics;
  pdf_smoke?: PDFSmokeEval | null;
}

export async function fetchQueue(): Promise<{ dataset: string; items: QueueItem[] }> {
  const res = await fetch(`${API_BASE}/queue`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Failed to load queue (${res.status})`);
  return res.json();
}

export async function fetchInvoiceDetail(id: string): Promise<InvoiceDetailResponse> {
  const res = await fetch(`${API_BASE}/invoice/${encodeURIComponent(id)}`, {
    cache: "no-store",
  });
  if (!res.ok) throw new Error(`Failed to load invoice ${id} (${res.status})`);
  return res.json();
}

export async function postReviewAction(
  invoice_id: string,
  action: "approve" | "hold" | "wait_for_grn" | "request_credit_note",
  reviewer_note: string
): Promise<ReviewAction> {
  const res = await fetch(`${API_BASE}/decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ invoice_id, action, reviewer_note }),
  });
  if (!res.ok) throw new Error(`Failed to record action (${res.status})`);
  return res.json();
}

export async function fetchEval(): Promise<EvalResponse> {
  const res = await fetch(`${API_BASE}/eval`, { cache: "no-store" });
  if (!res.ok) throw new Error(`Failed to load eval (${res.status})`);
  return res.json();
}
