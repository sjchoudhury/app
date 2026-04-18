import React, { useState } from "react";
import AppShell from "@/components/AppShell";
import FileDrop from "@/components/FileDrop";
import { api, auth, inr, fmtDate, API } from "@/lib/api";
import {
  Banknote, Sparkles, Download, Play, Loader2, AlertTriangle, CheckCircle2,
} from "lucide-react";

export default function BankRecon() {
  const [bank, setBank]     = useState([]);
  const [erp, setErp]       = useState([]);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr]       = useState("");

  const run = async () => {
    setErr(""); setResult(null);
    if (!bank[0] || !erp[0]) { setErr("Please upload both files"); return; }
    setLoading(true);
    try {
      const form = new FormData();
      form.append("bank_file", bank[0]);
      form.append("erp_file",  erp[0]);
      const { data } = await api.post("/bank-reconcile", form, {
        headers: { "Content-Type": "multipart/form-data" },
      });
      setResult(data);
    } catch (e) {
      setErr(e?.response?.data?.detail || e?.message || "Reconciliation failed");
    } finally { setLoading(false); }
  };

  const downloadExcel = async () => {
    try {
      const form = new FormData();
      form.append("bank_file", bank[0]);
      form.append("erp_file", erp[0]);
      const resp = await fetch(`${API}/bank-reconcile/download-excel`, {
        method: "POST",
        headers: { Authorization: `Bearer ${auth.token}` },
        body: form,
      });
      if (!resp.ok) throw new Error("Download failed");
      const blob = await resp.blob();
      const url  = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `Bank_Reconciliation_${Date.now()}.xlsx`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) { alert(e.message); }
  };

  const summary = result?.summary || {};

  return (
    <AppShell>
      <div className="px-8 lg:px-12 py-10 max-w-7xl">
        <div className="flex items-center gap-3 mb-2">
          <div className="w-10 h-10 rounded-sm flex items-center justify-center"
               style={{ background: "#ECFDF5", color: "var(--fr-primary)" }}>
            <Banknote size={20} />
          </div>
          <div className="text-xs uppercase tracking-widest text-slate-500">Module 02</div>
        </div>
        <h1 className="text-4xl font-semibold tracking-tighter">Bank Reconciliation</h1>
        <p className="text-slate-600 mt-2 max-w-2xl">
          Upload your bank statement (PDF / Excel / CSV) and ERP ledger (Zoho Books,
          Tally, Busy). Our 6-pass engine will match references, narrations and amount
          windows — and surface every exception with an AI CFO narrative.
        </p>

        <div className="grid md:grid-cols-2 gap-5 mt-8">
          <FileDrop
            label="Bank Statement"
            accept=".pdf,.xlsx,.xls,.csv"
            files={bank}
            onChange={setBank}
            testid="bank-upload-statement"
            hint="Kotak, HDFC, ICICI, SBI, Federal etc."
          />
          <FileDrop
            label="ERP / Account Ledger"
            accept=".xlsx,.xls,.csv"
            files={erp}
            onChange={setErp}
            testid="bank-upload-erp"
            hint="Zoho Books · Tally · Busy · QuickBooks"
          />
        </div>

        {err && <div data-testid="bank-error" className="mt-5 p-3 border border-red-200 bg-red-50 text-sm text-red-700 rounded-sm">{err}</div>}

        <div className="mt-6 flex items-center gap-3">
          <button onClick={run} disabled={loading || !bank[0] || !erp[0]}
                  data-testid="bank-run-btn" className="fr-btn-primary">
            {loading ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
            {loading ? "Reconciling..." : "Run reconciliation"}
          </button>
          {result && (
            <button onClick={downloadExcel} data-testid="bank-download-btn" className="fr-btn-secondary">
              <Download size={16} /> Download Excel report
            </button>
          )}
          <div className="text-xs text-slate-500 ml-auto">
            All data is processed in-memory. Raw files are never stored.
          </div>
        </div>

        {loading && (
          <div className="mt-10 fr-card p-8 text-center" data-testid="bank-loading">
            <Loader2 className="animate-spin mx-auto text-slate-400" size={22} />
            <div className="text-sm text-slate-600 mt-3">Running 6-pass matching engine…</div>
          </div>
        )}

        {result && (
          <div className="mt-10 space-y-6 fr-fade-in" data-testid="bank-results">
            {/* KPI row */}
            <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
              <Kpi label="Match Rate" value={`${Number(summary.match_rate || 0).toFixed(1)}%`}
                   tone={summary.match_rate >= 80 ? "good" : "warn"} />
              <Kpi label="Matched"      value={summary.total_matched || 0} />
              <Kpi label="Review"       value={summary.total_needs_review || 0} />
              <Kpi label="Unmatched (Bank)" value={summary.unmatched_bank_count || summary.unmatched_bank || 0}
                   tone="warn" />
              <Kpi label="Unmatched (ERP)"  value={summary.unmatched_erp_count || summary.unmatched_erp || 0}
                   tone="warn" />
            </div>

            {/* Meta */}
            <div className="fr-card p-5 grid grid-cols-2 md:grid-cols-4 gap-4">
              <Meta label="Company" value={summary.company || "—"} />
              <Meta label="Period"  value={summary.period  || "—"} />
              <Meta label="Opening Balance" value={summary.opening_balance != null ? inr(summary.opening_balance) : "—"} />
              <Meta label="Closing Balance" value={summary.closing_balance != null ? inr(summary.closing_balance) : "—"} />
            </div>

            {/* CFO Narrative */}
            {result.cfr_narrative && (
              <div className="fr-card p-6" style={{ background: "#F0FDF4", borderColor: "#BBF7D0" }}
                   data-testid="bank-cfo-narrative">
                <div className="flex items-center gap-2 mb-2">
                  <Sparkles size={16} style={{ color: "var(--fr-primary)" }} />
                  <div className="text-xs uppercase tracking-widest" style={{ color: "var(--fr-primary)" }}>
                    AI CFO Narrative
                  </div>
                </div>
                <p className="text-[15px] leading-relaxed text-slate-800">{result.cfr_narrative}</p>
              </div>
            )}

            {/* Duplicates alert */}
            {summary.duplicates?.length > 0 && (
              <div className="fr-card p-5 flex items-start gap-3"
                   style={{ background: "#FEF3C7", borderColor: "#FBBF24" }}>
                <AlertTriangle size={18} className="text-amber-700 mt-0.5" />
                <div>
                  <div className="font-semibold text-amber-900">
                    {summary.duplicates.length} potential duplicate payment(s) detected
                  </div>
                  <div className="text-sm text-amber-800 mt-1">
                    Total excess: {inr(summary.duplicates.reduce((a, d) => a + (d.total_excess || 0), 0))} —
                    review before finalising.
                  </div>
                </div>
              </div>
            )}

            {/* Results table */}
            <ResultsTable rows={result.results || []} kind="bank" />
          </div>
        )}
      </div>
    </AppShell>
  );
}

