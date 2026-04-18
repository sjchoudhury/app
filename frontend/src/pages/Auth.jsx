import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, auth } from "@/lib/api";
import { ShieldCheck, ArrowRight, Check } from "lucide-react";

export function Login() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);
  const nav = useNavigate();

  const submit = async (e) => {
    e.preventDefault();
    setErr(""); setLoading(true);
    try {
      const { data } = await api.post("/auth/login", { email, password });
      auth.token = data.token;
      auth.user  = data.user;
      nav("/app", { replace: true });
    } catch (e) {
      setErr(e?.response?.data?.detail || "Login failed");
    } finally { setLoading(false); }
  };

  return <AuthScaffold
    title="Sign in to FinRecon"
    subtitle="Close your month-end like it's 2026."
    testid="login-page"
  >
    <form onSubmit={submit} className="space-y-4" data-testid="login-form">
      <div>
        <label className="text-xs uppercase tracking-widest text-slate-500">Email</label>
        <input
          data-testid="login-email"
          className="fr-input mt-1" type="email" required autoFocus
          value={email} onChange={e => setEmail(e.target.value)}
          placeholder="you@firm.in"
        />
      </div>
      <div>
        <div className="flex items-center justify-between">
          <label className="text-xs uppercase tracking-widest text-slate-500">Password</label>
          <a href="#" className="text-xs text-slate-500 hover:text-slate-900">Forgot?</a>
        </div>
        <input
          data-testid="login-password"
          className="fr-input mt-1" type="password" required
          value={password} onChange={e => setPassword(e.target.value)}
          placeholder="••••••••"
        />
      </div>
      {err && <div data-testid="login-error" className="text-sm text-red-600 border border-red-200 bg-red-50 rounded-sm px-3 py-2">{err}</div>}
      <button type="submit" data-testid="login-submit" disabled={loading}
              className="fr-btn-primary w-full justify-center">
        {loading ? "Signing in…" : "Sign in"} <ArrowRight size={16} />
      </button>
      <div className="text-sm text-center text-slate-500">
        New to FinRecon? <Link to="/signup" className="font-medium text-slate-900 underline-offset-4 hover:underline">Start free trial</Link>
      </div>
    </form>
  </AuthScaffold>;
}

export function Signup() {
  const [name, setName]             = useState("");
  const [email, setEmail]           = useState("");
  const [company, setCompany]       = useState("");
  const [password, setPassword]     = useState("");
  const [err, setErr]               = useState("");
  const [loading, setLoading]       = useState(false);
  const nav = useNavigate();

  const submit = async (e) => {
    e.preventDefault();
    setErr(""); setLoading(true);
    try {
      const { data } = await api.post("/auth/register", {
        name, email, password, company_name: company,
      });
      if (data?.token && data?.user) {
        auth.token = data.token; auth.user = data.user;
        nav("/app", { replace: true });
      } else {
        nav("/login", { replace: true });
      }
    } catch (e) {
      setErr(e?.response?.data?.detail || "Sign up failed");
    } finally { setLoading(false); }
  };

  return <AuthScaffold
    title="Create your workspace"
    subtitle="Full Professional access, 14 days free. No credit card."
    testid="signup-page"
  >
    <form onSubmit={submit} className="space-y-4" data-testid="signup-form">
      <div className="grid grid-cols-2 gap-3">
        <div>
          <label className="text-xs uppercase tracking-widest text-slate-500">Your name</label>
          <input data-testid="signup-name" className="fr-input mt-1" required value={name} onChange={e=>setName(e.target.value)} placeholder="Ritu Sharma" />
        </div>
        <div>
          <label className="text-xs uppercase tracking-widest text-slate-500">Work email</label>
          <input data-testid="signup-email" type="email" className="fr-input mt-1" required value={email} onChange={e=>setEmail(e.target.value)} placeholder="you@firm.in" />
        </div>
      </div>
      <div>
        <label className="text-xs uppercase tracking-widest text-slate-500">Firm / Company name</label>
        <input data-testid="signup-company" className="fr-input mt-1" required value={company} onChange={e=>setCompany(e.target.value)} placeholder="Acme CA & Associates" />
      </div>
      <div>
        <label className="text-xs uppercase tracking-widest text-slate-500">Password</label>
        <input data-testid="signup-password" type="password" minLength={8} className="fr-input mt-1" required value={password} onChange={e=>setPassword(e.target.value)} placeholder="At least 8 characters" />
      </div>
      {err && <div data-testid="signup-error" className="text-sm text-red-600 border border-red-200 bg-red-50 rounded-sm px-3 py-2">{err}</div>}
      <button type="submit" data-testid="signup-submit" disabled={loading}
              className="fr-btn-primary w-full justify-center">
        {loading ? "Creating workspace…" : "Start 14-day free trial"} <ArrowRight size={16} />
      </button>
      <div className="text-sm text-center text-slate-500">
        Already have an account? <Link to="/login" className="font-medium text-slate-900 underline-offset-4 hover:underline">Sign in</Link>
      </div>
    </form>
  </AuthScaffold>;
}

