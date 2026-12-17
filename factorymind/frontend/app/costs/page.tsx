"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { Badge, HealthBar, rowProps } from "@/components/ui";
import { api, inr } from "@/lib/api";

type Item = {
  asset_id: string; name: string; criticality: string; health: number; rul_days: number | null; failure_mode: string; component: string;
  procedure: string; p_fail_horizon: number; p_fail_7d: number; preventive_cost: number; residual_risk_cost: number;
  preventive_breakdown: Record<string, number>; breakdown_cost: number; breakdown_breakdown: Record<string, number>;
  expected_breakdown_cost: number; net_benefit: number; roi: number | null; labour_hours: number; urgent: boolean; action: string;
  part_actions: string[]; priority_rank: number; scheduled: boolean; deferred_reason?: string; downtime_cost_per_hour: number;
};
type Opt = { horizon_days: number; labour_budget_hours: number; labour_hours_used: number; items: Item[]; assumptions: Record<string, unknown>;
  summary: { expected_cost_do_nothing: number; expected_cost_with_plan: number; expected_savings: number; jobs_scheduled: number; parts_to_order: string[] } };

function CostBars({ pm, risk, exp, max }: { pm: number; risk: number; exp: number; max: number }) {
  const w = (v: number) => `${Math.max(0.5, (v / max) * 100)}%`;
  return (
    <div style={{ minWidth: 220 }}>
      <div className="row" style={{ gap: 6 }}><div className="bar" style={{ flex: 1 }}><div style={{ width: w(pm), background: "#3fb950" }} /></div><span className="mono" style={{ width: 90 }}>{inr(pm)}</span></div>
      {risk > 0 && <div className="row" style={{ gap: 6, marginTop: 3 }}><div className="bar" style={{ flex: 1 }}><div style={{ width: w(risk), background: "#d29922" }} /></div><span className="mono" style={{ width: 90 }}>{inr(risk)}</span></div>}
      <div className="row" style={{ gap: 6, marginTop: 3 }}><div className="bar" style={{ flex: 1 }}><div style={{ width: w(exp), background: "#f85149" }} /></div><span className="mono" style={{ width: 90 }}>{inr(exp)}</span></div>
    </div>
  );
}