function Kpi({ label, value, tone }) {
  const colors = {
    good: "color:#065F46",
    warn: "color:#92400E",
  };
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

function Meta({ label, value }) {
  return (
    <div>
      <div className="text-xs uppercase tracking-widest text-slate-500">{label}</div>
      <div className="text-sm font-medium mt-1">{value}</div>
    </div>
  );
}

function ResultsTable({ rows, kind }) {
  const [filter, setFilter] = useState("all");

  const STATUS_CHIPS = {
    "Matched":            "fr-chip-success",
    "Matched (Exact)":    "fr-chip-success",
    "Matched (Review)":   "fr-chip-warning",
    "Unmatched in Bank":  "fr-chip-danger",
    "Unmatched in ERP":   "fr-chip-danger",
    "ActivMoney Internal":"fr-chip-neutral",
  };

  const filtered = rows.filter(r => {
    if (filter === "all") return true;
    if (filter === "matched")   return r.Status?.startsWith("Matched");
    if (filter === "unmatched") return r.Status?.startsWith("Unmatched");
    if (filter === "review")    return r.Status?.includes("Review");
    return true;
  });

  if (!rows || rows.length === 0) return null;

  return (
    <div className="fr-card">
      <div className="flex items-center justify-between px-5 py-4 border-b" style={{ borderColor: "var(--fr-border)" }}>
        <div className="font-semibold">Transactions — {filtered.length} of {rows.length}</div>
        <div className="flex gap-1">
          {[
            {k:"all", l:"All"},
            {k:"matched", l:"Matched"},
            {k:"review", l:"Review"},
            {k:"unmatched", l:"Unmatched"},
          ].map(b => (
            <button key={b.k} onClick={() => setFilter(b.k)}
              data-testid={`bank-filter-${b.k}`}
              className={`px-3 py-1.5 text-xs rounded-sm border transition-colors ${
                filter === b.k ? "bg-slate-900 text-white border-slate-900"
                               : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"
              }`}>{b.l}</button>
          ))}
        </div>
      </div>
      <div className="overflow-x-auto max-h-[640px] overflow-y-auto">
        <table className="fr-table">
          <thead className="sticky top-0 z-10">
            <tr>
              <th>Date</th>
              <th>Description</th>
              <th>Direction</th>
              <th className="text-right">Amount</th>
              <th>Status</th>
              <th>Match Method</th>
              <th className="text-right">Confidence</th>
            </tr>
          </thead>
          <tbody>
            {filtered.slice(0, 500).map((r, i) => (
              <tr key={i} data-testid={`bank-row-${i}`}>
                <td className="text-slate-600 whitespace-nowrap">{fmtDate(r.Bank_Date || r.ERP_Date)}</td>
                <td className="max-w-md truncate">{r.Bank_Description || r.ERP_Description}</td>
                <td>
                  <span className={`fr-chip ${r.Direction === 'Cr' ? 'fr-chip-success' : 'fr-chip-neutral'}`}>
                    {r.Direction || '—'}
                  </span>
                </td>
                <td className="num">{inr(r.Bank_Amount || r.ERP_Amount)}</td>
                <td>
                  <span className={`fr-chip ${STATUS_CHIPS[r.Status] || 'fr-chip-neutral'}`}>
                    {r.Status}
                  </span>
                </td>
                <td className="text-slate-600 text-xs">{r.Match_Method || '—'}</td>
                <td className="num">{r['Confidence_%'] != null ? `${r['Confidence_%']}%` : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {filtered.length > 500 && (
          <div className="p-4 text-center text-xs text-slate-500 border-t" style={{borderColor:"var(--fr-border)"}}>
            Showing first 500 rows — download Excel for full dataset
          </div>
        )}
      </div>
    </div>
  );
}
