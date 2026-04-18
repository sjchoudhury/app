import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import AppShell from "@/components/AppShell";
import { api, inr, fmtDate } from "@/lib/api";
import {
  Banknote, FileSpreadsheet, CreditCard, ArrowRight,
  TrendingUp, AlertCircle, CheckCircle2, Activity, Crown,
} from "lucide-react";

export default function Dashboard() {
  const [data, setData] = useState(null);
  const [sub, setSub]   = useState(null);
  const [runs, setRuns] = useState({ bank: [], payment: [] });

  useEffect(() => {
    Promise.all([
      api.get("/dashboard").then(r => r.data).catch(() => ({})),
      api.get("/subscription/me").then(r => r.data).catch(() => null),
      api.get("/history/bank").then(r => r.data.runs || []).catch(() => []),
      api.get("/history/payment").then(r => r.data.runs || []).catch(() => []),
    ]).then(([d, s, b, p]) => {
      setData(d); setSub(s); setRuns({ bank: b, payment: p });
    });
  }, []);

  const kpis = buildKpis(data);
  const trialing = sub?.trialing;

  return (
    <AppShell>
      <div className="px-8 lg:px-12 py-10">
        {/* Trial / plan banner */}
        {sub && trialing && (
          <div data-testid="trial-banner"
            className="fr-card p-4 mb-6 flex items-center justify-between gap-4"
            style={{ background: "#FFFBEB", borderColor: "#FCD34D" }}>
            <div className="flex items-center gap-3">
              <Crown size={18} style={{ color: "#92400E" }} />
              <div className="text-sm">
                <span className="font-medium text-amber-900">14-day Professional trial active.</span>
                <span className="text-amber-800 ml-1">
                  Ends {fmtDate(sub.current_period_end)}. Upgrade anytime to avoid interruption.
                </span>
              </div>
            </div>
            <Link to="/app/billing" data-testid="trial-upgrade" className="fr-btn-primary text-sm">
              Upgrade <ArrowRight size={14} />
            </Link>
          </div>
        )}

        {/* Header */}
        <div className="flex flex-col lg:flex-row lg:items-end justify-between gap-4 mb-8">
          <div>
            <div className="text-xs uppercase tracking-widest text-slate-500 mb-2">Dashboard</div>
            <h1 className="text-3xl md:text-4xl font-semibold tracking-tight">
              Good {greet()}, welcome back.
            </h1>
            <p className="text-slate-600 mt-2">Here's what happened across your workspace.</p>
          </div>
          <div className="flex gap-2">
            <Link to="/app/bank" data-testid="quick-bank" className="fr-btn-secondary"><Banknote size={16}/> Bank Recon</Link>
            <Link to="/app/gst" data-testid="quick-gst" className="fr-btn-secondary"><FileSpreadsheet size={16}/> GST-2B</Link>
            <Link to="/app/payment" data-testid="quick-payment" className="fr-btn-primary"><CreditCard size={16}/> Payment</Link>
          </div>
        </div>

        {/* KPI cards */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-8">
          {kpis.map((k) => (
            <div key={k.label} data-testid={`kpi-${k.id}`} className="fr-card p-5">
              <div className="flex items-center justify-between">
                <div className="text-xs uppercase tracking-widest text-slate-500">{k.label}</div>
                <k.icon size={14} className="text-slate-400" />
              </div>
              <div className="mt-3 font-mono text-3xl font-semibold tracking-tight">{k.value}</div>
              {k.delta && (
                <div className={`mt-1 text-xs font-medium ${k.deltaKind === "good" ? "text-emerald-700" : "text-amber-700"}`}>
                  {k.delta}
                </div>
              )}
            </div>
          ))}
        </div>

        {/* Module cards */}
        <div className="grid md:grid-cols-3 gap-4 mb-10">
          <ModuleCard
            id="bank" to="/app/bank" icon={Banknote} color="#064E3B"
            title="Bank Reconciliation"
            tag="6-pass matching"
            last={data?.bank}
          />
          <ModuleCard
            id="gst" to="/app/gst" icon={FileSpreadsheet} color="#7C2D12"
            title="GSTR-2B / IMS"
            tag="ITC at risk"
            last={data?.gst}
          />
          <ModuleCard
            id="payment" to="/app/payment" icon={CreditCard} color="#1E3A8A"
            title="Payment Gateway"
            tag="Multi-currency"
            last={data?.payment}
          />
        </div>

        {/* Recent runs */}
        <div className="fr-card">
          <div className="flex items-center justify-between px-5 py-4 border-b" style={{ borderColor: "var(--fr-border)" }}>
            <h3 className="font-semibold">Recent reconciliation runs</h3>
            <Link to="/app/history" className="text-sm text-slate-600 hover:text-slate-900">View all →</Link>
          </div>
          <div className="overflow-x-auto">
            <table className="fr-table">
              <thead>
                <tr>
                  <th>Date</th>
                  <th>Module</th>
                  <th>Company</th>
                  <th>Period</th>
                  <th className="text-right">Match rate</th>
                  <th className="text-right">Unmatched</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {buildRecent(runs).length === 0 && (
                  <tr><td colSpan={7} className="text-center text-slate-500 py-12">
                    No runs yet. Start with your first <Link to="/app/bank" className="underline">Bank reconciliation</Link>.
                  </td></tr>
                )}
                {buildRecent(runs).map((r, i) => (
                  <tr key={i} data-testid={`recent-run-${i}`}>
                    <td className="text-slate-600">{fmtDate(r.run_date)}</td>
                    <td>
                      <span className="fr-chip fr-chip-neutral">{r.module}</span>
                    </td>
                    <td className="font-medium">{r.company}</td>
                    <td className="text-slate-600">{r.period}</td>
                    <td className="num">{r.match_rate ? `${Number(r.match_rate).toFixed(1)}%` : "—"}</td>
                    <td className="num">{r.unmatched ?? "—"}</td>
                    <td className="text-right">
                      {r.status === "completed" ? (
                        <span className="fr-chip fr-chip-success">Completed</span>
                      ) : (
                        <span className="fr-chip fr-chip-warning">{r.status || "in progress"}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </AppShell>
  );
}

function ModuleCard({ id, to, icon: Icon, color, title, tag, last }) {
  return (
    <Link to={to} data-testid={`module-${id}`}
          className="fr-card p-6 group hover:border-slate-400 transition-colors">
      <div className="flex items-start justify-between">
        <div>
          <div className="flex items-center gap-2 mb-1">
            <div className="w-8 h-8 rounded-sm flex items-center justify-center"
                 style={{ background: "#ECFDF5", color }}>
              <Icon size={16} />
            </div>
            <div className="text-xs uppercase tracking-widest text-slate-500">{tag}</div>
          </div>
          <div className="text-lg font-semibold tracking-tight mt-2">{title}</div>
        </div>
        <ArrowRight size={18} className="text-slate-400 group-hover:text-slate-900 transition-colors" />
      </div>
      <div className="mt-4 pt-4 border-t text-sm" style={{ borderColor: "var(--fr-border)" }}>
        {last ? (
          <div className="flex justify-between">
            <span className="text-slate-500">Last run · {last.period || "—"}</span>
            <span className="font-mono font-medium">
              {last.match_rate ? `${Number(last.match_rate).toFixed(1)}% match` : "—"}
            </span>
          </div>
        ) : (
          <div className="text-slate-500">No runs yet — start your first reconciliation</div>
        )}
      </div>
    </Link>
  );
}

function greet() {
  const h = new Date().getHours();
  if (h < 12) return "morning";
  if (h < 17) return "afternoon";
  return "evening";
}

function buildKpis(d) {
  const bank = d?.bank || {};
  return [
    { id: "match-rate", label: "Bank Match Rate", icon: CheckCircle2,
      value: bank.match_rate ? `${Number(bank.match_rate).toFixed(1)}%` : "—",
      delta: bank.match_rate ? "on latest run" : "No runs yet",
      deltaKind: Number(bank.match_rate) >= 80 ? "good" : "warn",
    },
    { id: "unmatched-bank", label: "Unmatched (Bank)", icon: AlertCircle,
      value: bank.unmatched_bank ?? "—",
      delta: bank.period || "—",
    },
    { id: "closing-balance", label: "Closing Balance", icon: TrendingUp,
      value: bank.closing_balance ? inr(bank.closing_balance) : "—",
      delta: bank.period || "—",
    },
    { id: "amount-at-risk", label: "Amount at Risk", icon: Activity,
      value: d?.payment?.gateway_gap_inr ? inr(d.payment.gateway_gap_inr) : "—",
      delta: "Payment gateways",
      deltaKind: "warn",
    },
  ];
}

function buildRecent(runs) {
  const all = [];
  (runs.bank || []).slice(0, 5).forEach(r => all.push({
    module: "Bank", company: r.company, period: r.period,
    match_rate: r.match_rate, unmatched: r.unmatched_bank,
    run_date: r.run_date, status: r.status,
  }));
  (runs.payment || []).slice(0, 5).forEach(r => all.push({
    module: "Payment", company: r.company, period: r.period,
    match_rate: null, unmatched: r.outstanding_invoices,
    run_date: r.run_date, status: r.status,
  }));
  all.sort((a, b) => (b.run_date || "").localeCompare(a.run_date || ""));
  return all.slice(0, 8);
}
