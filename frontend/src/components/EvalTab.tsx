"use client";

import { useEffect, useState } from "react";
import { EvalModelMetrics, EvalResponse, fetchEval } from "@/lib/api";

function pct(val: number | undefined): string {
  if (val === undefined) return "—";
  return `${(val * 100).toFixed(2)}%`;
}

export default function EvalTab() {
  const [data, setData] = useState<EvalResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      try {
        setLoading(true);
        const res = await fetchEval();
        setData(res);
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to load eval");
      } finally {
        setLoading(false);
      }
    })();
  }, []);

  if (loading) {
    return <div className="p-8 text-center text-sm text-slate-500">Loading evaluation metrics...</div>;
  }
  if (error) {
    return (
      <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800">
        {error}
      </div>
    );
  }
  if (!data || (!data.v1 && !data.v2)) {
    return (
      <div className="rounded-lg border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
        No evaluation results available yet.
      </div>
    );
  }

  const v1: EvalModelMetrics | undefined = data.v1;
  const v2: EvalModelMetrics | undefined = data.v2;
  const sampleSize = v2?.sample_size ?? v1?.sample_size ?? 0;

  const rows: Array<{ label: string; v1Val: string; v2Val: string }> = [
    {
      label: "Sample Size",
      v1Val: v1 ? (v1.stratified_slice ? `${v1.sample_size} (stratified slice of ${v1.full_dataset_size})` : String(v1.sample_size)) : "— (not run)",
      v2Val: v2 ? String(v2.sample_size) : "—",
    },
    {
      label: "Decision Accuracy",
      v1Val: v1 ? `${pct(v1.decision_accuracy)} (${v1.correct}/${v1.sample_size})` : "— (not run)",
      v2Val: v2 ? `${pct(v2.decision_accuracy)} (${v2.correct}/${v2.sample_size})` : "—",
    },
    {
      label: "95% Clopper-Pearson Lower Bound",
      v1Val: v1 ? pct(v1.accuracy_lower_bound_95) : "—",
      v2Val: v2 ? pct(v2.accuracy_lower_bound_95) : "—",
    },
    {
      label: "Bad Payouts Missed (Count / INR)",
      v1Val: v1 ? `${v1.bad_payouts_missed_count} (Rs ${v1.bad_payouts_missed_rupees})` : "—",
      v2Val: v2 ? `${v2.bad_payouts_missed_count} (Rs ${v2.bad_payouts_missed_rupees})` : "—",
    },
    {
      label: "Error Capture Rate",
      v1Val: v1 ? `${pct(v1.error_capture_rate)} (${v1.error_capture_count}/${v1.wrong_count})` : "—",
      v2Val: v2 ? `${pct(v2.error_capture_rate)} (${v2.error_capture_count}/${v2.wrong_count})` : "—",
    },
    {
      label: "Silent Misses (Wrong & Unqueued)",
      v1Val: v1 ? String(v1.silent_misses_count) : "—",
      v2Val: v2 ? String(v2.silent_misses_count) : "—",
    },
    {
      label: "Review Queue %",
      v1Val: v1 ? `${v1.review_queue_pct}% (${v1.review_queue_count})` : "—",
      v2Val: v2 ? `${v2.review_queue_pct}% (${v2.review_queue_count})` : "—",
    },
    {
      label: "2.5% Seeded Audit Sample (Separate)",
      v1Val: v1 ? `${v1.audit_sample_count} invoices` : "—",
      v2Val: v2 ? `${v2.audit_sample_count} invoices` : "—",
    },
    {
      label: "p95 Latency (ms)",
      v1Val: v1 ? `${v1.p95_latency_ms} ms` : "—",
      v2Val: v2 ? `${v2.p95_latency_ms} ms` : "—",
    },
    {
      label: "LLM Calls Made",
      v1Val: v1 ? String(v1.llm_calls_made ?? 0) : "—",
      v2Val: v2 ? String(v2.llm_calls_made ?? 0) : "—",
    },
    {
      label: "Measured Cost / 300 Invoices",
      v1Val: v1 ? `$${v1.cost_per_300_usd}` : "—",
      v2Val: v2 ? `$${v2.cost_per_300_usd}` : "—",
    },
  ];

  const classes = ["MATCHED", "HOLD_PAYMENT", "WAIT_SECOND_GRN", "NEEDS_REVIEW"];

  return (
    <div className="space-y-6">
      <div className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
        <strong>Synthetic Data Notice:</strong> All metrics come directly from{" "}
        <code>eval.py</code> output on dataset <strong>{data.dataset}</strong> (n = {sampleSize}).
        All brands, suppliers, GSTINs, and invoices are synthetic.
      </div>

      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <th className="px-4 py-3 text-left font-semibold text-slate-700">Metric</th>
              <th className="px-4 py-3 text-left font-semibold text-slate-700">v1 (Single-Call LLM)</th>
              <th className="px-4 py-3 text-left font-semibold text-slate-900">v2 (Rules-First + 2-Pass)</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((r) => (
              <tr key={r.label}>
                <td className="px-4 py-2.5 font-medium text-slate-800">{r.label}</td>
                <td className="px-4 py-2.5 font-mono text-slate-600">{r.v1Val}</td>
                <td className="px-4 py-2.5 font-mono font-semibold text-slate-900">{r.v2Val}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {v2 && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <div className="bg-slate-50 px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-slate-600 border-b border-slate-200">
            Per-Class Precision &amp; Recall (v2)
          </div>
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50">
              <tr>
                <th className="px-4 py-2 text-left font-semibold text-slate-700">Class</th>
                <th className="px-4 py-2 text-left font-semibold text-slate-700">Support</th>
                <th className="px-4 py-2 text-left font-semibold text-slate-700">Precision</th>
                <th className="px-4 py-2 text-left font-semibold text-slate-700">Recall</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {classes.map((cls) => {
                const c = v2.per_class[cls];
                return (
                  <tr key={cls}>
                    <td className="px-4 py-2 font-mono text-xs font-semibold text-slate-800">{cls}</td>
                    <td className="px-4 py-2 font-mono text-slate-700">{c?.support ?? 0}</td>
                    <td className="px-4 py-2 font-mono text-slate-700">{pct(c?.precision)}</td>
                    <td className="px-4 py-2 font-mono text-slate-700">{pct(c?.recall)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {data.pdf_smoke && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <div className="bg-slate-50 px-4 py-2.5 text-xs font-semibold uppercase tracking-wider text-slate-600 border-b border-slate-200 flex flex-wrap justify-between gap-2">
            <span>20-PDF Extraction Smoke Test (Pass A Text Layer)</span>
            <span className="normal-case font-normal text-slate-500">{data.pdf_smoke.note}</span>
          </div>
          <div className="px-4 py-2.5 text-xs text-slate-600 border-b border-slate-100">
            Sample: <strong>{data.pdf_smoke.sample_size}</strong> PDFs (16 text-layer + 4 image-only) · Verified:{" "}
            <strong>{data.pdf_smoke.verified_count}</strong> · Queued for review:{" "}
            <strong>{data.pdf_smoke.review_queue_count}</strong>
          </div>
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50">
              <tr>
                <th className="px-4 py-2 text-left font-semibold text-slate-700">Field</th>
                <th className="px-4 py-2 text-left font-semibold text-slate-700">Extraction Accuracy</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {Object.entries(data.pdf_smoke.field_accuracy).map(([field, acc]) => (
                <tr key={field}>
                  <td className="px-4 py-1.5 font-mono text-xs text-slate-800">{field}</td>
                  <td className="px-4 py-1.5 font-mono text-slate-700">{pct(acc)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
