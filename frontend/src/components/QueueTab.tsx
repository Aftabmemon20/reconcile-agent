"use client";

import { useEffect, useState } from "react";
import {
  API_BASE,
  InvoiceDetailResponse,
  QueueItem,
  fetchInvoiceDetail,
  fetchQueue,
  postReviewAction,
} from "@/lib/api";

const DECISION_COLORS: Record<string, string> = {
  MATCHED: "bg-emerald-100 text-emerald-800 border-emerald-200",
  WAIT_SECOND_GRN: "bg-amber-100 text-amber-800 border-amber-200",
  HOLD_PAYMENT: "bg-rose-100 text-rose-800 border-rose-200",
  NEEDS_REVIEW: "bg-indigo-100 text-indigo-800 border-indigo-200",
};

const ACTION_BUTTONS: Array<{
  action: "approve" | "hold" | "wait_for_grn" | "request_credit_note";
  label: string;
  cls: string;
}> = [
  { action: "approve", label: "Approve", cls: "bg-emerald-600 hover:bg-emerald-700 text-white" },
  { action: "hold", label: "Hold", cls: "bg-rose-600 hover:bg-rose-700 text-white" },
  { action: "wait_for_grn", label: "Wait for GRN", cls: "bg-amber-600 hover:bg-amber-700 text-white" },
  { action: "request_credit_note", label: "Request Credit Note", cls: "bg-slate-700 hover:bg-slate-800 text-white" },
];

