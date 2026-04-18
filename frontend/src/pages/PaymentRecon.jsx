import React, { useState } from "react";
import AppShell from "@/components/AppShell";
import FileDrop from "@/components/FileDrop";
import { api, auth, inr, API } from "@/lib/api";
import { CreditCard, Download, Play, Loader2 } from "lucide-react";

export default function PaymentRecon() {
  const [erpFiles, setErpFiles] = useState([]);
  const [gwFiles, setGwFiles]   = useState([]);
  const [result, setResult]     = useState(null);
  const [loading, setLoading]   = useState(false);
  const [err, setErr]           = useState("");

  const run = async () => {
    setErr(""); setResult(null);
    if (erpFiles.length === 0) { setErr("Please upload at least one ERP file"); return; }
    setLoading(true);
    try {
      const form = new FormData();
      erpFiles.forEach(f => form.append("erp_files", f));
      gwFiles.forEach(f => form.append("gw_files", f));
      const { data } = await api.post("/payment-reconcile", form, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setResult(data);
    } catch (e) {
      setErr(e?.response?.data?.detail || e?.message || "Reconciliation failed");
    } finally { setLoading(false); }
  };

  const downloadExcel = async () => {
    try {
      const resp = await fetch(`${API}/payment-reconcile/download`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${auth.token}` },
        body: JSON.stringify(result),
      });
      if (!resp.ok) throw new Error("Download failed");
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a"); a.href = url; a.download = `Payment_Recon_${Date.now()}.xlsx`; a.click();
      URL.revokeObjectURL(url);
    } catch (e) { alert(e.message); }
  };

  const summary = result?.summary || {};
  const gw = result?.gateway_summaries || [];
  const invoices = result?.invoice_matching || [];

  return (
    <AppShell>
      <div className="px-8 lg:px-12 py-10 max-w-7xl">
        <div className="flex items-center gap-3 mb-2">
          <div className="w-10 h-10 rounded-sm flex items-center justify-center"
               style={{ background: "#DBEAFE", color: "#1E3A8A" }}>
            <CreditCard size={20} />
          </div>
          <div className="text-xs uppercase tracking-widest text-slate-500">Module 03</div>
        </div>
        <h1 className="text-4xl font-semibold tracking-tighter">Payment Gateway Reconciliation</h1>
        <p className="text-slate-600 mt-2 max-w-2xl">
          Reconcile Stripe, PhonePe, Cashfree and Zoho Payments against your Zoho Books
          and bank. Multi-currency with 3% FX tolerance, invoice-level matching and probable-match engine.
        </p>

        <div className="grid md:grid-cols-2 gap-5 mt-8">
          <FileDrop
            label="ERP Files (Zoho Books)"
            accept=".xlsx,.xls,.csv"
            multiple
            files={erpFiles} onChange={setErpFiles}
            testid="payment-upload-erp"
            hint="Payments Received · Invoices — upload both"
          />
          <FileDrop
            label="Gateway Statements"
            accept=".csv,.xlsx,.xls"
            multiple optional
            files={gwFiles} onChange={setGwFiles}
            testid="payment-upload-gw"
            hint="Stripe · PhonePe · Cashfree · Zoho Payments · Razorpay exports"
          />
        </div>

        {err && <div className="mt-5 p-3 border border-red-200 bg-red-50 text-sm text-red-700 rounded-sm">{err}</div>}

        <div className="mt-6 flex items-center gap-3">
          <button onClick={run} disabled={loading || erpFiles.length === 0}
                  data-testid="payment-run-btn" className="fr-btn-primary">
            {loading ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
            {loading ? "Reconciling..." : "Run reconciliation"}
          </button>
          {result && (
            <button onClick={downloadExcel} data-testid="payment-download-btn" className="fr-btn-secondary">
              <Download size={16} /> Download report
            </button>
          )}
        </div>

        {loading && (
          <div className="mt-10 fr-card p-8 text-center">
            <Loader2 className="animate-spin mx-auto text-slate-400" size={22} />
            <div className="text-sm text-slate-600 mt-3">Detecting file types, matching invoices, reconciling gateways…</div>
          </div>
        )}

        {result && (
          <div className="mt-10 space-y-6 fr-fade-in" data-testid="payment-results">
            <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
              <Kpi label="Total Invoices" value={summary.total_invoices || 0} />
              <Kpi label="Matched"        value={summary.matched || 0} tone="good" />
              <Kpi label="Outstanding"    value={summary.outstanding || 0} tone="warn" />
              <Kpi label="Total Collected"value={inr(summary.total_collected || 0)} />
            </div>

            {gw.length > 0 && (
              <div className="fr-card">
                <div className="px-5 py-4 border-b font-semibold" style={{ borderColor: "var(--fr-border)" }}>
                  Gateway vs Zoho Books
                </div>
                <div className="overflow-x-auto">
                  <table className="fr-table">
                    <thead>
                      <tr>
                        <th>Gateway</th>
                        <th className="text-right">Gateway Settlement</th>
                        <th className="text-right">Zoho Books</th>
                        <th className="text-right">Difference</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {gw.map((g, i) => (
                        <tr key={i}>
                          <td className="font-medium">{g.gateway}</td>
                          <td className="num">{inr(g.stmt_receipts || 0)}</td>
                          <td className="num">{inr(g.zoho_receipts || 0)}</td>
                          <td className="num" style={{ color: Math.abs(g.diff || 0) > 100 ? "#991B1B" : "#065F46" }}>
                            {inr(g.diff || 0)}
                          </td>
                          <td>
                            <span className={`fr-chip ${Math.abs(g.diff || 0) < 100 ? 'fr-chip-success' : 'fr-chip-warning'}`}>
                              {Math.abs(g.diff || 0) < 100 ? "Match" : "Gap"}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {invoices.length > 0 && (
              <div className="fr-card">
                <div className="px-5 py-4 border-b font-semibold" style={{ borderColor: "var(--fr-border)" }}>
                  Invoice Matching — {invoices.length} invoices
                </div>
                <div className="overflow-x-auto max-h-[500px] overflow-y-auto">
                  <table className="fr-table">
                    <thead className="sticky top-0">
                      <tr>
                        <th>Invoice</th>
                        <th>Customer</th>
                        <th>Date</th>
                        <th className="text-right">Amount</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {invoices.slice(0, 500).map((r, i) => (
                        <tr key={i}>
                          <td className="font-mono text-xs">{r["Invoice Number"] || r["Invoice #"] || "—"}</td>
                          <td className="max-w-xs truncate">{r.Customer || r["Customer Name"]}</td>
                          <td className="text-slate-600">{String(r.Date || "").slice(0,10)}</td>
                          <td className="num">{inr(r["BCY Amount"] || r.Amount || 0)}</td>
                          <td>
                            <span className={`fr-chip ${r.Status === 'Matched' ? 'fr-chip-success' :
                                                           r.Status === 'Outstanding' ? 'fr-chip-warning' :
                                                           'fr-chip-neutral'}`}>
                              {r.Status}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </AppShell>
  );
}

function Kpi({ label, value, tone }) {
  return (
    <div className="fr-card p-4">
      <div className="text-xs uppercase tracking-widest text-slate-500">{label}</div>
      <div className="font-mono text-2xl font-semibold mt-2"
           style={{ color: tone === "good" ? "#065F46" : tone === "warn" ? "#92400E" : "inherit" }}>
        {value}
      </div>
    </div>
  );
}