export default function CostsPage() {
  const [horizon, setHorizon] = useState(30);
  const [labour, setLabour] = useState(40);
  const [o, setO] = useState<Opt | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  const load = useCallback(() => {
    api.get<Opt>(`/api/costs/optimize?horizon_days=${horizon}&labour_hours=${labour}`).then(setO);
  }, [horizon, labour]);
  useEffect(load, [load]);

  async function setDowntime(id: string, v: number) {
    await api.put(`/api/costs/profile/${id}`, { downtime_cost_per_hour: v });
    load();
  }

  if (!o) return <p className="muted">Optimising…</p>;
  const max = Math.max(...o.items.map((i) => Math.max(i.preventive_cost, i.expected_breakdown_cost, i.residual_risk_cost)), 1);

  return (
    <>
      <h1>Maintenance cost optimisation</h1>
      <p className="sub">Preventive maintenance now vs. the expected cost of a breakdown - using predicted RUL, the likely failure mode from the knowledge graph, spare-part stock and lead times</p>

      <div className="card row wrap" style={{ gap: 24 }}>
        <label>Planning horizon: <b>{horizon} days</b><br /><input type="range" min={7} max={90} value={horizon} onChange={(e) => setHorizon(Number(e.target.value))} /></label>
        <label>Technician hours available: <b>{labour} h</b><br /><input type="range" min={4} max={120} step={2} value={labour} onChange={(e) => setLabour(Number(e.target.value))} /></label>
        <div className="legend"><span><i style={{ background: "#3fb950" }} />preventive cost (do it now)</span><span><i style={{ background: "#d29922" }} />risk while waiting for parts</span><span><i style={{ background: "#f85149" }} />expected breakdown cost (do nothing)</span></div>
      </div>

      <div className="grid g4 mt">
        <div className="card kpi"><div className="label">Expected cost - do nothing</div><div className="value" style={{ color: "var(--crit)" }}>{inr(o.summary.expected_cost_do_nothing)}</div></div>
        <div className="card kpi"><div className="label">Expected cost - with plan</div><div className="value">{inr(o.summary.expected_cost_with_plan)}</div></div>
        <div className="card kpi"><div className="label">Expected savings</div><div className="value" style={{ color: "var(--ok)" }}>{inr(o.summary.expected_savings)}</div></div>
        <div className="card kpi"><div className="label">Jobs scheduled</div><div className="value">{o.summary.jobs_scheduled}</div><div className="muted">{o.labour_hours_used} of {o.labour_budget_hours} technician-hours</div></div>
      </div>

      {o.summary.parts_to_order.length > 0 && (
        <div className="banner warn mt">⚠ <b>Spare parts:</b> {o.summary.parts_to_order.join(" · ")}</div>
      )}

      <div className="card mt">
        <table>
          <thead><tr><th>#</th><th>Asset</th><th>Health / RUL</th><th>Likely failure mode</th><th>P(fail) in {horizon} d</th><th>Cost comparison</th><th>Net benefit</th><th>Recommendation</th></tr></thead>
          <tbody>
            {o.items.map((i) => (
              <Fragment key={i.asset_id}>
                <tr {...rowProps(() => setOpen(open === i.asset_id ? null : i.asset_id))}>
                  <td><button type="button" className="small ghost" aria-expanded={open === i.asset_id} aria-label={`${i.priority_rank}: details for ${i.asset_id}`} onClick={(e) => { e.stopPropagation(); setOpen(open === i.asset_id ? null : i.asset_id); }}>{i.priority_rank}</button></td>
                  <td><b>{i.asset_id}</b><div className="muted">{i.name}</div><Badge v={i.criticality} /></td>
                  <td><HealthBar value={i.health} /><div className="muted">{i.rul_days === null ? "no trend" : `RUL ${i.rul_days} d`}</div></td>
                  <td>{i.failure_mode}<div className="muted">{i.component}</div></td>
                  <td><b>{(i.p_fail_horizon * 100).toFixed(0)}%</b><div className="muted">7 d: {(i.p_fail_7d * 100).toFixed(0)}%</div></td>
                  <td><CostBars pm={i.preventive_cost} risk={i.residual_risk_cost} exp={i.expected_breakdown_cost} max={max} /></td>
                  <td style={{ color: i.net_benefit > 0 ? "var(--ok)" : "var(--muted)", fontWeight: 600 }}>{inr(i.net_benefit)}{i.roi !== null && i.net_benefit > 0 && <div className="muted">ROI {i.roi}×</div>}</td>
                  <td>{i.urgent ? <Badge v="urgent" label="urgent" /> : i.scheduled ? <Badge v="open" label="scheduled" /> : <Badge v="none" label={i.deferred_reason ?? "no action"} />}
                    <div style={{ marginTop: 4 }}>{i.action}</div></td>
                </tr>
                {open === i.asset_id && (
                  <tr><td colSpan={8}>
                    <div className="grid g3">
                      <div><h3>Preventive (planned)</h3><div className="kv">{Object.entries(i.preventive_breakdown).map(([k, v]) => <Fragment key={k}><span className="k">{k.replace(/_/g, " ")}</span><span>{inr(v)}</span></Fragment>)}
                        <span className="k">risk while waiting for parts</span><span>{inr(i.residual_risk_cost)}</span></div>
                        <div className="muted mt">{i.procedure} · {i.labour_hours} technician-hours</div></div>
                      <div><h3>Breakdown (unplanned)</h3><div className="kv">{Object.entries(i.breakdown_breakdown).map(([k, v]) => <Fragment key={k}><span className="k">{k}</span><span>{inr(v)}</span></Fragment>)}</div>
                        <div className="muted mt">Total if it fails: {inr(i.breakdown_cost)} · × P(fail) = {inr(i.expected_breakdown_cost)}</div></div>
                      <div><h3>Assumptions for {i.asset_id}</h3>
                        <label>Downtime cost per hour (₹)<br /><input type="number" defaultValue={i.downtime_cost_per_hour} onBlur={(e) => setDowntime(i.asset_id, Number(e.target.value))} /></label>
                        {i.part_actions.map((p) => <div key={p} className="x" style={{ color: "var(--warn)", marginTop: 6 }}>{p}</div>)}</div>
                    </div>
                  </td></tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted mono mt">Model: {Object.entries(o.assumptions).filter(([k]) => k !== "source").map(([k, v]) => `${k}=${v}`).join(" · ")}</p>
    </>
  );
}
