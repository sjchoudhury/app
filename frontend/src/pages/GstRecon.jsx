import React, { useState } from "react";
import AppShell from "@/components/AppShell";
import FileDrop from "@/components/FileDrop";
import { api, auth, inr, fmtDate, API } from "@/lib/api";
import { FileSpreadsheet, Download, Play, Loader2 } from "lucide-react";

export default function GstRecon() {
  const [books, setBooks] = useState([]);
  const [ims, setIms]     = useState([]);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");

  const run = async () => {
    setErr(""); setResult(null);
    if (!books[0] || !ims[0]) { setErr("Please upload both files"); return; }
    setLoading(true);
    try {
      const form = new FormData();
      form.append("books_file", books[0]);
      form.append("ims_file",   ims[0]);
      const { data } = await api.post("/reconcile", form, {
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
      form.append("books_file", books[0]);
      form.append("ims_file", ims[0]);
      const resp = await fetch(`${API}/reconcile/download-excel`, {
        method: "POST",
        headers: { Authorization: `Bearer ${auth.token}` },
        body: form,
      });
      if (!resp.ok) throw new Error("Download failed");
      const blob = await resp.blob();
      const url  = URL.createObjectURL(blob);
      const a = document.createElement("a"); a.href = url; a.download = `GST_Recon_${Date.now()}.xlsx`; a.click();
      URL.revokeObjectURL(url);
    } catch (e) { alert(e.message); }
  };

  const summary = result?.summary || {};

  return (
    <AppShell>
      <div className="px-8 lg:px-12 py-10 max-w-7xl">
        <div className="flex items-center gap-3 mb-2">
          <div className="w-10 h-10 rounded-sm flex items-center justify-center"
               style={{ background: "#FEF3C7", color: "#78350F" }}>
            <FileSpreadsheet size={20} />
          </div>
          <div className="text-xs uppercase tracking-widest text-slate-500">Module 01</div>
        </div>
        <h1 className="text-4xl font-semibold tracking-tighter">GSTR-2B / IMS Reconciliation</h1>
        <p className="text-slate-600 mt-2 max-w-2xl">
          Find every rupee of ITC at risk. Invoice-level matching, vendor risk scoring,
          GSTIN validation and QRMP detection — with a 6-sheet auditor-ready Excel report.
        </p>

        <div className="grid md:grid-cols-2 gap-5 mt-8">
          <FileDrop
            label="Purchase Register"
            accept=".xlsx,.xls,.csv"
            files={books} onChange={setBooks}
            testid="gst-upload-books"
            hint="Zoho Books → Reports → Purchase Register"
          />
          <FileDrop
            label="GSTR-2B / IMS File"
            accept=".json,.xlsx,.xls"
            files={ims} onChange={setIms}
            testid="gst-upload-ims"
            hint="GST Portal → IMS → Download"
          />
        </div>

        {err && <div className="mt-5 p-3 border border-red-200 bg-red-50 text-sm text-red-700 rounded-sm">{err}</div>}

        <div className="mt-6 flex items-center gap-3">
          <button onClick={run} disabled={loading || !books[0] || !ims[0]}
                  data-testid="gst-run-btn" className="fr-btn-primary">
            {loading ? <Loader2 size={16} className="animate-spin" /> : <Play size={16} />}
            {loading ? "Reconciling..." : "Run reconciliation"}
          </button>
          {result && (
            <button onClick={downloadExcel} data-testid="gst-download-btn" className="fr-btn-secondary">
              <Download size={16} /> Download 6-sheet report
            </button>
          )}
        </div>

        {loading && (
          <div className="mt-10 fr-card p-8 text-center">
            <Loader2 className="animate-spin mx-auto text-slate-400" size={22} />
            <div className="text-sm text-slate-600 mt-3">Matching invoices, scoring vendors…</div>
          </div>
        )}

        {result && (
          <div className="mt-10 space-y-6 fr-fade-in" data-testid="gst-results">
            <div className="grid grid-cols-2 md:grid-cols-5 gap-4">
              <Kpi label="Return Period"  value={summary.return_period || summary.period || "—"} />
              <Kpi label="Match Rate"     value={`${Number(summary.match_rate || 0).toFixed(1)}%`}
                   tone={summary.match_rate >= 80 ? "good" : "warn"} />
              <Kpi label="Matched"        value={summary.matched || 0} />
              <Kpi label="Missing in 2B"  value={summary.missing_in_ims || 0} tone="warn" />
              <Kpi label="ITC at Risk"    value={inr(summary.itc_at_risk || 0)} tone="warn" />
            </div>

            <div className="fr-card p-5 grid grid-cols-2 md:grid-cols-4 gap-4">
              <Meta label="GSTIN"     value={result.gstin || summary.gstin || "—"} />
              <Meta label="Company"   value={summary.company || "—"} />
              <Meta label="Total Invoices" value={summary.total_invoices || summary.books_count || "—"} />
              <Meta label="Vendors"   value={summary.vendor_count || "—"} />
            </div>

            <TableResults rows={result.results || []} />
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
function Meta({ label, value }) {
  return (
    <div>
      <div className="text-xs uppercase tracking-widest text-slate-500">{label}</div>
      <div className="text-sm font-medium mt-1 font-mono">{value}</div>
    </div>
  );
}

function TableResults({ rows }) {
  if (!rows?.length) return null;
  const cols = Object.keys(rows[0]).slice(0, 10);
  return (
    <div className="fr-card">
      <div className="px-5 py-4 border-b font-semibold" style={{ borderColor: "var(--fr-border)" }}>
        Invoice-level results — {rows.length} rows
      </div>
      <div className="overflow-x-auto max-h-[640px] overflow-y-auto">
        <table className="fr-table">
          <thead className="sticky top-0 z-10">
            <tr>{cols.map(c => <th key={c}>{c.replace(/_/g, ' ')}</th>)}</tr>
          </thead>
          <tbody>
            {rows.slice(0, 500).map((r, i) => (
              <tr key={i}>
                {cols.map(c => {
                  const v = r[c];
                  const isNum = typeof v === "number";
                  return <td key={c} className={isNum ? "num" : ""}>
                    {isNum ? inr(v) : (String(v ?? "—").slice(0, 80))}
                  </td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
