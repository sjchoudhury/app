import React, { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import { api, fmtDate, auth } from "@/lib/api";
import { UserPlus, Shield, Power, Mail, User as UserIcon, X } from "lucide-react";

export default function Team() {
  const [users, setUsers] = useState([]);
  const [showAdd, setShowAdd] = useState(false);
  const [loading, setLoading] = useState(true);

  const load = async () => {
    setLoading(true);
    try {
      const { data } = await api.get("/auth/users");
      setUsers(data.users || []);
    } catch (e) {
      setUsers([]);
    } finally { setLoading(false); }
  };

  useEffect(() => { load(); }, []);

  const toggle = async (id) => {
    try {
      await api.patch(`/auth/users/${id}/toggle`);
      load();
    } catch (e) { alert(e?.response?.data?.detail || "Failed"); }
  };

  return (
    <AppShell>
      <div className="px-8 lg:px-12 py-10 max-w-5xl">
        <div className="flex items-center justify-between mb-6">
          <div>
            <div className="text-xs uppercase tracking-widest text-slate-500 mb-2">Access</div>
            <h1 className="text-4xl font-semibold tracking-tighter">Team Members</h1>
            <p className="text-slate-600 mt-2">Invite your colleagues and manage permissions.</p>
          </div>
          <button onClick={() => setShowAdd(true)} data-testid="add-member-btn" className="fr-btn-primary">
            <UserPlus size={16} /> Invite member
          </button>
        </div>

        <div className="fr-card">
          <table className="fr-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Role</th>
                <th>Status</th>
                <th>Last Login</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {loading && <tr><td colSpan={6} className="text-center text-slate-500 py-8">Loading…</td></tr>}
              {!loading && users.length === 0 && <tr><td colSpan={6} className="text-center text-slate-500 py-8">No team members yet.</td></tr>}
              {!loading && users.map((u) => (
                <tr key={u.id} data-testid={`team-row-${u.id}`}>
                  <td>
                    <div className="flex items-center gap-2">
                      <div className="w-8 h-8 rounded-full flex items-center justify-center text-white font-medium text-xs"
                           style={{ background: "var(--fr-primary)" }}>
                        {(u.name || "?")[0].toUpperCase()}
                      </div>
                      <span className="font-medium">{u.name}</span>
                    </div>
                  </td>
                  <td className="text-slate-600">{u.email}</td>
                  <td><span className="fr-chip fr-chip-neutral">{u.role}</span></td>
                  <td>
                    {u.is_active
                      ? <span className="fr-chip fr-chip-success">Active</span>
                      : <span className="fr-chip fr-chip-danger">Disabled</span>}
                  </td>
                  <td className="text-slate-600 text-sm">{u.last_login ? fmtDate(u.last_login) : "Never"}</td>
                  <td className="text-right">
                    {auth.user?.id !== u.id && (
                      <button onClick={() => toggle(u.id)}
                              data-testid={`toggle-${u.id}`}
                              className="fr-btn-ghost text-xs">
                        <Power size={12} /> {u.is_active ? "Disable" : "Enable"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {showAdd && <InviteModal onClose={() => setShowAdd(false)} onDone={() => { setShowAdd(false); load(); }} />}
    </AppShell>
  );
}

function InviteModal({ onClose, onDone }) {
  const [form, setForm] = useState({ name: "", email: "", password: "", role: "viewer" });
  const [err, setErr]   = useState("");
  const [loading, setLoading] = useState(false);

  const submit = async (e) => {
    e.preventDefault();
    setErr(""); setLoading(true);
    try {
      await api.post("/auth/users", form);
      onDone();
    } catch (e) {
      setErr(e?.response?.data?.detail || "Failed to invite");
    } finally { setLoading(false); }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4"
         style={{ background: "rgba(15,23,42,0.5)" }}>
      <div className="fr-card bg-white w-full max-w-md p-6 fr-fade-in" data-testid="invite-modal">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-xl font-semibold tracking-tight">Invite team member</h2>
          <button onClick={onClose} className="text-slate-400 hover:text-slate-700"><X size={18} /></button>
        </div>
        <form onSubmit={submit} className="space-y-3">
          <div>
            <label className="text-xs uppercase tracking-widest text-slate-500">Full name</label>
            <input required className="fr-input mt-1" value={form.name} onChange={e=>setForm({...form, name:e.target.value})} />
          </div>
          <div>
            <label className="text-xs uppercase tracking-widest text-slate-500">Email</label>
            <input required type="email" className="fr-input mt-1" value={form.email} onChange={e=>setForm({...form, email:e.target.value})} />
          </div>
          <div>
            <label className="text-xs uppercase tracking-widest text-slate-500">Temporary password</label>
            <input required minLength={8} className="fr-input mt-1" value={form.password} onChange={e=>setForm({...form, password:e.target.value})} />
          </div>
          <div>
            <label className="text-xs uppercase tracking-widest text-slate-500">Role</label>
            <select className="fr-input mt-1" value={form.role} onChange={e=>setForm({...form, role:e.target.value})}>
              <option value="viewer">Viewer — read-only</option>
              <option value="user">User — can run reconciliations</option>
              <option value="company_admin">Admin — full access</option>
            </select>
          </div>
          {err && <div className="text-sm text-red-600">{err}</div>}
          <button type="submit" disabled={loading} data-testid="invite-submit" className="fr-btn-primary w-full justify-center">
            {loading ? "Inviting…" : "Send invite"}
          </button>
        </form>
      </div>
    </div>
  );
}
