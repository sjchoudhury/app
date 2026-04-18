import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { MarketingNav, MarketingFooter } from "@/components/Marketing";
import {
  Banknote, FileSpreadsheet, CreditCard, ShieldCheck, Clock, Sparkles,
  CheckCircle2, ArrowRight, TrendingUp, Zap, FileLock, Building2, Activity,
} from "lucide-react";

const MODULES = [
  {
    key: "bank", icon: Banknote,
    title: "Bank Reconciliation",
    kicker: "6-pass matching engine",
    body:
      "Upload Kotak, HDFC, ICICI, SBI or any bank statement (PDF/Excel) + your Zoho/Tally/Busy ledger. Our 6-pass engine matches on reference, narration, amount windows and 16 counterparty patterns — then auto-reconciles sweep FDs so your real gap drops near zero.",
    stats: [
      { k: "Match rate", v: "81.9%" },
      { k: "Auto-matched", v: "₹36L" },
      { k: "Time saved", v: "4 days / mo" },
    ],
  },
  {
    key: "gst", icon: FileSpreadsheet,
    title: "GSTR-2B / IMS Reconciliation",
    kicker: "Find ITC at risk before your CA does",
    body:
      "Upload GSTR-2B or IMS JSON from the GST portal + your purchase register. Get invoice-level match status, vendor risk scoring, QRMP detection, GSTIN validation and CGST/SGST/IGST split audit — with a 6-sheet auditor-ready Excel report.",
    stats: [
      { k: "Invoice-level match", v: "100%" },
      { k: "Vendor risk tiers", v: "3" },
      { k: "Sheet report", v: "6 tabs" },
    ],
  },
  {
    key: "payment", icon: CreditCard,
    title: "Payment Gateway Reconciliation",
    kicker: "Stripe · PhonePe · Cashfree · Zoho Payments",
    body:
      "One pass across customer → gateway → bank. Auto-detects file types, matches invoices (reference + fuzzy customer + tolerance), reconciles multi-currency settlements with 3% FX tolerance, and reports every rupee between gateway payout and Kotak credit.",
    stats: [
      { k: "Gateways", v: "6+" },
      { k: "FX tolerance", v: "3%" },
      { k: "Probable match", v: "Cross-sheet" },
    ],
  },
];

const TRUST = [
  "Zoho Books", "Kotak Mahindra", "Tally", "Busy", "Stripe", "PhonePe", "Cashfree", "RazorpayX"
];

const WHY = [
  { icon: Zap,          title: "From 3 days to 9 minutes",       body: "A month-end bank reconciliation that used to take a finance exec three working days is now a single upload and click." },
  { icon: Sparkles,     title: "AI CFO narrative",               body: "Every reconciliation ships with an executive summary, risk flags and smart categorisation of unmatched entries — ready for board decks." },
  { icon: FileLock,     title: "Audit-grade trail",              body: "Every run is SHA-256 fingerprinted with user, period, inputs and timestamp — your compliance team gets an immutable chain of evidence." },
  { icon: Building2,    title: "Multi-client CA-firm mode",      body: "Manage 50, 100 or 500 clients. Isolated workspaces, role-based access, bulk upload and white-labelled PDF deliverables." },
  { icon: Activity,     title: "Recurring-issue detection",      body: "The same ₹36,451 difference every month? We track it across periods and tell you when it was finally fixed." },
  { icon: ShieldCheck,  title: "Your data never leaves India",   body: "INR-first, GST-first, Zoho-first. Hosted in Mumbai, encrypted at rest and in transit, RBAC and audit logs by default." },
];

function AnimatedNum({ value, suffix = "" }) {
  const [n, setN] = useState(0);
  useEffect(() => {
    const target = Number(value) || 0;
    const step = target / 30;
    let cur = 0;
    const t = setInterval(() => {
      cur += step;
      if (cur >= target) { cur = target; clearInterval(t); }
      setN(cur);
    }, 22);
    return () => clearInterval(t);
  }, [value]);
  return <span>{Math.round(n).toLocaleString("en-IN")}{suffix}</span>;
}

