import React from "react";
import { Link } from "react-router-dom";
import { ShieldCheck, Twitter, Linkedin, Mail } from "lucide-react";

export function MarketingNav({ current }) {
  const links = [
    { to: "/", label: "Home" },
    { to: "/#modules", label: "Modules" },
    { to: "/pricing", label: "Pricing" },
    { to: "/#why", label: "Why FinRecon" },
  ];
  return (
    <header
      data-testid="marketing-nav"
      className="sticky top-0 z-40 border-b backdrop-blur"
      style={{ background: "rgba(251,251,249,0.85)", borderColor: "var(--fr-border)" }}
    >
      <div className="fr-container h-16 flex items-center justify-between">
        <Link to="/" data-testid="marketing-logo" className="flex items-center gap-2">
          <div className="w-8 h-8 rounded-sm flex items-center justify-center" style={{ background: "var(--fr-primary)" }}>
            <ShieldCheck size={18} color="#fff" />
          </div>
          <div className="leading-tight">
            <div className="font-semibold text-lg tracking-tight">FinRecon</div>
            <div className="text-[10px] text-slate-500 tracking-widest uppercase">Reconciliation OS</div>
          </div>
        </Link>
        <nav className="hidden md:flex items-center gap-8 text-sm">
          {links.map(l => (
            <a key={l.to} href={l.to} data-testid={`nav-${l.label.toLowerCase()}`}
               className={`transition-colors hover:text-slate-900 ${current === l.label ? "text-slate-900 font-medium" : "text-slate-600"}`}>
              {l.label}
            </a>
          ))}
        </nav>
        <div className="flex items-center gap-2">
          <Link to="/login" data-testid="nav-login" className="fr-btn-ghost text-sm">Sign in</Link>
          <Link to="/signup" data-testid="nav-signup" className="fr-btn-primary text-sm">Start free trial</Link>
        </div>
      </div>
    </header>
  );
}

export function MarketingFooter() {
  return (
    <footer
      data-testid="marketing-footer"
      className="border-t mt-24"
      style={{ borderColor: "var(--fr-border)", background: "#fff" }}
    >
      <div className="fr-container py-16 grid grid-cols-2 md:grid-cols-4 gap-8">
        <div className="col-span-2 md:col-span-1">
          <div className="flex items-center gap-2 mb-3">
            <div className="w-7 h-7 rounded-sm flex items-center justify-center" style={{ background: "var(--fr-primary)" }}>
              <ShieldCheck size={16} color="#fff" />
            </div>
            <span className="font-semibold tracking-tight">FinRecon</span>
          </div>
          <p className="text-sm text-slate-600 leading-relaxed">
            Audit-grade reconciliation for Indian CA firms and finance teams.
          </p>
        </div>
        <div>
          <div className="text-xs uppercase tracking-widest text-slate-500 mb-3">Product</div>
          <ul className="space-y-2 text-sm text-slate-700">
            <li><a href="/#modules" className="hover:text-slate-900">Bank Reconciliation</a></li>
            <li><a href="/#modules" className="hover:text-slate-900">GSTR-2B Reconciliation</a></li>
            <li><a href="/#modules" className="hover:text-slate-900">Payment Gateway</a></li>
            <li><Link to="/pricing" className="hover:text-slate-900">Pricing</Link></li>
          </ul>
        </div>
        <div>
          <div className="text-xs uppercase tracking-widest text-slate-500 mb-3">Company</div>
          <ul className="space-y-2 text-sm text-slate-700">
            <li><a href="/#why" className="hover:text-slate-900">Why FinRecon</a></li>
            <li><a href="mailto:hello@finrecon.in" className="hover:text-slate-900">Contact</a></li>
            <li><a href="/#security" className="hover:text-slate-900">Security</a></li>
          </ul>
        </div>
        <div>
          <div className="text-xs uppercase tracking-widest text-slate-500 mb-3">Connect</div>
          <ul className="space-y-2 text-sm text-slate-700">
            <li><a href="mailto:hello@finrecon.in" className="flex items-center gap-2 hover:text-slate-900"><Mail size={14}/>hello@finrecon.in</a></li>
            <li><a href="#" className="flex items-center gap-2 hover:text-slate-900"><Linkedin size={14}/>LinkedIn</a></li>
            <li><a href="#" className="flex items-center gap-2 hover:text-slate-900"><Twitter size={14}/>Twitter</a></li>
          </ul>
        </div>
      </div>
      <div className="border-t" style={{ borderColor: "var(--fr-border)" }}>
        <div className="fr-container py-5 flex flex-col sm:flex-row items-center justify-between text-xs text-slate-500 gap-2">
          <div>© 2026 FinRecon. Built for Indian finance teams.</div>
          <div className="flex gap-5">
            <a href="#" className="hover:text-slate-900">Privacy</a>
            <a href="#" className="hover:text-slate-900">Terms</a>
            <a href="#" className="hover:text-slate-900">DPA</a>
          </div>
        </div>
      </div>
    </footer>
  );
}
