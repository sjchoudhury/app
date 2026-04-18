import React, { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { api, inr, fmtDate } from "@/lib/api";
import { Link } from "react-router-dom";
import { Crown, Check, ArrowRight, Clock, CreditCard } from "lucide-react";

export default function Billing() {
  const [sub, setSub]           = useState(null);
  const [plans, setPlans]       = useState([]);
  const [history, setHistory]   = useState([]);
  const [cycle, setCycle]       = useState("monthly");
  const [loading, setLoading]   = useState("");

  useEffect(() => {
    Promise.all([
      api.get("/subscription/me").then(r => r.data),
      api.get("/subscription/plans").then(r => r.data.plans || []),
      api.get("/subscription/history").then(r => r.data.history || []),
    ]).then(([s, p, h]) => { setSub(s); setPlans(p); setHistory(h); setCycle(s?.cycle || "monthly"); });
  }, []);

  const upgrade = async (plan_id) => {
    setLoading(plan_id);
    try {
      const origin_url = window.location.origin;
      const { data } = await api.post("/subscription/checkout", { plan_id, cycle, origin_url });
      if (data?.url) window.location.href = data.url;
    } catch (e) {
      alert(e?.response?.data?.detail || "Checkout failed");
      setLoading("");
    }
  };

  const currentPlan = plans.find(p => p.id === sub?.plan_id);

  return (
    <AppShell>
      <div className="px-8 lg:px-12 py-10 max-w-6xl">
        <div className="text-xs uppercase tracking-widest text-slate-500 mb-2">Billing</div>
        <h1 className="text-4xl font-semibold tracking-tighter">Subscription &amp; Billing</h1>
        <p className="text-slate-600 mt-2">Manage your plan, view usage and download invoices.</p>

        {/* Current plan */}
        {sub && (
          <div data-testid="current-plan-card"
               className="fr-card p-6 mt-8 relative overflow-hidden"
               style={{ background: "var(--fr-primary)", color: "#fff", border: "none" }}>
            <div className="absolute inset-0 fr-ledger-lines opacity-15" />
            <div className="relative flex items-start justify-between gap-6 flex-wrap">
              <div>
                <div className="flex items-center gap-2 text-emerald-100 text-xs uppercase tracking-widest">
                  <Crown size={14} /> Current plan
                </div>
                <div className="mt-2 text-3xl font-semibold tracking-tight">
                  {sub.trialing ? "Professional (Trial)" : currentPlan?.name || sub.plan_id}
                </div>
                <div className="mt-1 text-emerald-100/80 text-sm flex items-center gap-2">
                  <Clock size={13} />
                  {sub.trialing
                    ? `Trial ends ${fmtDate(sub.current_period_end)}`
                    : sub.active
                      ? `Renews ${fmtDate(sub.current_period_end)}`
                      : "Inactive"}
                </div>
              </div>
              <div className="flex gap-2">
                <button
                  onClick={() => document.getElementById("plans-grid").scrollIntoView({behavior:"smooth"})}
                  data-testid="manage-plan-btn"
                  className="px-4 py-2 bg-white rounded-sm text-sm font-medium"
                  style={{ color: "var(--fr-primary)" }}>
                  Change plan <ArrowRight size={14} className="inline ml-1" />
                </button>
              </div>
            </div>
          </div>
        )}

        {/* Plans grid */}
        <div id="plans-grid" className="mt-10">
          <div className="flex items-center justify-between mb-6">
            <h2 className="text-2xl font-semibold tracking-tight">Available plans</h2>
            <div className="inline-flex items-center p-1 rounded-sm border bg-white" style={{ borderColor: "var(--fr-border)" }}>
              {["monthly", "annual"].map(c => (
                <button key={c} onClick={() => setCycle(c)}
                        className={`px-3 py-1.5 text-xs rounded-sm ${cycle === c ? "font-semibold" : "text-slate-600"}`}
                        style={cycle === c ? { background: "var(--fr-primary)", color: "#fff" } : {}}>
                  {c === "monthly" ? "Monthly" : "Annual –16%"}
                </button>
              ))}
            </div>
          </div>

          <div className="grid lg:grid-cols-3 gap-4">
            {plans.map((p) => {
              const amount = cycle === "annual" ? p.annual : p.monthly;
              const per = cycle === "annual" ? amount / 12 : amount;
              const isCurrent = sub?.plan_id === p.id && sub?.status === "active";
              return (
                <div key={p.id} data-testid={`plan-${p.id}`}
                     className="fr-card p-6 flex flex-col"
                     style={p.popular ? { borderColor: "var(--fr-primary)", borderWidth: 2 } : {}}>
                  <div className="flex items-center justify-between">
                    <div>
                      <div className="font-semibold text-lg tracking-tight">{p.name}</div>
                      <div className="text-xs text-slate-500">{p.tagline}</div>
                    </div>
                    {p.popular && <span className="fr-chip fr-chip-success">Popular</span>}
                  </div>
                  <div className="mt-4 pb-4 border-b" style={{ borderColor: "var(--fr-border)" }}>
                    <span className="font-mono text-3xl font-semibold">{inr(per)}</span>
                    <span className="text-slate-500 text-sm"> / mo</span>
                  </div>
                  <ul className="mt-4 space-y-2 text-sm flex-1">
                    {(p.features || []).slice(0, 6).map((f, i) => (
                      <li key={i} className="flex items-start gap-2">
                        <Check size={14} className="mt-1 shrink-0" style={{ color: "var(--fr-primary)" }} />
                        <span>{f}</span>
                      </li>
                    ))}
                  </ul>
                  {isCurrent ? (
                    <div className="mt-6 text-center text-sm text-slate-500 py-2">Current plan</div>
                  ) : (
                    <button onClick={() => upgrade(p.id)} disabled={loading === p.id}
                            data-testid={`upgrade-${p.id}`}
                            className={p.popular ? "mt-6 fr-btn-primary justify-center" : "mt-6 fr-btn-secondary justify-center"}>
                      {loading === p.id ? "Redirecting..." : `Upgrade to ${p.name}`} <ArrowRight size={14} />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Billing history */}
        <div className="mt-12 fr-card">
          <div className="px-5 py-4 border-b font-semibold flex items-center gap-2" style={{ borderColor: "var(--fr-border)" }}>
            <CreditCard size={16} /> Billing history
          </div>
          <table className="fr-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Plan</th>
                <th>Cycle</th>
                <th className="text-right">Amount</th>
                <th>Status</th>
                <th>Session</th>
              </tr>
            </thead>
            <tbody>
              {history.length === 0 && (
                <tr><td colSpan={6} className="text-center text-slate-500 py-10">No transactions yet.</td></tr>
              )}
              {history.map((t, i) => (
                <tr key={i}>
                  <td>{fmtDate(t.created_at)}</td>
                  <td className="font-medium">{t.plan_id}</td>
                  <td className="text-slate-600">{t.cycle}</td>
                  <td className="num">{inr(t.amount)}</td>
                  <td>
                    <span className={`fr-chip ${t.status === 'paid' ? 'fr-chip-success' :
                                                 t.status === 'initiated' ? 'fr-chip-warning' : 'fr-chip-danger'}`}>
                      {t.status}
                    </span>
                  </td>
                  <td className="font-mono text-xs text-slate-500 truncate max-w-[160px]">{t.session_id}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </AppShell>
  );
}