export default function Landing() {
  return (
    <div>
      <MarketingNav current="Home" />

      {/* ── HERO ───────────────────────────────────────────────────────── */}
      <section className="relative overflow-hidden">
        <div className="absolute inset-0 fr-ledger-grid opacity-60 pointer-events-none" />
        <div className="fr-container relative pt-20 pb-24 md:pt-28 md:pb-32">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs font-medium border"
               style={{ borderColor: "var(--fr-border)", background: "#fff", color: "var(--fr-primary)" }}
               data-testid="hero-badge">
            <span className="w-1.5 h-1.5 rounded-full fr-pulse-dot" style={{ background: "var(--fr-success-border)" }} />
            New · AI CFO narrative in every reconciliation report
          </div>
          <h1 data-testid="hero-title" className="mt-6 text-5xl md:text-7xl font-semibold tracking-tighter leading-[1.02] max-w-4xl">
            The reconciliation <br />
            <span style={{ color: "var(--fr-primary)" }}>OS</span> for Indian <br />
            CA firms &amp; finance teams.
          </h1>
          <p className="mt-6 text-lg md:text-xl text-slate-600 max-w-2xl leading-relaxed">
            Bank. GSTR-2B. Payment gateway. Three engines, one upload box,
            auditor-ready Excel in seconds — with an immutable audit trail on every run.
          </p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            <Link to="/signup" data-testid="hero-cta-signup" className="fr-btn-primary text-[0.95rem]">
              Start 14-day free trial <ArrowRight size={16} />
            </Link>
            <Link to="/pricing" data-testid="hero-cta-pricing" className="fr-btn-secondary text-[0.95rem]">
              See pricing
            </Link>
            <span className="text-sm text-slate-500 ml-2 flex items-center gap-1.5">
              <CheckCircle2 size={14} style={{ color: "var(--fr-primary)" }} />
              No credit card · Cancel anytime
            </span>
          </div>

          {/* Proof strip */}
          <div className="mt-16 grid grid-cols-2 md:grid-cols-4 gap-px fr-card overflow-hidden">
            {[
              { k: "Avg. match rate",     v: "94", suffix: "%" },
              { k: "Reconciled this yr.", v: "2847", suffix: " Cr" },
              { k: "Minutes saved / run", v: "1420", suffix: "" },
              { k: "CA firms on board",   v: "180",  suffix: "+" },
            ].map((s) => (
              <div key={s.k} className="p-6 bg-white">
                <div className="text-xs uppercase tracking-widest text-slate-500">{s.k}</div>
                <div className="mt-2 font-mono text-3xl md:text-4xl font-semibold">
                  <AnimatedNum value={s.v} suffix={s.suffix} />
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── TRUST BAR ───────────────────────────────────────────────── */}
      <section className="border-y" style={{ borderColor: "var(--fr-border)", background: "#fff" }}>
        <div className="fr-container py-8">
          <div className="flex flex-wrap items-center justify-center gap-x-10 gap-y-3">
            <div className="text-xs uppercase tracking-widest text-slate-500 mr-2">
              Works seamlessly with
            </div>
            {TRUST.map(name => (
              <div key={name} className="font-semibold tracking-tight text-slate-600 text-sm uppercase">
                {name}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── MODULES ─────────────────────────────────────────────────── */}
      <section id="modules" className="fr-container py-24 md:py-32">
        <div className="max-w-2xl">
          <div className="text-xs uppercase tracking-widest text-slate-500 mb-3">Three engines</div>
          <h2 className="text-4xl md:text-5xl font-semibold tracking-tighter">
            Every reconciliation your team ever runs — <span style={{ color: "var(--fr-primary)" }}>in one place.</span>
          </h2>
          <p className="mt-4 text-slate-600 text-lg">
            We didn't build another accounting tool. We built the matching logic your CA does by hand,
            at machine speed, with a paper trail any auditor will love.
          </p>
        </div>

        <div className="mt-14 space-y-6">
          {MODULES.map((m, i) => {
            const Icon = m.icon;
            return (
              <div key={m.key}
                   data-testid={`module-card-${m.key}`}
                   className="fr-card grid grid-cols-1 md:grid-cols-12 gap-6 p-8 md:p-10 items-start hover:border-slate-300 transition-colors">
                <div className="md:col-span-1 flex md:block items-center gap-3">
                  <div className="w-10 h-10 rounded-sm flex items-center justify-center"
                       style={{ background: "#ECFDF5", color: "var(--fr-primary)", border: "1px solid #A7F3D0" }}>
                    <Icon size={18} />
                  </div>
                  <div className="font-mono text-xs text-slate-400 md:mt-3">0{i+1}</div>
                </div>
                <div className="md:col-span-7">
                  <div className="text-xs uppercase tracking-widest text-slate-500">{m.kicker}</div>
                  <h3 className="text-2xl md:text-3xl font-semibold tracking-tight mt-1">{m.title}</h3>
                  <p className="mt-3 text-slate-600 leading-relaxed">{m.body}</p>
                </div>
                <div className="md:col-span-4 grid grid-cols-3 md:grid-cols-1 gap-4">
                  {m.stats.map((s) => (
                    <div key={s.k} className="border-l pl-4" style={{ borderColor: "var(--fr-border)" }}>
                      <div className="text-[10px] uppercase tracking-widest text-slate-500">{s.k}</div>
                      <div className="font-mono text-xl font-semibold mt-1" style={{ color: "var(--fr-ink)" }}>{s.v}</div>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* ── WHY FINRECON ─────────────────────────────────────────────── */}
      <section id="why" className="py-24 md:py-32" style={{ background: "#fff", borderTop: "1px solid var(--fr-border)", borderBottom: "1px solid var(--fr-border)" }}>
        <div className="fr-container">
          <div className="flex flex-col md:flex-row md:items-end justify-between gap-6 mb-14">
            <div className="max-w-xl">
              <div className="text-xs uppercase tracking-widest text-slate-500 mb-3">Why FinRecon</div>
              <h2 className="text-4xl md:text-5xl font-semibold tracking-tighter">
                Precision your articles can't match, <br />
                at speed your clients demand.
              </h2>
            </div>
            <p className="text-slate-600 max-w-md">
              Built by people who have closed hundreds of month-ends.
              Every feature exists because a finance person asked for it after 11pm.
            </p>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-px border rounded-sm overflow-hidden" style={{ borderColor: "var(--fr-border)" }}>
            {WHY.map((w) => {
              const Icon = w.icon;
              return (
                <div key={w.title} className="bg-white p-8 hover:bg-slate-50 transition-colors">
                  <Icon size={20} style={{ color: "var(--fr-primary)" }} />
                  <h3 className="mt-5 text-lg font-semibold tracking-tight">{w.title}</h3>
                  <p className="mt-2 text-sm text-slate-600 leading-relaxed">{w.body}</p>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* ── ROI ────────────────────────────────────────────────────── */}
      <section className="fr-container py-24 md:py-28">
        <div className="fr-card p-8 md:p-14 relative overflow-hidden" style={{ background: "var(--fr-primary)", color: "#fff", border: "none" }}>
          <div className="absolute inset-0 fr-ledger-lines opacity-20 pointer-events-none" />
          <div className="relative grid md:grid-cols-2 gap-10 items-end">
            <div>
              <div className="text-xs uppercase tracking-widest opacity-70 mb-3">Return on investment</div>
              <h2 className="text-4xl md:text-5xl font-semibold tracking-tighter leading-tight">
                A ₹3,999 subscription saves one senior finance exec <br />
                <span className="font-mono">~28 hours</span> every month.
              </h2>
              <p className="mt-5 text-emerald-50/80 text-base max-w-md leading-relaxed">
                That's ₹84,000+ of loaded salary, every single month. Recovered errors, caught duplicates
                and uncovered GST leakage typically pay back the annual plan in the first reconciliation run.
              </p>
              <Link to="/pricing" data-testid="roi-cta" className="mt-7 inline-flex items-center gap-2 px-5 py-3 bg-white rounded-sm text-sm font-medium" style={{ color: "var(--fr-primary)" }}>
                View plans <ArrowRight size={16} />
              </Link>
            </div>
            <div className="grid grid-cols-2 gap-4">
              {[
                { k: "Hours saved / exec / mo", v: "28" },
                { k: "Duplicates caught (median)", v: "₹1.2L" },
                { k: "ITC at risk surfaced", v: "₹4.6L" },
                { k: "Avg. payback",             v: "< 1 run" },
              ].map(s => (
                <div key={s.k} className="border border-white/20 rounded-sm p-5 backdrop-blur-sm bg-white/5">
                  <div className="text-[10px] uppercase tracking-widest opacity-70">{s.k}</div>
                  <div className="mt-2 font-mono text-3xl font-semibold">{s.v}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* ── TESTIMONIAL ────────────────────────────────────────────── */}
      <section className="fr-container pb-24">
        <div className="grid md:grid-cols-2 gap-6">
          {[
            {
              q: "Our articles used to spend 3 full days on bank recon across 20 clients. With FinRecon, one senior does all 20 before lunch. The audit trail alone saved us during a GST scrutiny last month.",
              a: "Partner, Mid-size CA firm", city: "Bengaluru",
            },
            {
              q: "We caught ₹11.4L of ITC at risk in the first GSTR-2B reconciliation. The vendor risk scoring tells us exactly which of our 240 suppliers is missing filings — before we close the books.",
              a: "CFO, D2C brand", city: "Mumbai",
            },
          ].map((t, i) => (
            <blockquote key={i} data-testid={`testimonial-${i}`} className="fr-card p-8">
              <div className="text-sm text-slate-400 mb-3 font-mono">“</div>
              <p className="text-lg leading-relaxed text-slate-800">{t.q}</p>
              <footer className="mt-6 pt-6 border-t flex items-center gap-3" style={{ borderColor: "var(--fr-border)" }}>
                <div className="w-10 h-10 rounded-full flex items-center justify-center font-semibold text-white"
                     style={{ background: "var(--fr-primary)" }}>
                  {t.a[0]}
                </div>
                <div>
                  <div className="text-sm font-medium">{t.a}</div>
                  <div className="text-xs text-slate-500">{t.city} · India</div>
                </div>
              </footer>
            </blockquote>
          ))}
        </div>
      </section>

      {/* ── CTA ────────────────────────────────────────────────────── */}
      <section className="fr-container pb-24">
        <div className="fr-card p-10 md:p-16 text-center">
          <div className="text-xs uppercase tracking-widest text-slate-500 mb-4">Ready to close a clean month-end?</div>
          <h2 className="text-4xl md:text-5xl font-semibold tracking-tighter max-w-3xl mx-auto">
            Your next reconciliation is <span style={{ color: "var(--fr-primary)" }}>9 minutes</span> away.
          </h2>
          <p className="mt-4 text-slate-600 max-w-xl mx-auto">
            14 days of full Professional access. Bring your own files. Ship your first audit-ready report today.
          </p>
          <div className="mt-8 flex justify-center gap-3 flex-wrap">
            <Link to="/signup" data-testid="footer-cta-signup" className="fr-btn-primary">Start free trial <ArrowRight size={16} /></Link>
            <Link to="/pricing" data-testid="footer-cta-pricing" className="fr-btn-secondary">View pricing</Link>
          </div>
        </div>
      </section>

      <MarketingFooter />
    </div>
  );
}