export default function QueueTab() {
  const [items, setItems] = useState<QueueItem[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<InvoiceDetailResponse | null>(null);
  const [loadingQueue, setLoadingQueue] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const loadQueue = async () => {
    try {
      setLoadingQueue(true);
      setError(null);
      const data = await fetchQueue();
      setItems(data.items);
      if (data.items.length > 0 && !selectedId) {
        setSelectedId(data.items[0].invoice_id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load queue");
    } finally {
      setLoadingQueue(false);
    }
  };

  useEffect(() => {
    loadQueue();
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    let cancelled = false;
    (async () => {
      try {
        setLoadingDetail(true);
        const d = await fetchInvoiceDetail(selectedId);
        if (!cancelled) setDetail(d);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Failed to load invoice");
      } finally {
        if (!cancelled) setLoadingDetail(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  const handleAction = async (
    action: "approve" | "hold" | "wait_for_grn" | "request_credit_note"
  ) => {
    if (!selectedId) return;
    try {
      setSubmitting(true);
      await postReviewAction(selectedId, action, note);
      setNote("");
      const [q, d] = await Promise.all([fetchQueue(), fetchInvoiceDetail(selectedId)]);
      setItems(q.items);
      setDetail(d);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to record action");
    } finally {
      setSubmitting(false);
    }
  };

  if (loadingQueue) {
    return <div className="p-8 text-center text-sm text-slate-500">Loading review queue...</div>;
  }

  if (error) {
    return (
      <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
        {error}
      </div>
    );
  }

  if (items.length === 0) {
    return (
      <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        No invoices currently in the review queue.
      </div>
    );
  }

  const inv = detail?.invoice;
  const po = detail?.purchase_order;
  const grns = detail?.grns || [];
  const dec = detail?.decision;

  const supplierMismatch = inv && po && inv.supplier.toLowerCase() !== po.supplier.toLowerCase();
  const freightMismatch = inv && po && Number(inv.freight) > Number(po.agreed_freight) + 0.01;
  const totalAcceptedForSku = (sku: string) =>
    grns.reduce(
      (acc, g) =>
        acc +
        g.lines
          .filter((l) => l.sku === sku)
          .reduce((s, l) => s + (Number(l.received_qty) - Number(l.rejected_qty)) * l.pack_size, 0),
      0
    );

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
      {/* Left: Queue list sorted by money at risk */}
      <div className="lg:col-span-4 space-y-2 max-h-[78vh] overflow-y-auto pr-1">
        <div className="text-xs font-semibold uppercase tracking-wider text-slate-500 px-1">
          Queue ({items.length}) — Sorted by Money at Risk
        </div>
        {items.map((item) => {
          const active = item.invoice_id === selectedId;
          return (
            <button
              key={item.invoice_id}
              onClick={() => setSelectedId(item.invoice_id)}
              className={`w-full text-left rounded-lg border p-3 transition ${
                active
                  ? "border-slate-900 bg-white shadow-sm ring-1 ring-slate-900"
                  : "border-slate-200 bg-white hover:border-slate-300"
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-sm text-slate-900">{item.invoice_id}</span>
                <span className="font-mono text-sm font-semibold text-slate-900">
                  Rs {Number(item.money_at_risk).toLocaleString("en-IN", { minimumFractionDigits: 2 })}
                </span>
              </div>
              <div className="mt-1 text-xs text-slate-600 truncate">
                {item.brand} · {item.supplier}
              </div>
              <div className="mt-2 flex flex-wrap gap-1">
                <span
                  className={`inline-block rounded border px-1.5 py-0.5 text-[11px] font-medium ${
                    DECISION_COLORS[item.decision] || "bg-slate-100 text-slate-700"
                  }`}
                >
                  {item.decision}
                </span>
                {item.reason_codes.map((rc) => (
                  <span
                    key={rc}
                    className="inline-block rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-700"
                  >
                    {rc}
                  </span>
                ))}
                {item.latest_review_action && (
                  <span className="inline-block rounded bg-blue-100 px-1.5 py-0.5 text-[11px] font-medium text-blue-800">
                    Human: {item.latest_review_action.action}
                  </span>
                )}
              </div>
            </button>
          );
        })}
      </div>

      {/* Right: Detail View */}
      <div className="lg:col-span-8">
        {loadingDetail || !detail || !inv ? (
          <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
            Loading invoice details...
          </div>
        ) : (
          <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 sm:p-6">
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-4">
              <div>
                <h2 className="text-lg font-bold text-slate-900">
                  {inv.id} ({inv.invoice_no})
                </h2>
                <p className="text-xs text-slate-600">
                  Brand: {inv.brand} · Date: {inv.date} · As of: {inv.as_of_date}
                </p>
              </div>
              <div className="text-right">
                <span
                  className={`inline-block rounded border px-2.5 py-1 text-xs font-semibold ${
                    DECISION_COLORS[dec?.decision || ""] || "bg-slate-100"
                  }`}
                >
                  {dec?.decision}
                </span>
                <div className="mt-1 font-mono text-sm font-bold text-slate-900">
                  Total: Rs {inv.total}
                </div>
              </div>
            </div>

            {detail.pdf_url && (
              <div className="rounded border border-slate-200 overflow-hidden">
                <div className="bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-700">
                  PDF Document Preview
                </div>
                <iframe
                  src={`${API_BASE}${detail.pdf_url}`}
                  className="h-64 w-full"
                  title={`PDF ${inv.id}`}
                />
              </div>
            )}

            {/* Side-by-side Invoice, PO, GRNs */}
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
              {/* Invoice Card */}
              <div className="rounded border border-slate-200 p-3 text-xs space-y-1.5">
                <div className="font-semibold text-slate-900 uppercase tracking-wide">Invoice</div>
                <div className={supplierMismatch ? "bg-rose-100 text-rose-900 px-1 rounded font-medium" : ""}>
                  Supplier: {inv.supplier}
                </div>
                <div>GSTIN: {inv.supplier_gstin}</div>
                <div>PO Ref: {inv.po_no || "—"}</div>
                <div className={freightMismatch ? "bg-rose-100 text-rose-900 px-1 rounded font-medium" : ""}>
                  Freight: Rs {inv.freight}
                </div>
                <div>
                  Tax: CGST {inv.cgst} / SGST {inv.sgst} / IGST {inv.igst}
                </div>
                <div className="pt-1 border-t border-slate-100 space-y-1">
                  {inv.lines.map((l, idx) => {
                    const billedBase = Number(l.qty) * l.pack_size;
                    const acceptedBase = totalAcceptedForSku(l.sku);
                    const qtyDiff = billedBase > acceptedBase;
                    return (
                      <div key={idx} className={qtyDiff ? "bg-amber-100 text-amber-950 p-1 rounded" : "p-1"}>
                        <div className="font-medium">{l.sku} — {l.description}</div>
                        <div>
                          {l.qty} {l.unit} (pack {l.pack_size}) @ Rs {l.unit_price} = Rs {l.line_total}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* PO Card */}
              <div className="rounded border border-slate-200 p-3 text-xs space-y-1.5">
                <div className="font-semibold text-slate-900 uppercase tracking-wide">Purchase Order</div>
                {po ? (
                  <>
                    <div>PO No: {po.po_no}</div>
                    <div className={supplierMismatch ? "bg-rose-100 text-rose-900 px-1 rounded font-medium" : ""}>
                      Supplier: {po.supplier}
                    </div>
                    <div>Window End: {po.delivery_window_end}</div>
                    <div className={freightMismatch ? "bg-rose-100 text-rose-900 px-1 rounded font-medium" : ""}>
                      Agreed Freight: Rs {po.agreed_freight}
                    </div>
                    <div className="pt-1 border-t border-slate-100 space-y-1">
                      {po.lines.map((l, idx) => (
                        <div key={idx} className="p-1">
                          <div className="font-medium">{l.sku}</div>
                          <div>
                            Ordered: {l.qty} {l.unit} @ Rs {l.unit_price}
                          </div>
                        </div>
                      ))}
                    </div>
                  </>
                ) : (
                  <div className="text-rose-700 font-medium">No matching PO found.</div>
                )}
              </div>

              {/* GRNs Card */}
              <div className="rounded border border-slate-200 p-3 text-xs space-y-1.5">
                <div className="font-semibold text-slate-900 uppercase tracking-wide">
                  GRNs ({grns.length})
                </div>
                {grns.length === 0 ? (
                  <div className="text-slate-500">No GRNs recorded for this PO.</div>
                ) : (
                  grns.map((g) => (
                    <div key={g.grn_no} className="border-t border-slate-100 pt-1.5 space-y-1">
                      <div className="font-medium">{g.grn_no} ({g.date})</div>
                      {g.lines.map((gl, idx) => (
                        <div key={idx} className="bg-slate-50 p-1 rounded">
                          <div>
                            {gl.sku}: Recv {gl.received_qty} / Rej {gl.rejected_qty}
                          </div>
                          {gl.remarks && <div className="text-slate-600 italic">&ldquo;{gl.remarks}&rdquo;</div>}
                        </div>
                      ))}
                    </div>
                  ))
                )}
              </div>
            </div>

            {/* Quoted Evidence */}
            {dec && dec.evidence.length > 0 && (
              <div className="rounded border border-slate-200 bg-slate-50 p-3">
                <div className="text-xs font-semibold uppercase tracking-wide text-slate-700 mb-2">
                  Quoted Evidence
                </div>
                <ul className="space-y-1.5 text-xs">
                  {dec.evidence.map((ev, i) => (
                    <li key={i} className="rounded bg-white border border-slate-200 p-2">
                      <span className="font-mono font-semibold">{ev.document}.{ev.field}</span>:{" "}
                      expected <span className="font-mono text-emerald-800">{ev.expected}</span>,{" "}
                      actual <span className="font-mono text-rose-800">{ev.actual}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {/* Human Review Actions */}
            <div className="rounded border border-slate-200 p-3 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold uppercase tracking-wide text-slate-700">
                  Human Review Decision
                </span>
                <span className="text-[11px] text-slate-500">
                  Buttons record a decision in SQLite; nothing pays anything.
                </span>
              </div>
              <input
                type="text"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Optional reviewer note (e.g., confirmed 2nd truck ETA)..."
                className="w-full rounded border border-slate-300 px-3 py-1.5 text-sm focus:border-slate-900 focus:outline-none"
              />
              <div className="flex flex-wrap gap-2">
                {ACTION_BUTTONS.map((b) => (
                  <button
                    key={b.action}
                    disabled={submitting}
                    onClick={() => handleAction(b.action)}
                    className={`rounded px-3 py-1.5 text-xs font-semibold transition disabled:opacity-50 ${b.cls}`}
                  >
                    {b.label}
                  </button>
                ))}
              </div>
              {detail.review_history.length > 0 && (
                <div className="pt-2 border-t border-slate-100 space-y-1 text-xs">
                  <div className="font-medium text-slate-700">Recorded Actions:</div>
                  {detail.review_history.map((h) => (
                    <div key={h.id} className="text-slate-600">
                      <span className="font-semibold text-slate-800">{h.action}</span> —{" "}
                      {h.reviewer_note || "(no note)"}{" "}
                      <span className="text-slate-400">({h.timestamp})</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
