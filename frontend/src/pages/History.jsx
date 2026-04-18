import React, { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { api, inr, fmtDate } from "@/lib/api";
import { Download } from "lucide-react";

export default function History() {
  const [tab, setTab] = useState("bank");
  const [bank, setBank] = useState([]);
  const [payment, setPayment] = useState([]);
  const [gst, setGst] = useState([]);

  useEffect(() => {
    api.get("/history/bank").then(r => setBank(r.data.runs || [])).catch(() => {});
    api.get("/history/payment").then(r => setPayment(r.data.runs || [])).catch(() => {});
    api.get("/history/gst").then(r => setGst(r.data.runs || [])).catch(() => {});
  }, []);

  return (
    <AppShell>
      <div className="px-8 lg:px-12 py-10 max-w-7xl">
        <div className="text-xs uppercase tracking-widest text-slate-500 mb-2">History</div>
        <h1 className="text-4xl font-semibold tracking-tighter">Run History</h1>

        <div className="mt-6 flex gap-1 border-b" style={{ borderColor: "var(--fr-border)" }}>
          {[
            {k:"bank", l:`Bank (${bank.length})`},
            {k:"gst",  l:`GST (${gst.length})`},
            {k:"payment", l:`Payment (${payment.length})`},
          ].map(t => (
            <button key={t.k} onClick={() => setTab(t.k)}
                    data-testid={`history-tab-${t.k}`}
                    className={`px-4 py-2.5 text-sm border-b-2 -mb-px transition-colors ${
                      tab === t.k ? "border-slate-900 text-slate-900 font-medium"
                                  : "border-transparent text-slate-600 hover:text-slate-900"
                    }`}>
              {t.l}
            </button>
          ))}
        </div>

        <div className="mt-6">
          {tab === "bank" && <BankTable rows={bank} />}
          {tab === "payment" && <PaymentTable rows={payment} />}
          {tab === "gst" && <GstTable rows={gst} />}
        </div>
      </div>
    </AppShell>
  );
}

function BankTable({ rows }) {
  return (
    <div className="fr-card">
      <table className="fr-table">
        <thead>
          <tr>
            <th>Date</th><th>Company</th><th>Period</th>
            <th className="text-right">Bank / ERP</th>
            <th className="text-right">Match Rate</th>
            <th className="text-right">Unmatched</th>
            <th className="text-right">Closing</th>
            <th>User</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={8} className="text-center text-slate-500 py-10">No bank reconciliations yet.</td></tr>}
          {rows.map((r, i) => (
            <tr key={i} data-testid={`bank-history-row-${i}`}>
              <td>{fmtDate(r.run_date)}</td>
              <td className="font-medium">{r.company}</td>
              <td>{r.period}</td>
              <td className="num">{r.total_bank_txns} / {r.total_erp_txns}</td>
              <td className="num font-semibold" style={{ color: r.match_rate >= 80 ? "#065F46" : "#92400E" }}>
                {Number(r.match_rate).toFixed(1)}%
              </td>
              <td className="num">{r.unmatched_bank}/{r.unmatched_erp}</td>
              <td className="num">{inr(r.closing_balance)}</td>
              <td className="text-xs text-slate-500">{r.run_by_name}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function PaymentTable({ rows }) {
  return (
    <div className="fr-card">
      <table className="fr-table">
        <thead>
          <tr>
            <th>Date</th><th>Company</th><th>Period</th>
            <th className="text-right">Invoices</th>
            <th className="text-right">Matched</th>
            <th className="text-right">Collected</th>
            <th className="text-right">Gateway Gap</th>
            <th>User</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={8} className="text-center text-slate-500 py-10">No payment reconciliations yet.</td></tr>}
          {rows.map((r, i) => (
            <tr key={i}>
              <td>{fmtDate(r.run_date)}</td>
              <td className="font-medium">{r.company}</td>
              <td>{r.period}</td>
              <td className="num">{r.total_invoices}</td>
              <td className="num">{r.matched_invoices}</td>
              <td className="num">{inr(r.total_collected_inr)}</td>
              <td className="num" style={{ color: r.gateway_gap_inr > 0 ? "#92400E" : "#065F46" }}>
                {inr(r.gateway_gap_inr)}
              </td>
              <td className="text-xs text-slate-500">{r.run_by_name}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function GstTable({ rows }) {
  return (
    <div className="fr-card">
      <table className="fr-table">
        <thead>
          <tr>
            <th>Date</th><th>GSTIN</th><th>Company</th><th>Period</th>
            <th className="text-right">Invoices</th>
            <th className="text-right">Match Rate</th>
            <th className="text-right">ITC at Risk</th>
          </tr>
        </thead>
        <tbody>
          {rows.length === 0 && <tr><td colSpan={7} className="text-center text-slate-500 py-10">No GST reconciliations yet.</td></tr>}
          {rows.map((r, i) => (
            <tr key={i}>
              <td>{fmtDate(r.run_date)}</td>
              <td className="font-mono text-xs">{r.gstin}</td>
              <td className="font-medium">{r.company}</td>
              <td>{r.return_period || r.period}</td>
              <td className="num">{r.total_invoices || "—"}</td>
              <td className="num font-semibold">{r.match_rate ? `${Number(r.match_rate).toFixed(1)}%` : "—"}</td>
              <td className="num">{inr(r.itc_at_risk || 0)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
