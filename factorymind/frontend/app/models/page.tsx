"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui";
import { api } from "@/lib/api";
import { RoleGate } from "@/lib/auth";
import ImageDataset from "@/components/ImageDataset";

type Version = { version: number; kind: string; status: string; created_at: string; promoted_at: string | null; training_data: string; notes: string;
  metrics: Record<string, unknown>; gate: { passed?: boolean; reason?: string }; params: Record<string, unknown> };
type Models = Record<string, { description: string; production: number | null; versions: Version[] }>;
type DriftSig = { signal: string; label: string; psi: number; ks_p: number; mean_shift: number; effect_size: number; level: string };
type Monitoring = {
  drift: { summary: string; retraining_recommended: boolean; assets: { asset_id: string; has_active_fault: boolean; status: string; explained_by_fault: boolean; signals: DriftSig[] }[] };
  alert_precision: Record<string, { confirmed: number; false_alarm: number; unlabelled: number; precision: number | null }>;
  rul_live_error: Record<string, { n: number; mae_days: number }>;
  prediction_volume: Record<string, number>;
};
type Alert = { id: number; asset_id: string; severity: string; message: string; method: string; model_version: string; feedback: string };

const SIGS = ["vibration_mm_s", "temperature_c", "current_a", "pressure_bar", "rpm"];
const SHORT: Record<string, string> = { vibration_mm_s: "Vibration", temperature_c: "Temperature", current_a: "Current", pressure_bar: "Pressure", rpm: "Speed" };

function Metrics({ m }: { m: Record<string, unknown> }) {
  return <>{Object.entries(m).filter(([k]) => !["eval_assets", "holdout_samples", "eval_windows"].includes(k)).map(([k, v]) => (
    <span key={k} className="pill">{k.replace(/_/g, " ")}: <b>{typeof v === "number" && k.includes("rate") ? `${(v * 100).toFixed(0)}%` : String(v)}</b></span>))}</>;
}

