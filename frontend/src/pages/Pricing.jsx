import React, { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { MarketingNav, MarketingFooter } from "@/components/Marketing";
import { api, auth, inr } from "@/lib/api";
import { Check, ArrowRight, Zap, Crown, Building2, Sparkles } from "lucide-react";

const ICONS = { starter: Zap, professional: Sparkles, ca_firm: Crown };

export default function Pricing() {
  const [plans, setPlans] = useState([]);
  const [cycle, setCycle] = useState("monthly");
  const [loading, setLoading] = useState(true);
  const [checkingOut, setCheckingOut] = useState("");
  const nav = useNavigate();

  useEffect(() => {
    api.get("/subscription/plans").then(r => {
      setPlans(r.data.plans || []);
      setLoading(false);
    }).catch(() => setLoading(false));
  }, []);

  const upgrade = async (plan_id) => {
    if (!auth.token) {
      nav(`/signup?next=/pricing&plan=${plan_id}&cycle=${cycle}`);
      return;
    }
    setCheckingOut(plan_id);
    try {
      const origin_url = window.location.origin;
      const { data } = await api.post("/subscription/checkout", {
        plan_id, cycle, origin_url,
      });
      if (data?.url) window.location.href = data.url;
    } catch (e) {
      alert(e?.response?.data?.detail || "Checkout error");
      setCheckingOut("");
    }
  };

  return (
    <div>
      <MarketingNav current="Pricing" />
      <div className="fr-container py-16 md:py-24">
        <div className="max-w-3xl">
          <div className="text-xs uppercase tracking-widest text-slate-500 mb-3">Pricing</div>
          <h1 className="text-5xl md:text-6xl font-semibold tracking-tighter">
            Pay for what you reconcile. <br />
            <span style={{ color: "var(--fr-primary)" }}>Not per seat.</span>
          </h1>
          <p className="mt-5 text-slate-600 text-lg">
            14-day free trial on every plan. No credit card. Cancel anytime.
            Annual billing saves you two months — same features, lower price per month.
          </p>
        </div>

        {/* Cycle toggle */}
        <div className="mt-10 inline-flex items-center p-1 rounded-sm border bg-white" style={{ borderColor: "var(--fr-border)" }}>
          {["monthly", "annual"].map(c => (
            <button
              key={c}
              onClick={() => setCycle(c)}
              data-testid={`cycle-toggle-${c}`}
              className={`px-4 py-2 text-sm rounded-sm transition-colors ${cycle === c ? "font-semibold" : "text-slate-600"}`}
              style={cycle === c ? { background: "var(--fr-primary)", color: "#fff" } : {}}
            >
              {c === "monthly" ? "Monthly" : "Annual"}
              {c === "annual" && <span className="ml-2 text-[10px] font-mono opacity-70">–16%</span>}
            </button>
          ))}
        </div>

        <div className="mt-12 grid grid-cols-1 lg:grid-cols-3 gap-6">
          {loading && Array.from({length: 3}).map((_, i) => (
            <div key={i} className="fr-card p-8 h-[560px] animate-pulse bg-slate-100 border-slate-200"/>
          ))}
          {!loading && plans.map((p) => {
            const Icon = ICONS[p.id] || Zap;
            const popular = !!p.popular;
            const amount = cycle === "annual" ? p.annual : p.monthly;
            const perMonth = cycle === "annual" ? amount / 12 : amount;
            return (
              <div
                key={p.id}
                data-testid={`pricing-card-${p.id}`}
                className="fr-card relative p-8 flex flex-col"
                style={popular ? { borderColor: "var(--fr-primary)", borderWidth: 2, background: "linear-gradient(180deg, #F0FDF4 0%, #fff 60%)" } : {}}
              >
                {popular && (
                  <div className="absolute -top-3 left-6 px-3 py-1 text-xs font-semibold rounded-sm"
                       style={{ background: "var(--fr-primary)", color: "#fff" }}>
                    MOST POPULAR
                  </div>
                )}
                <div className="flex items-center gap-3">
                  <div className="w-10 h-10 rounded-sm flex items-center justify-center"
                       style={{ background: popular ? "var(--fr-primary)" : "#F1F5F9", color: popular ? "#fff" : "var(--fr-primary)" }}>
                    <Icon size={18} />
                  </div>
                  <div>
                    <div className="font-semibold text-xl tracking-tight">{p.name}</div>
                    <div className="text-xs text-slate-500">{p.tagline}</div>
                  </div>
                </div>
                <div className="mt-6 pb-6 border-b" style={{ borderColor: "var(--fr-border)" }}>
                  <div className="flex items-baseline gap-1">
                    <span className="font-mono text-5xl font-semibold tracking-tight">
                      {inr(perMonth)}
                    </span>
                    <span className="text-slate-500 text-sm">/ month</span>
                  </div>
                  {cycle === "annual" && (
                    <div className="text-xs text-slate-500 mt-1">
                      Billed {inr(amount)} annually
                    </div>
                  )}
                </div>
                <ul className="mt-6 space-y-2.5 text-sm flex-1">
                  {(p.features || []).map((f, i) => (
                    <li key={i} className="flex items-start gap-2.5">
                      <Check size={16} className="mt-0.5 shrink-0" style={{ color: "var(--fr-primary)" }} />
                      <span className="text-slate-700 leading-relaxed">{f}</span>
                    </li>
                  ))}
                </ul>
                <button
                  onClick={() => upgrade(p.id)}
                  data-testid={`pricing-cta-${p.id}`}
                  disabled={checkingOut === p.id}
                  className={popular ? "mt-8 fr-btn-primary justify-center w-full" : "mt-8 fr-btn-secondary justify-center w-full"}
                >
                  {checkingOut === p.id ? "Redirecting to Stripe..." : auth.token ? `Upgrade to ${p.name}` : `Start free trial`}
                  <ArrowRight size={16} />
                </button>
              </div>
            );
          })}
        </div>

        <div className="mt-16 fr-card p-8 md:p-10 flex flex-col md:flex-row items-start md:items-center gap-6 justify-between">
          <div>
            <div className="flex items-center gap-2 mb-2">
              <Building2 size={18} style={{ color: "var(--fr-primary)" }} />
              <h3 className="text-xl font-semibold tracking-tight">Enterprise / 500+ clients?</h3>
            </div>
            <p className="text-slate-600 text-sm max-w-xl">
              Custom pricing, on-prem deployment, dedicated data residency,
              SSO, custom SLAs and a named success manager. We'll build what you need.
            </p>
          </div>
          <a href="mailto:sales@finrecon.in?subject=Enterprise%20plan" data-testid="enterprise-cta" className="fr-btn-secondary">
            Talk to sales <ArrowRight size={16} />
          </a>
        </div>

        <div className="mt-20">
          <h2 className="text-2xl md:text-3xl font-semibold tracking-tight mb-8">Frequently asked</h2>
          <div className="grid md:grid-cols-2 gap-6">
            {[
              { q: "What's included in the free trial?", a: "Full Professional tier for 14 days — all 3 modules, AI insights, 3 companies, 500 reconciliations. No credit card required." },
              { q: "Can I switch plans later?",          a: "Yes — upgrade anytime. You only pay the difference. Downgrades apply at the next billing cycle." },
              { q: "What about GST?",                    a: "Prices shown exclude 18% GST. GST invoice issued automatically on every charge for ITC." },
              { q: "Do you store my data?",              a: "Yes — only the reconciliation summaries + audit trail for your history. Raw uploads are processed in-memory and discarded on completion." },
              { q: "Multi-user access?",                 a: "Starter includes 2 seats, Professional 10, CA Firm unlimited. Role-based access: admin / user / viewer." },
              { q: "Payment methods?",                   a: "Credit/debit cards via Stripe. For annual plans over ₹1L, we support direct bank transfer with a GST invoice." },
            ].map((f, i) => (
              <div key={i} className="fr-card p-6">
                <div className="font-medium text-slate-900">{f.q}</div>
                <div className="mt-2 text-sm text-slate-600 leading-relaxed">{f.a}</div>
              </div>
            ))}
          </div>
        </div>
      </div>
      <MarketingFooter />
    </div>
  );
}
