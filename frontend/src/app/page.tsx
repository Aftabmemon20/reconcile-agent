"use client";

import { useState } from "react";
import EvalTab from "@/components/EvalTab";
import QueueTab from "@/components/QueueTab";

export default function HomePage() {
  const [tab, setTab] = useState<"queue" | "eval">("queue");

  return (
    <div className="min-h-screen flex flex-col">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto max-w-7xl px-4 py-4 sm:px-6 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-bold text-slate-900">
              3-Way Invoice Reconciliation Agent
            </h1>
            <p className="text-xs text-slate-500">
              Synthetic Demo · Human approves all money movement
            </p>
          </div>
          <nav className="flex gap-2">
            <button
              onClick={() => setTab("queue")}
              className={`rounded-md px-3.5 py-1.5 text-sm font-medium transition ${
                tab === "queue"
                  ? "bg-slate-900 text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              Exception Review Queue
            </button>
            <button
              onClick={() => setTab("eval")}
              className={`rounded-md px-3.5 py-1.5 text-sm font-medium transition ${
                tab === "eval"
                  ? "bg-slate-900 text-white"
                  : "bg-slate-100 text-slate-700 hover:bg-slate-200"
              }`}
            >
              Eval Table
            </button>
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        {tab === "queue" ? <QueueTab /> : <EvalTab />}
      </main>

      <footer className="border-t border-slate-200 bg-white px-4 py-3 text-center text-xs text-slate-500">
        Public demo serves precomputed outputs from <code>eval.py</code> (synthetic data); full runnable LLM pipeline is in the repo.
      </footer>
    </div>
  );
}
