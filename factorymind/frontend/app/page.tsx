"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Badge, HealthBar, rowProps } from "@/components/ui";
import { Alert, api } from "@/lib/api";

type Dashboard = {
  assets_total: number;
  assets_by_status: Record<string, number>;
  avg_health: number;
  open_alerts: number;
  critical_alerts: number;
  open_work_orders: number;
  ai_work_orders: number;
  mttr_hours: number | null;
  total_downtime_hours: number;
  at_risk: { id: string; name: string; health: number; rul_days: number | null; status: string }[];
  knowledge: { chunks: number; sources: number };
};

type Trace = { step: string; detail: string };

export default function DashboardPage() {
  const router = useRouter();
  const [d, setD] = useState<Dashboard | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [busy, setBusy] = useState<number | null>(null);
  const [trace, setTrace] = useState<{ wo: number; steps: Trace[] } | null>(null);
  const [err, setErr] = useState("");

  const load = useCallback(() => {
    Promise.all([api.get<Dashboard>("/api/dashboard"), api.get<Alert[]>("/api/alerts")])
      .then(([dash, al]) => { setD(dash); setAlerts(al); })
      .catch((e) => setErr(String(e)));
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 15000);
    return () => clearInterval(t);
  }, [load]);

  async function diagnose(a: Alert) {
    setBusy(a.id);
    try {
      const r = await api.post<{ work_order: { id: number }; trace: Trace[] }>(`/api/alerts/${a.id}/diagnose`);
      setTrace({ wo: r.work_order.id, steps: r.trace });
      load();
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(null);
    }
  }

  if (err) return <p className="error">Could not reach the API: {err}</p>;
  if (!d) return <p className="muted">Loading plant status…</p>;

  return (
    <>
      <h1>Plant overview</h1>
      <p className="sub">Live condition monitoring, AI diagnosis and maintenance workload</p>

      <div className="grid g4">
        <div className="card kpi"><div className="label">Assets monitored</div><div className="value">{d.assets_total}</div>
          <div className="row wrap" style={{ marginTop: 6 }}>{Object.entries(d.assets_by_status).map(([k, v]) => <Badge key={k} v={k} label={`${v} ${k}`} />)}</div></div>
        <div className="card kpi"><div className="label">Avg. health index</div><div className="value">{d.avg_health}</div></div>
        <div className="card kpi"><div className="label">Open alerts</div><div className="value" style={{ color: d.critical_alerts ? "var(--crit)" : undefined }}>{d.open_alerts}</div>
          <div className="muted">{d.critical_alerts} critical</div></div>
        <div className="card kpi"><div className="label">Open work orders</div><div className="value">{d.open_work_orders}</div>
          <div className="muted">{d.ai_work_orders} drafted by AI · MTTR {d.mttr_hours ?? "–"} h</div></div>
      </div>

      <div className="grid g2 mt">
        <div className="card">
          <h2>Assets at risk</h2>
          <table>
            <thead><tr><th>Asset</th><th>Status</th><th>Health</th><th>Predicted RUL</th></tr></thead>
            <tbody>
              {d.at_risk.length === 0 && <tr><td colSpan={4} className="muted">All assets healthy</td></tr>}
              {d.at_risk.map((a) => (
                <tr key={a.id} {...rowProps(() => router.push(`/assets/${a.id}`))}>
                  <td><Link href={`/assets/${a.id}`}><b>{a.id}</b></Link><div className="muted">{a.name}</div></td>
                  <td><Badge v={a.status} /></td>
                  <td><HealthBar value={a.health} /></td>
                  <td>{a.rul_days === null ? <span className="muted">stable</span> : <b style={{ color: a.rul_days < 7 ? "var(--crit)" : "var(--warn)" }}>{a.rul_days} days</b>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card">
          <h2>Active alerts</h2>
          {alerts.length === 0 && <p className="muted">No open alerts</p>}
          {alerts.filter((a) => a.feedback !== "false_alarm").map((a) => (
            <div key={a.id} className="src">
              <div className="row between">
                <div className="row"><Badge v={a.severity} /> <b>{a.asset_id}</b></div>
                {a.work_order_id ? (
                  <Link href="/work-orders" className="muted">WO-{a.work_order_id} →</Link>
                ) : (
                  <button className="primary" disabled={busy !== null} onClick={() => diagnose(a)}>
                    {busy === a.id ? "Diagnosing…" : "Diagnose with AI"}
                  </button>
                )}
              </div>
              <div className="row between" style={{ marginTop: 6 }}>
                <div className="x">{a.message}</div>
                <div className="row" style={{ gap: 4 }}>
                  <button title="Confirmed real fault" onClick={() => api.post(`/api/alerts/${a.id}/feedback`, { label: "confirmed" }).then(load)}>✓</button>
                  <button title="False alarm" onClick={() => api.post(`/api/alerts/${a.id}/feedback`, { label: "false_alarm" }).then(load)}>✕</button>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {trace && (
        <div className="card mt">
          <div className="row between">
            <h2>Agent trace → WO-{trace.wo}</h2>
            <Link href="/work-orders"><button>Open work order</button></Link>
          </div>
          <ol className="trace">
            {trace.steps.map((s, i) => <li key={i}><b>{s.step}</b> <span className="muted">{s.detail}</span></li>)}
          </ol>
        </div>
      )}
    </>
  );
}
