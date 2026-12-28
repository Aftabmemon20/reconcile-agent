import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "3-Way Invoice Reconciliation Agent",
  description: "Synthetic e-commerce AP reconciliation review queue and evaluation harness",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-slate-50 text-slate-900 antialiased">{children}</body>
    </html>
  );
}
