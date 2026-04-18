import React, { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@/lib/api";
import { CheckCircle2, XCircle, Loader2, Crown } from "lucide-react";

export default function BillingSuccess() {
  const [sp] = useSearchParams();
  const sid  = sp.get("session_id");
  const [state, setState] = useState("polling"); // polling|paid|failed
  const [detail, setDetail] = useState(null);
  const [tries, setTries] = useState(0);
  const nav = useNavigate();

  useEffect(() => {
    if (!sid) { setState("failed"); return; }
    let active = true;
    let attempts = 0;
    const poll = async () => {
      if (!active) return;
      attempts++; setTries(attempts);
      if (attempts > 10) { setState("failed"); return; }
      try {
        const { data } = await api.get(`/subscription/status/${sid}`);
        setDetail(data);
        if (data.status === "paid") { setState("paid"); return; }
        if (data.status === "expired") { setState("failed"); return; }
      } catch (e) { /* ignore, will retry */ }
      setTimeout(poll, 2000);
    };
    poll();
    return () => { active = false; };
  }, [sid]);

  return (
    <AppShell>
      <div className="px-8 lg:px-12 py-16 max-w-2xl mx-auto">
        <div className="fr-card p-10 text-center" data-testid="billing-success-card">
          {state === "polling" && (
            <>
              <Loader2 size={44} className="animate-spin mx-auto text-slate-400" />
              <h1 className="mt-5 text-2xl font-semibold tracking-tight">Confirming your payment…</h1>
              <p className="text-slate-600 mt-2">Hold on, we're checking with Stripe. Attempt {tries}/10.</p>
            </>
          )}
          {state === "paid" && (
            <>
              <div className="w-16 h-16 rounded-full mx-auto flex items-center justify-center"
                   style={{ background: "#D1FAE5", color: "var(--fr-primary)" }}>
                <CheckCircle2 size={32} />
              </div>
              <div className="inline-flex items-center gap-2 mt-5 text-xs uppercase tracking-widest" style={{ color: "var(--fr-primary)" }}>
                <Crown size={14} /> Welcome to FinRecon {detail?.plan_id || "Pro"}
              </div>
              <h1 className="mt-3 text-3xl font-semibold tracking-tight">Payment successful.</h1>
              <p className="text-slate-600 mt-2">Your subscription is now active. Let's get you to the dashboard.</p>
              <div className="mt-7 flex justify-center gap-3">
                <button onClick={() => nav("/app")} data-testid="go-dashboard" className="fr-btn-primary">Open dashboard</button>
                <button onClick={() => nav("/app/billing")} className="fr-btn-secondary">View billing</button>
              </div>
            </>
          )}
          {state === "failed" && (
            <>
              <div className="w-16 h-16 rounded-full mx-auto flex items-center justify-center"
                   style={{ background: "#FEE2E2", color: "#991B1B" }}>
                <XCircle size={32} />
              </div>
              <h1 className="mt-5 text-2xl font-semibold tracking-tight">Couldn't confirm your payment</h1>
              <p className="text-slate-600 mt-2">
                If you were charged, our system will reconcile automatically within a few minutes. You can check your billing history.
              </p>
              <div className="mt-6 flex justify-center gap-3">
                <button onClick={() => nav("/app/billing")} className="fr-btn-primary">Go to billing</button>
                <button onClick={() => nav("/pricing")} className="fr-btn-secondary">Back to pricing</button>
              </div>
            </>
          )}
        </div>
      </div>
    </AppShell>
  );
}
