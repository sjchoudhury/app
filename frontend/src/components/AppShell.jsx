import React from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { auth } from "@/lib/api";
import {
  LayoutDashboard, Banknote, FileSpreadsheet, CreditCard,
  Users, Receipt, LogOut, Settings, Crown, ShieldCheck, Building2,
} from "lucide-react";

const NAV = [
  { to: "/app",           label: "Dashboard",   icon: LayoutDashboard, testid: "nav-dashboard" },
  { to: "/app/bank",      label: "Bank Recon",  icon: Banknote,         testid: "nav-bank" },
  { to: "/app/gst",       label: "GSTR-2B Recon", icon: FileSpreadsheet, testid: "nav-gst" },
  { to: "/app/payment",   label: "Payment Gateway", icon: CreditCard,     testid: "nav-payment" },
  { to: "/app/history",   label: "Run History", icon: Receipt,          testid: "nav-history" },
  { to: "/app/team",      label: "Team",        icon: Users,            testid: "nav-team" },
  { to: "/app/billing",   label: "Billing",     icon: Crown,            testid: "nav-billing" },
];

export default function AppShell({ children }) {
  const loc = useLocation();
  const nav = useNavigate();
  const user = auth.user;

  const doLogout = () => {
    auth.logout();
    nav("/login", { replace: true });
  };

  return (
    <div className="min-h-screen flex" style={{ background: "var(--fr-bg)" }}>
      <aside
        data-testid="app-sidebar"
        className="w-60 shrink-0 border-r bg-white flex flex-col"
        style={{ borderColor: "var(--fr-border)" }}
      >
        <Link to="/" data-testid="sidebar-logo" className="px-6 py-5 flex items-center gap-2 border-b" style={{ borderColor: "var(--fr-border)" }}>
          <div className="w-7 h-7 rounded-sm flex items-center justify-center" style={{ background: "var(--fr-primary)" }}>
            <ShieldCheck size={16} color="#fff" />
          </div>
          <span className="font-semibold text-lg tracking-tight">FinRecon</span>
        </Link>
        <nav className="flex-1 px-3 py-4 space-y-1">
          {NAV.map((item) => {
            const active = loc.pathname === item.to ||
              (item.to !== "/app" && loc.pathname.startsWith(item.to));
            const Icon = item.icon;
            return (
              <Link
                key={item.to}
                to={item.to}
                data-testid={item.testid}
                className={`flex items-center gap-3 px-3 py-2 rounded-sm text-sm transition-colors ${
                  active ? "bg-slate-100 text-slate-900 font-medium"
                         : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                }`}
              >
                <Icon size={16} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
        <div className="border-t p-3 space-y-1" style={{ borderColor: "var(--fr-border)" }}>
          <Link
            to="/app/profile"
            data-testid="sidebar-profile"
            className="flex items-center gap-3 px-3 py-2 rounded-sm text-sm text-slate-600 hover:bg-slate-50"
          >
            <Settings size={16} /><span>Profile & Settings</span>
          </Link>
          <div className="px-3 py-2 text-xs border-t mt-2 pt-3" style={{ borderColor: "var(--fr-border)" }}>
            <div className="font-medium text-slate-900 truncate">{user?.name || "User"}</div>
            <div className="text-slate-500 truncate text-[11px]">{user?.email}</div>
            {user?.company_name && (
              <div className="flex items-center gap-1 mt-1 text-slate-500 text-[11px]">
                <Building2 size={11} /> {user.company_name}
              </div>
            )}
          </div>
          <button
            onClick={doLogout}
            data-testid="sidebar-logout"
            className="w-full flex items-center gap-3 px-3 py-2 rounded-sm text-sm text-slate-600 hover:bg-slate-50 hover:text-red-600"
          >
            <LogOut size={16} /><span>Sign out</span>
          </button>
        </div>
      </aside>
      <main className="flex-1 min-w-0 overflow-x-hidden">
        <div className="fr-fade-in">{children}</div>
      </main>
    </div>
  );
}
