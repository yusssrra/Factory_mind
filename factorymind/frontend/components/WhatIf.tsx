"use client";

import { useEffect, useState } from "react";
import { ErrorNote, SeriesChart } from "@/components/ui";
import { api } from "@/lib/api";

type Side = { health: number; rate_per_day: number; days_to_threshold: number | null; date: string | null; series: number[] };
type Result = { factors: Record<string, number>; rate_multiplier: number; failure_threshold: number; horizon_days: number;
  baseline: Side; scenario: Side; assumptions: string; rul_model: string };

/** Operating scenarios on the machine twin: load, ambient temperature, duty and "maintain today". */
export default function WhatIf({ assetId }: { assetId: string }) {
  const [p, setP] = useState({ load_pct: 100, ambient_delta_c: 0, hours_per_day: 24, maintenance_now: false });
  const [r, setR] = useState<Result | null>(null);
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => {
    const id = setTimeout(() => api.post<Result>(`/api/twin/${assetId}/what-if`, p).then((x) => { setR(x); setErr(null); }).catch(setErr), 250);
    return () => clearTimeout(id);
  }, [assetId, p]);
  const days = r ? Array.from({ length: r.horizon_days + 1 }, (_, i) => i) : [];
  const fmt = (s: Side) => (s.days_to_threshold === null ? "no failure trend" : `${s.days_to_threshold} d (${s.date})`);
  return (
    <div className="card mt">
      <h3>What-if: operating scenario</h3>
      <div className="form-grid">
        <label className="field"><span>Load: {p.load_pct}% of normal</span>
          <input type="range" min={50} max={130} step={5} value={p.load_pct} onChange={(e) => setP({ ...p, load_pct: Number(e.target.value) })} /></label>
        <label className="field"><span>Ambient change: {p.ambient_delta_c > 0 ? "+" : ""}{p.ambient_delta_c} °C</span>
          <input type="range" min={-10} max={25} value={p.ambient_delta_c} onChange={(e) => setP({ ...p, ambient_delta_c: Number(e.target.value) })} /></label>
        <label className="field"><span>Running {p.hours_per_day} h/day</span>
          <input type="range" min={4} max={24} value={p.hours_per_day} onChange={(e) => setP({ ...p, hours_per_day: Number(e.target.value) })} /></label>
        <label className="row"><input type="checkbox" checked={p.maintenance_now} onChange={(e) => setP({ ...p, maintenance_now: e.target.checked })} /> Do the maintenance today</label>
      </div>
      <ErrorNote error={err} />
      {r && (
        <>
          <div className="grid g3 mt">
            <div><div className="muted small">Wear rate</div><b>× {r.rate_multiplier}</b> <span className="muted small">(load ×{r.factors.load}, heat ×{r.factors.temperature}, duty ×{r.factors.duty})</span></div>
            <div><div className="muted small">Now → failure zone</div><b>{fmt(r.baseline)}</b></div>
            <div><div className="muted small">Scenario → failure zone</div><b>{fmt(r.scenario)}</b></div>
          </div>
          <SeriesChart x={days} xLabel="days" yLabel="health" threshold={{ y: r.failure_threshold, label: "failure zone" }}
            series={[{ name: "current operation", y: r.baseline.series, color: "#58a6ff" }, { name: "scenario", y: r.scenario.series, color: "#f5a524", dashed: true }]} />
          <p className="muted small">{r.assumptions} RUL model: {r.rul_model}.</p>
        </>
      )}
    </div>
  );
}
