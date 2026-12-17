"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { ErrorNote } from "@/components/ui";
import { api, download } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

type Row = { asset_id: string; name: string; criticality: string; failures: number; downtime_hours: number; mttr_hours: number | null;
  mtbf_hours: number | null; availability: number | null; oee: number | null; pm_compliance: number | null; open_work_orders: number };
type Report = { start: string; end: string; assets: Row[];
  totals: { downtime_hours: number; failures: number; avg_availability: number | null; pm_compliance: number | null; alert_precision: number | null;
    corrective_vs_preventive: Record<string, number> };
  trend: { month: string; downtime_hours: number; failures: number; work_orders_closed: number }[] };

const pct = (v: number | null | undefined, d = 1) => (v === null || v === undefined ? "–" : `${(v * 100).toFixed(d)}%`);

export default function ReportsPage() {
  const { t } = useI18n();
  const [start, setStart] = useState(() => { const d = new Date(); d.setFullYear(d.getFullYear() - 1); return d.toISOString().slice(0, 10); });
  const [end, setEnd] = useState(() => new Date().toISOString().slice(0, 10));
  const [r, setR] = useState<Report | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const load = useCallback(() => { api.get<Report>(`/api/reports/kpis?start=${start}&end=${end}`).then(setR).catch(setErr); }, [start, end]);
  useEffect(load, [load]);
  const maxDown = Math.max(1, ...(r?.trend.map((x) => x.downtime_hours) || [1]));

  return (
    <>
      <div className="row between wrap">
        <div>
          <h1>{t("reports")}</h1>
          <p className="sub">MTBF, MTTR, availability, OEE and PM compliance per machine. Export for management reviews and audits.</p>
        </div>
        <div className="row wrap">
          <label className="field"><span>From</span><input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
          <label className="field"><span>To</span><input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
          {(["xlsx", "pdf", "csv"] as const).map((f) => (
            <button key={f} onClick={() => download(`/api/reports/export?fmt=${f}&start=${start}&end=${end}`, `factorymind-report-${end}.${f}`).catch(setErr)}>
              {f.toUpperCase()}
            </button>
          ))}
        </div>
      </div>
      <ErrorNote error={err} />
      {r && (
        <>
          <div className="grid g4">
            <div className="card kpi"><div className="label">Downtime</div><div className="value">{r.totals.downtime_hours} h</div></div>
            <div className="card kpi"><div className="label">Failures</div><div className="value">{r.totals.failures}</div></div>
            <div className="card kpi"><div className="label">Avg availability</div><div className="value">{pct(r.totals.avg_availability, 2)}</div></div>
            <div className="card kpi"><div className="label">PM compliance</div><div className="value">{pct(r.totals.pm_compliance, 0)}</div></div>
          </div>
          <div className="grid g2 mt">
            <div className="card">
              <h2>Downtime by month</h2>
              <svg viewBox={`0 0 ${Math.max(1, r.trend.length) * 40} 140`} width="100%" height={160} role="img" aria-label="Downtime hours by month">
                {r.trend.map((x, i) => {
                  const h = (x.downtime_hours / maxDown) * 110;
                  return (
                    <g key={x.month}>
                      <rect x={i * 40 + 6} y={120 - h} width={28} height={h} fill="var(--accent)" rx={3}><title>{`${x.month}: ${x.downtime_hours} h`}</title></rect>
                      <text x={i * 40 + 20} y={135} fontSize="8" fill="var(--muted)" textAnchor="middle">{x.month.slice(2)}</text>
                    </g>
                  );
                })}
              </svg>
            </div>
            <div className="card">
              <h2>Work mix</h2>
              <div className="kv">
                {Object.entries(r.totals.corrective_vs_preventive).map(([k, v]) => <Fragment key={k}><span className="k">{k}</span><span>{v}</span></Fragment>)}
                <span className="k">Alert precision</span><span>{pct(r.totals.alert_precision, 0)}</span>
              </div>
              <p className="muted small mt">Alert precision is the share of rated alerts that technicians confirmed as real.</p>
            </div>
          </div>
          <div className="card mt table-wrap">
            <table>
              <thead><tr><th>{t("asset")}</th><th>Criticality</th><th>Failures</th><th>Downtime h</th><th>MTTR h</th><th>MTBF h</th><th>Availability</th><th>OEE</th><th>PM compl.</th><th>Open WOs</th></tr></thead>
              <tbody>
                {r.assets.map((a) => (
                  <tr key={a.asset_id}>
                    <td><b>{a.asset_id}</b><div className="muted small">{a.name}</div></td><td>{a.criticality}</td><td>{a.failures}</td>
                    <td>{a.downtime_hours}</td><td>{a.mttr_hours ?? "–"}</td><td>{a.mtbf_hours ?? "–"}</td><td>{pct(a.availability, 2)}</td>
                    <td>{pct(a.oee)}</td><td>{pct(a.pm_compliance, 0)}</td><td>{a.open_work_orders}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
