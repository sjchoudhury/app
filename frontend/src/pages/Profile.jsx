import React, { useState } from "react";
import AppShell from "@/components/AppShell";
import { api, auth } from "@/lib/api";
import { User, Mail, Lock, CheckCircle2 } from "lucide-react";

export default function Profile() {
  const [user, setUser] = useState(auth.user || {});
  const [ok, setOk] = useState("");

  const section = (title, icon, children) => (
    <div className="fr-card p-6">
      <div className="flex items-center gap-2 mb-4">
        {icon}
        <h3 className="font-semibold tracking-tight">{title}</h3>
      </div>
      {children}
    </div>
  );

  return (
    <AppShell>
      <div className="px-8 lg:px-12 py-10 max-w-3xl">
        <div className="text-xs uppercase tracking-widest text-slate-500 mb-2">Account</div>
        <h1 className="text-4xl font-semibold tracking-tighter">Profile &amp; Settings</h1>
        <p className="text-slate-600 mt-2">Manage your personal account.</p>

        {ok && <div data-testid="profile-ok" className="mt-6 fr-card p-3 flex items-center gap-2"
                    style={{ background: "#F0FDF4", borderColor: "#BBF7D0", color: "#065F46" }}>
            <CheckCircle2 size={16} /> {ok}
          </div>}

        <div className="mt-6 space-y-4">
          {section("Profile", <User size={16} />,
            <ProfileForm user={user} onUpdate={(u) => { setUser(u); auth.user = u; setOk("Profile updated"); }} />)}
          {section("Email", <Mail size={16} />,
            <EmailForm user={user} onUpdate={(u) => { setUser(u); auth.user = u; setOk("Email changed"); }} />)}
          {section("Password", <Lock size={16} />,
            <PasswordForm onUpdate={() => setOk("Password updated")} />)}
        </div>
      </div>
    </AppShell>
  );
}

function ProfileForm({ user, onUpdate }) {
  const [name, setName] = useState(user?.name || "");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");
  const submit = async (e) => {
    e.preventDefault(); setErr(""); setLoading(true);
    try { await api.post("/auth/profile/name", { name }); onUpdate({ ...user, name }); }
    catch (e) { setErr(e?.response?.data?.detail || "Failed"); }
    finally { setLoading(false); }
  };
  return (
    <form onSubmit={submit} className="space-y-3" data-testid="profile-form">
      <div className="grid md:grid-cols-2 gap-3">
        <div>
          <label className="text-xs uppercase tracking-widest text-slate-500">Display name</label>
          <input className="fr-input mt-1" value={name} onChange={e => setName(e.target.value)} />
        </div>
        <div>
          <label className="text-xs uppercase tracking-widest text-slate-500">Workspace</label>
          <input disabled className="fr-input mt-1" value={user?.company_name || ""} />
        </div>
      </div>
      {err && <div className="text-sm text-red-600">{err}</div>}
      <button disabled={loading} data-testid="profile-save" className="fr-btn-primary">{loading?"Saving…":"Save"}</button>
    </form>
  );
}

function EmailForm({ user, onUpdate }) {
  const [newEmail, setNewEmail] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState(""); const [loading, setLoading] = useState(false);
  const submit = async (e) => {
    e.preventDefault(); setErr(""); setLoading(true);
    try { await api.post("/auth/profile/email", { new_email: newEmail, password });
          onUpdate({ ...user, email: newEmail }); setNewEmail(""); setPassword(""); }
    catch (e) { setErr(e?.response?.data?.detail || "Failed"); }
    finally { setLoading(false); }
  };
  return (
    <form onSubmit={submit} className="space-y-3">
      <div className="text-sm text-slate-600">Current: <span className="font-mono">{user?.email}</span></div>
      <div className="grid md:grid-cols-2 gap-3">
        <div>
          <label className="text-xs uppercase tracking-widest text-slate-500">New email</label>
          <input type="email" required className="fr-input mt-1" value={newEmail} onChange={e=>setNewEmail(e.target.value)} />
        </div>
        <div>
          <label className="text-xs uppercase tracking-widest text-slate-500">Confirm password</label>
          <input type="password" required className="fr-input mt-1" value={password} onChange={e=>setPassword(e.target.value)} />
        </div>
      </div>
      {err && <div className="text-sm text-red-600">{err}</div>}
      <button disabled={loading} className="fr-btn-secondary">{loading?"Updating…":"Change email"}</button>
    </form>
  );
}

function PasswordForm({ onUpdate }) {
  const [oldP, setOldP] = useState(""); const [newP, setNewP] = useState("");
  const [err, setErr] = useState(""); const [loading, setLoading] = useState(false);
  const submit = async (e) => {
    e.preventDefault(); setErr(""); setLoading(true);
    try { await api.post("/auth/profile/password", { old_password: oldP, new_password: newP });
          setOldP(""); setNewP(""); onUpdate(); }
    catch (e) { setErr(e?.response?.data?.detail || "Failed"); }
    finally { setLoading(false); }
  };
  return (
    <form onSubmit={submit} className="space-y-3">
      <div className="grid md:grid-cols-2 gap-3">
        <div>
          <label className="text-xs uppercase tracking-widest text-slate-500">Current password</label>
          <input type="password" required className="fr-input mt-1" value={oldP} onChange={e=>setOldP(e.target.value)} />
        </div>
        <div>
          <label className="text-xs uppercase tracking-widest text-slate-500">New password</label>
          <input type="password" required minLength={8} className="fr-input mt-1" value={newP} onChange={e=>setNewP(e.target.value)} />
        </div>
      </div>
      {err && <div className="text-sm text-red-600">{err}</div>}
      <button disabled={loading} className="fr-btn-secondary">{loading?"Updating…":"Change password"}</button>
    </form>
  );
}
