"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { Badge, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { RoleGate } from "@/lib/auth";
import { LANGS, useI18n } from "@/lib/i18n";

type U = { username: string; full_name: string; role: string; email: string; phone: string; language: string; skills: string; shift: string; active: boolean };
type Audit = { id: number; ts: string; username: string; method: string; path: string; status: number; ip: string };
type Status = { scheduler: { running: boolean; last_run: Record<string, string>; errors: Record<string, string>; tasks: { name: string; every_seconds: number }[] };
  notifications: Record<string, boolean>; cmms: { provider: string | null; url: string | null; recent: { wo: number; status: string; ok: boolean; external_id?: string; error?: string }[] } };
type Job = { id: number; kind: string; status: string; created_by: string; created_at: string; finished_at: string | null; error: string };

const EMPTY = { username: "", full_name: "", role: "technician", password: "", email: "", phone: "", language: "en", skills: "", shift: "General" };

export default function AdminPage() {
  return (
    <RoleGate role="admin">
      <Admin />
    </RoleGate>
  );
}

function Admin() {
  const { t } = useI18n();
  const [users, setUsers] = useState<U[]>([]);
  const [audit, setAudit] = useState<Audit[]>([]);
  const [status, setStatus] = useState<Status | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [form, setForm] = useState({ ...EMPTY });
  const [err, setErr] = useState<unknown>(null);
  const [auditUser, setAuditUser] = useState("");

  const load = useCallback(() => {
    api.get<U[]>("/api/users").then(setUsers).catch(setErr);
    api.get<Audit[]>(`/api/audit?limit=200${auditUser ? `&username=${auditUser}` : ""}`).then(setAudit).catch(() => {});
    api.get<Status>("/api/system/status").then(setStatus).catch(() => {});
    api.get<Job[]>("/api/jobs").then(setJobs).catch(() => {});
  }, [auditUser]);
  useEffect(load, [load]);

  async function run(fn: () => Promise<unknown>) {
    setErr(null);
    try { await fn(); } catch (e) { setErr(e); } finally { load(); }
  }

  return (
    <>
      <h1>{t("admin")}</h1>
      <p className="sub">Users and roles, audit trail of every change, background scheduler, notification and CMMS integration status.</p>
      <ErrorNote error={err} />
      <div className="card table-wrap">
        <h2>Users</h2>
        <table>
          <thead><tr><th>User</th><th>Role</th><th>Skills</th><th>Shift</th><th>{t("language")}</th><th>Active</th><th /></tr></thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.username}>
                <td><b>{u.username}</b><div className="muted small">{u.full_name} {u.email}</div></td>
                <td>
                  <select aria-label={`Role of ${u.username}`} value={u.role} onChange={(e) => run(() => api.patch(`/api/users/${u.username}`, { role: e.target.value }))}>
                    {["technician", "planner", "manager", "admin"].map((r) => <option key={r}>{r}</option>)}
                  </select>
                </td>
                <td>{u.skills}</td><td>{u.shift}</td><td>{u.language}</td>
                <td><input type="checkbox" aria-label={`${u.username} active`} checked={u.active} onChange={(e) => run(() => api.patch(`/api/users/${u.username}`, { active: e.target.checked }))} /></td>
                <td>
                  <button className="small" onClick={() => {
                    const pw = window.prompt(`New password for ${u.username} (min 8 characters)`);
                    if (pw) run(() => api.patch(`/api/users/${u.username}`, { password: pw }));
                  }}>Reset password</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <form className="mt" onSubmit={(e) => { e.preventDefault(); run(async () => { await api.post("/api/users", form); setForm({ ...EMPTY }); }); }}>
          <h3>Add user</h3>
          <div className="form-grid">
            <label className="field"><span>Username</span><input required pattern="[a-z0-9_.\-]{3,40}" value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} /></label>
            <label className="field"><span>Full name</span><input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} /></label>
            <label className="field"><span>Role</span>
              <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>{["technician", "planner", "manager", "admin"].map((r) => <option key={r}>{r}</option>)}</select>
            </label>
            <label className="field"><span>Initial password</span><input required minLength={8} type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} /></label>
            <label className="field"><span>Skills (comma separated)</span><input value={form.skills} onChange={(e) => setForm({ ...form, skills: e.target.value })} placeholder="mechanical,electrical" /></label>
            <label className="field"><span>Shift</span>
              <select value={form.shift} onChange={(e) => setForm({ ...form, shift: e.target.value })}>{["A", "B", "C", "General"].map((s) => <option key={s}>{s}</option>)}</select>
            </label>
            <label className="field"><span>{t("language")}</span>
              <select value={form.language} onChange={(e) => setForm({ ...form, language: e.target.value })}>{LANGS.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}</select>
            </label>
            <label className="field"><span>E-mail</span><input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} /></label>
            <label className="field"><span>Mobile</span><input type="tel" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} /></label>
          </div>
          <button className="primary mt" type="submit">Add user</button>
        </form>
      </div>

      {status && (
        <div className="grid g3 mt">
          <div className="card">
            <h2>Scheduler {status.scheduler.running ? <Badge v="running" label="running" /> : <Badge v="none" label="stopped" />}</h2>
            <div className="kv">
              {status.scheduler.tasks.map((tk) => (
                <Fragment key={tk.name}><span className="k">{tk.name}</span>
                  <span>every {tk.every_seconds >= 3600 ? `${tk.every_seconds / 3600} h` : `${tk.every_seconds / 60} min`}
                    {status.scheduler.last_run[tk.name] ? ` · last ${new Date(status.scheduler.last_run[tk.name]).toLocaleTimeString()}` : ""}
                    {status.scheduler.errors[tk.name] ? <span className="error"> · {status.scheduler.errors[tk.name]}</span> : null}</span></Fragment>
              ))}
            </div>
          </div>
          <div className="card">
            <h2>Notification channels</h2>
            <div className="row wrap">{Object.entries(status.notifications).map(([k, v]) => <Badge key={k} v={v ? "running" : "none"} label={k} />)}</div>
          </div>
          <div className="card">
            <h2>CMMS export</h2>
            <p>{status.cmms.provider ? `${status.cmms.provider} → ${status.cmms.url}` : <span className="muted">Not configured (CMMS_PROVIDER)</span>}</p>
            {status.cmms.recent.slice(0, 5).map((r, i) => <div key={i} className="small">WO-{r.wo} ({r.status}): {r.ok ? `ok ${r.external_id || ""}` : <span className="error">{r.error}</span>}</div>)}
          </div>
        </div>
      )}

      <div className="grid g2 mt">
        <div className="card table-wrap">
          <div className="row between"><h2>Audit trail</h2>
            <select aria-label="Filter audit by user" value={auditUser} onChange={(e) => setAuditUser(e.target.value)}>
              <option value="">All users</option>{users.map((u) => <option key={u.username}>{u.username}</option>)}
            </select>
          </div>
          <table>
            <thead><tr><th>When</th><th>User</th><th>Action</th><th>Result</th></tr></thead>
            <tbody>
              {audit.map((a) => (
                <tr key={a.id}><td className="small">{new Date(a.ts).toLocaleString()}</td><td>{a.username}</td>
                  <td className="mono">{a.method} {a.path}</td><td>{a.status}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="card table-wrap">
          <h2>Background jobs</h2>
          <table>
            <thead><tr><th>#</th><th>Kind</th><th>{t("status")}</th><th>By</th><th>Started</th></tr></thead>
            <tbody>
              {jobs.map((j) => (
                <tr key={j.id}><td>{j.id}</td><td>{j.kind}</td><td><Badge v={j.status === "done" ? "done" : j.status === "failed" ? "critical" : "in_progress"} label={j.status} />
                  {j.error && <div className="error small">{j.error}</div>}</td><td>{j.created_by}</td><td className="small">{new Date(j.created_at).toLocaleString()}</td></tr>
              ))}
              {!jobs.length && <tr><td colSpan={5} className="muted">None.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