function AuthScaffold({ title, subtitle, children, testid }) {
  return (
    <div data-testid={testid} className="min-h-screen grid md:grid-cols-2">
      <div className="hidden md:flex flex-col justify-between p-12 relative" style={{ background: "var(--fr-primary)", color: "#fff" }}>
        <div className="absolute inset-0 fr-ledger-lines opacity-15" />
        <Link to="/" className="flex items-center gap-2 relative">
          <div className="w-8 h-8 rounded-sm flex items-center justify-center bg-white/10 border border-white/20">
            <ShieldCheck size={18} color="#fff" />
          </div>
          <div className="font-semibold text-lg tracking-tight">FinRecon</div>
        </Link>
        <div className="relative">
          <div className="text-emerald-100/80 text-sm uppercase tracking-widest mb-3">Built for Indian finance teams</div>
          <h2 className="text-4xl font-semibold tracking-tighter leading-tight">
            Three engines. <br />
            One upload box. <br />
            Auditor-ready Excel <br /> in seconds.
          </h2>
          <ul className="mt-8 space-y-3 text-emerald-50/90 text-sm">
            {["6-pass bank matching with ActivMoney intelligence",
              "Invoice-level GSTR-2B reconciliation + ITC at risk",
              "Stripe, PhonePe, Cashfree, Zoho Payments in one pass",
              "AI CFO narrative on every reconciliation",
              "Immutable audit trail + SHA-256 fingerprint"].map((s, i) => (
              <li key={i} className="flex items-start gap-2"><Check size={16} className="mt-0.5 text-emerald-200"/>{s}</li>
            ))}
          </ul>
        </div>
        <div className="relative text-xs text-emerald-100/60">
          “Our articles used to spend 3 full days on bank recon. Now one senior does it before lunch.”
          <div className="mt-1 font-medium text-white/80">— Partner, CA firm · Bengaluru</div>
        </div>
      </div>
      <div className="flex flex-col p-6 md:p-12 justify-center">
        <div className="max-w-md w-full mx-auto">
          <div className="md:hidden mb-6">
            <Link to="/" className="flex items-center gap-2">
              <div className="w-8 h-8 rounded-sm flex items-center justify-center" style={{ background: "var(--fr-primary)" }}>
                <ShieldCheck size={18} color="#fff" />
              </div>
              <div className="font-semibold tracking-tight">FinRecon</div>
            </Link>
          </div>
          <div className="mb-8">
            <h1 className="text-3xl font-semibold tracking-tighter">{title}</h1>
            <p className="mt-2 text-slate-600">{subtitle}</p>
          </div>
          {children}
          <div className="mt-8 text-xs text-slate-500 text-center">
            Secure · 256-bit TLS · Data hosted in Mumbai
          </div>
        </div>
      </div>
    </div>
  );
}
