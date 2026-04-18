import React, { useEffect, useState } from "react";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import "@/App.css";

import Landing from "@/pages/Landing";
import Pricing from "@/pages/Pricing";
import { Login, Signup } from "@/pages/Auth";
import Dashboard from "@/pages/Dashboard";
import BankRecon from "@/pages/BankRecon";
import GstRecon from "@/pages/GstRecon";
import PaymentRecon from "@/pages/PaymentRecon";
import Billing from "@/pages/Billing";
import BillingSuccess from "@/pages/BillingSuccess";
import History from "@/pages/History";
import Team from "@/pages/Team";
import Profile from "@/pages/Profile";
import { api, auth } from "@/lib/api";

function RequireAuth({ children }) {
  const [state, setState] = useState("checking"); // checking|authed|anon
  useEffect(() => {
    if (!auth.token) { setState("anon"); return; }
    api.get("/auth/me").then(r => { auth.user = r.data; setState("authed"); })
                       .catch(() => { auth.logout(); setState("anon"); });
  }, []);
  if (state === "checking") {
    return <div className="min-h-screen flex items-center justify-center text-slate-400 text-sm">Loading…</div>;
  }
  if (state === "anon") return <Navigate to="/login" replace />;
  return children;
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        {/* Public marketing */}
        <Route path="/" element={<Landing />} />
        <Route path="/pricing" element={<Pricing />} />
        <Route path="/login" element={<Login />} />
        <Route path="/signup" element={<Signup />} />

        {/* Billing success (public-ish — need token anyway) */}
        <Route path="/billing/success" element={<RequireAuth><BillingSuccess /></RequireAuth>} />

        {/* Authed app */}
        <Route path="/app" element={<RequireAuth><Dashboard /></RequireAuth>} />
        <Route path="/app/bank"    element={<RequireAuth><BankRecon /></RequireAuth>} />
        <Route path="/app/gst"     element={<RequireAuth><GstRecon /></RequireAuth>} />
        <Route path="/app/payment" element={<RequireAuth><PaymentRecon /></RequireAuth>} />
        <Route path="/app/billing" element={<RequireAuth><Billing /></RequireAuth>} />
        <Route path="/app/history" element={<RequireAuth><History /></RequireAuth>} />
        <Route path="/app/team"    element={<RequireAuth><Team /></RequireAuth>} />
        <Route path="/app/profile" element={<RequireAuth><Profile /></RequireAuth>} />

        {/* Catch-all */}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