export default function ModelsPage() {
  const [models, setModels] = useState<Models | null>(null);
  const [mon, setMon] = useState<Monitoring | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState("");

  const load = useCallback(() => {
    api.get<Models>("/api/models").then(setModels);
    api.get<Monitoring>("/api/models/monitoring").then(setMon);
    api.get<Alert[]>("/api/alerts").then(setAlerts);
  }, []);
  useEffect(load, [load]);

  const [jobNote, setJobNote] = useState("");
  /** Training runs as a background job: start it, then poll /api/jobs/{id} until it finishes. */
  async function runJob(name: string) {
    const job = await api.post<{ id: number; status: string }>(`/api/models/${name}/retrain`);
    for (let i = 0; i < 600; i++) {
      const j = await api.get<{ status: string; error: string; result: Record<string, unknown> }>(`/api/jobs/${job.id}`);
      setJobNote(`job #${job.id} ${j.status}…`);
      if (j.status === "done") { setJobNote(""); return j.result; }
      if (j.status === "failed") { setJobNote(""); throw new Error(j.error || "training failed"); }
      await new Promise((r) => setTimeout(r, 1500));
    }
    throw new Error("training is still running - check Admin → Background jobs");
  }

  async function act(label: string, fn: () => Promise<unknown>) {
    setBusy(label); setMsg("");
    try { const r = await fn(); setMsg(typeof r === "object" && r && "auto_cleared_alerts" in r ? `Promoted. Auto-cleared ${(r as { auto_cleared_alerts: number[] }).auto_cleared_alerts.length} alerts the new model no longer reproduces.` : "Done."); }
    catch (e) { setMsg(String(e)); }
    finally { setBusy(""); load(); }
  }

  return (
    <>
      <h1>Continuous model monitoring</h1>
      <p className="sub">Data drift, live prediction performance, versioned models and controlled (human-approved) retraining</p>

      {mon && <div className={`banner ${mon.drift.retraining_recommended ? "warn" : "ok"}`}>{mon.drift.retraining_recommended ? "⚠ " : "✓ "}{mon.drift.summary}</div>}
      {msg && <div className="banner">{msg}</div>}

      <div className="grid g2">
        {models && Object.entries(models).map(([name, m]) => (
          <div key={name} className="card">
            <div className="row between">
              <div><h2 style={{ margin: 0 }}>{name}</h2><span className="muted">{m.description}</span></div>
              <div className="row">
                <RoleGate role="manager" silent><button disabled={!!busy} onClick={() => act("retrain", () => runJob(name))}>{busy === "retrain" ? (jobNote || "Training…") : name === "bearing-fault-classifier" ? "Re-validate on CWRU" : "Retrain → staging"}</button></RoleGate>
                <button disabled={!!busy} onClick={() => act("rollback", () => api.post(`/api/models/${name}/rollback`))}>Rollback</button>
              </div>
            </div>
            {m.versions.map((v) => (
              <div key={v.version} className="src" style={v.status === "production" ? { borderColor: "#3fb95088" } : undefined}>
                <div className="row between">
                  <div className="row"><b>v{v.version}</b><span className="muted">{v.kind}</span>
                    <Badge v={v.status === "production" ? "done" : v.status === "staging" ? "open" : v.status === "rejected" ? "critical" : "none"} label={v.status} /></div>
                  {v.status === "staging" && (
                    <div className="row">
                      <button className="primary" disabled={!!busy} onClick={() => act("promote", () => api.post(`/api/models/${name}/versions/${v.version}/promote${v.gate.passed === false ? "?force=true" : ""}`))}>
                        {v.gate.passed === false ? "Force promote" : "Approve & promote"}</button>
                      <button disabled={!!busy} onClick={() => act("reject", () => api.post(`/api/models/${name}/versions/${v.version}/reject`))}>Reject</button>
                    </div>
                  )}
                </div>
                <div className="s">{new Date(v.created_at).toLocaleString()} · trained on: {v.training_data}{v.notes ? ` · ${v.notes}` : ""}</div>
                <div><Metrics m={v.metrics} /></div>
                {v.gate.reason && <div className="x" style={{ marginTop: 4, color: v.gate.passed ? "var(--ok)" : "var(--crit)" }}>Quality gate {v.gate.passed ? "passed" : "FAILED"}: {v.gate.reason}</div>}
              </div>
            ))}
          </div>
        ))}
      </div>

      <div className="card mt">
        <div className="row between">
          <h2 style={{ margin: 0 }}>Data drift (PSI vs training reference, last 72 h)</h2>
          <button disabled={!!busy} onClick={() => act("heat", () => api.post("/api/models/demo/heat-wave"))}>{busy === "heat" ? "Simulating…" : "Demo: simulate summer heat wave (+7 °C)"}</button>
        </div>
        <table className="heat mt">
          <thead><tr><th>Asset</th>{SIGS.map((s) => <th key={s} style={{ textAlign: "center" }}>{SHORT[s]}</th>)}<th>Interpretation</th></tr></thead>
          <tbody>
            {mon?.drift.assets.map((a) => (
              <tr key={a.asset_id}>
                <td style={{ textAlign: "left" }}><b>{a.asset_id}</b></td>
                {SIGS.map((s) => {
                  const d = a.signals.find((x) => x.signal === s);
                  return <td key={s} className={d ? `lv-${d.level}` : ""} title={d ? `PSI ${d.psi}, KS p=${d.ks_p}, shift ${d.mean_shift} (${d.effect_size} σ)` : "not instrumented"}>{d ? d.psi.toFixed(2) : "–"}</td>;
                })}
                <td style={{ textAlign: "left" }}>{a.explained_by_fault ? <span className="muted">fault on this machine - not a data-drift signal</span> : a.status === "significant" ? <b style={{ color: "var(--crit)" }}>data drift</b> : <span className="muted">{a.status}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="legend mt"><span>Significant = PSI ≥ 0.25 and KS p &lt; 0.01 and shift ≥ 0.5 σ</span><span>Retraining is recommended when ≥ 40% of healthy machines drift on the same signal</span></div>
      </div>

      <div className="grid g2 mt">
        <div className="card">
          <h2>Prediction performance</h2>
          <h3>Alert precision (from technician feedback)</h3>
          <table><thead><tr><th>Model</th><th>Confirmed</th><th>False alarm</th><th>Unlabelled</th><th>Precision</th></tr></thead>
            <tbody>{mon && Object.entries(mon.alert_precision).map(([k, v]) => (
              <tr key={k}><td className="mono">{k}</td><td>{v.confirmed}</td><td>{v.false_alarm}</td><td>{v.unlabelled}</td><td><b>{v.precision === null ? "–" : `${(v.precision * 100).toFixed(0)}%`}</b></td></tr>))}</tbody></table>
          <h3 className="mt">RUL error vs actual interventions</h3>
          {mon && Object.keys(mon.rul_live_error).length === 0 && <p className="muted">No closed corrective work orders yet - close one to score past RUL predictions.</p>}
          {mon && Object.entries(mon.rul_live_error).map(([k, v]) => <div key={k}><span className="mono">{k}</span>: MAE {v.mae_days} d over {v.n} predictions</div>)}
          <h3 className="mt">Predictions logged</h3>
          {mon && Object.entries(mon.prediction_volume).map(([k, v]) => <div key={k} className="muted mono">{k}: {v}</div>)}
        </div>
        <div className="card">
          <h2>Label open alerts</h2>
          <p className="muted">Ground truth for monitoring: was this a real fault?</p>
          {alerts.length === 0 && <p className="muted">No open alerts.</p>}
          {alerts.map((a) => (
            <div key={a.id} className="src">
              <div className="row between"><div className="row"><Badge v={a.severity} /><b>{a.asset_id}</b><span className="muted mono">{a.method} · {a.model_version}</span></div>
                <div className="row">
                  <button onClick={() => act("fb", () => api.post(`/api/alerts/${a.id}/feedback`, { label: "confirmed" }))}>✓ Real fault</button>
                  <button onClick={() => act("fb", () => api.post(`/api/alerts/${a.id}/feedback`, { label: "false_alarm" }))}>✕ False alarm</button>
                </div></div>
              <div className="x" style={{ marginTop: 4 }}>{a.message}{a.feedback && <b> · labelled {a.feedback.replace("_", " ")}</b>}</div>
            </div>
          ))}
        </div>
      </div>
      <ImageDataset onTrained={load} />
    </>
  );
}
