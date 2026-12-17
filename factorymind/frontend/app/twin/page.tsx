"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import dynamic from "next/dynamic";
import { Suspense, useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui";
import WhatIf from "@/components/WhatIf";

const Twin3D = dynamic(() => import("@/components/Twin3D"), { ssr: false, loading: () => <div className="twin3d center muted">Loading 3D…</div> });
import { api, healthColor, prettyType } from "@/lib/api";

type PlantMachine = { id: string; name: string; asset_type: string; status: string; criticality: string; health: number;
  rul_days: number | null; forecast: number[]; x: number; y: number; open_alerts: number };
type Plant = { layout: { width: number; height: number; zones: { name: string; x: number; y: number; w: number; h: number }[] };
  machines: PlantMachine[]; forecast_days: number };
type Comp = { id: string; name: string; layout: number[]; health: number | null; instrumented: boolean; sensors: string[]; top_risk: string | null; likelihood_share: number };
type Sig = { signal: string; label: string; value: number | null; avg_6h: number; baseline: number; limits: [number, number] | null; deviation: number; status: string; message: string };
type MachineTwin = {
  asset: { id: string; name: string; asset_type: string; manufacturer: string; model: string; location: string; status: string; criticality: string };
  as_of: string | null; models: { anomaly: string; rul: string }; health: number; rul_days: number | null; predicted_failure_date: string | null;
  signals: Sig[]; components: Comp[];
  degradation: { history: number[]; forecast: number[]; band: number[]; trend_crosses_threshold_in_days: number | null; failure_threshold: number };
  likely_failure_modes: { name: string; component: string; likelihood: number }[]; open_alerts: number; open_work_orders: number;
};

function PlantView({ plant, day, selected, onSelect }: { plant: Plant; day: number; selected: string; onSelect: (id: string) => void }) {
  const { width, height, zones } = plant.layout;
  return (
    <svg viewBox={`0 0 ${width} ${height}`} width="100%" role="group" aria-label="Plant floor digital twin - select a machine">
      {zones.map((z) => (
        <g key={z.name}>
          <rect x={z.x} y={z.y} width={z.w} height={z.h} rx={10} fill="#151c24" stroke="#2a3642" />
          <text x={z.x + 12} y={z.y + 22} fill="#8b9bab" fontSize={13}>{z.name}</text>
        </g>
      ))}
      {plant.machines.map((m) => {
        const h = m.forecast[Math.min(day, m.forecast.length - 1)] ?? m.health;
        const sel = m.id === selected;
        return (
          <g key={m.id} transform={`translate(${m.x},${m.y})`} style={{ cursor: "pointer" }} onClick={() => onSelect(m.id)}
            tabIndex={0} role="button" aria-pressed={sel}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(m.id); } }}>
            {h < 60 && <circle r={46} fill={healthColor(h)} opacity={0.15}><animate attributeName="r" values="38;50;38" dur="2s" repeatCount="indefinite" /></circle>}
            <circle r={42} fill="#0f1419" stroke={healthColor(h)} strokeWidth={sel ? 6 : 4} />
            <text textAnchor="middle" y={-2} fill="#e6edf3" fontSize={12} fontWeight={700}>{m.id}</text>
            <text textAnchor="middle" y={15} fill={healthColor(h)} fontSize={13}>{h.toFixed(0)}%</text>
            <text textAnchor="middle" y={62} fill="#8b9bab" fontSize={11}>{m.name.length > 24 ? m.name.slice(0, 23) + "…" : m.name}</text>
            {m.open_alerts > 0 && day === 0 && (
              <g transform="translate(26,-28)"><circle r={10} fill="#f85149" /><text textAnchor="middle" y={4} fontSize={11} fill="#fff">{m.open_alerts}</text></g>
            )}
          </g>
        );
      })}
    </svg>
  );
}

function Schematic({ t }: { t: MachineTwin }) {
  const sensorSig = (s: string) => t.signals.find((x) => x.signal === s);
  return (
    <svg viewBox="0 0 600 230" width="100%" role="img" aria-label="Machine schematic">
      <line x1={0} y1={110} x2={600} y2={110} stroke="#2a3642" strokeWidth={6} />
      {t.components.map((c) => {
        const [x, y, w, h] = c.layout.length === 4 ? c.layout : [0, 0, 0, 0];
        const color = healthColor(c.health);
        return (
          <g key={c.id}>
            <rect x={x} y={y} width={w} height={h} rx={8} fill={c.instrumented ? color + "33" : "#1e2731"} stroke={c.instrumented ? color : "#3a4654"}
              strokeWidth={2} strokeDasharray={c.instrumented ? undefined : "4 3"}>
              <title>{`${c.name}\nHealth: ${c.health ?? "not instrumented"}${c.top_risk ? `\nTop risk: ${c.top_risk}` : ""}`}</title>
            </rect>
            <text x={x + w / 2} y={y + h / 2 - 2} textAnchor="middle" fontSize={10.5} fill="#e6edf3">
              {c.name.split(" ").slice(0, 2).join(" ")}
            </text>
            <text x={x + w / 2} y={y + h / 2 + 13} textAnchor="middle" fontSize={11} fill={color} fontWeight={700}>
              {c.health === null ? "–" : `${c.health.toFixed(0)}%`}
            </text>
            {c.sensors.map((s, i) => {
              const sig = sensorSig(s);
              if (!sig) return null;
              const col = sig.status === "critical" ? "#f85149" : sig.status === "warning" ? "#d29922" : "#58a6ff";
              return (
                <g key={s} transform={`translate(${x + w / 2 + (i - (c.sensors.length - 1) / 2) * 62},${y - 18 - (i % 2) * 0})`}>
                  <line x1={0} y1={6} x2={0} y2={18} stroke={col} />
                  <rect x={-30} y={-12} width={60} height={18} rx={4} fill="#0f1419" stroke={col} />
                  <text textAnchor="middle" y={1} fontSize={10} fill={col}>{sig.avg_6h} {s === "vibration_mm_s" ? "mm/s" : s === "temperature_c" ? "°C" : s === "current_a" ? "A" : s === "pressure_bar" ? "bar" : "rpm"}</text>
                </g>
              );
            })}
          </g>
        );
      })}
    </svg>
  );
}

function Degradation({ d, rul }: { d: MachineTwin["degradation"]; rul: number | null }) {
  const W = 600, H = 200, P = 30;
  const n = d.history.length, total = n + d.forecast.length - 1;
  const x = (i: number) => P + (i / total) * (W - P - 10);
  const y = (v: number) => H - P - (v / 100) * (H - P - 10);
  const hist = d.history.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join(" ");
  const fc = d.forecast.map((v, i) => `${i ? "L" : "M"}${x(n - 1 + i)},${y(v)}`).join(" ");
  const bandUp = d.forecast.map((v, i) => `${x(n - 1 + i)},${y(Math.min(100, v + d.band[i]))}`);
  const bandDn = d.forecast.map((v, i) => `${x(n - 1 + i)},${y(Math.max(0, v - d.band[i]))}`).reverse();
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Health history and forecast">
      {[0, 40, 60, 80, 100].map((v) => (
        <g key={v}><line x1={P} x2={W} y1={y(v)} y2={y(v)} stroke="#2a3642" strokeDasharray={v === d.failure_threshold ? "5 4" : "2 4"} />
          <text x={4} y={y(v) + 4} fontSize={10} fill="#8b9bab">{v}</text></g>
      ))}
      <text x={W - 4} y={y(d.failure_threshold) - 4} fontSize={10} fill="#f85149" textAnchor="end">failure threshold</text>
      <polygon points={[...bandUp, ...bandDn].join(" ")} fill="#f5a52422" />
      <path d={hist} fill="none" stroke="#58a6ff" strokeWidth={2} />
      <path d={fc} fill="none" stroke="#f5a524" strokeWidth={2} strokeDasharray="6 4" />
      <line x1={x(n - 1)} x2={x(n - 1)} y1={10} y2={H - P} stroke="#8b9bab" strokeDasharray="2 3" />
      <text x={x(n - 1) + 4} y={20} fontSize={10} fill="#8b9bab">now</text>
      {rul !== null && rul <= d.forecast.length - 1 && (
        <g><line x1={x(n - 1 + rul)} x2={x(n - 1 + rul)} y1={10} y2={H - P} stroke="#f85149" strokeWidth={2} />
          <text x={x(n - 1 + rul) + 4} y={34} fontSize={11} fill="#f85149">predicted failure ({rul} d)</text></g>
      )}
      <text x={P} y={H - 8} fontSize={10} fill="#8b9bab">-{n - 1} d</text>
      <text x={W - 10} y={H - 8} fontSize={10} fill="#8b9bab" textAnchor="end">+{d.forecast.length - 1} d</text>
    </svg>
  );
}

function Twin() {
  const params = useSearchParams();
  const [plant, setPlant] = useState<Plant | null>(null);
  const [day, setDay] = useState(0);
  const [sel, setSel] = useState(params.get("asset") ?? "PUMP-101");
  const [t, setT] = useState<MachineTwin | null>(null);
  const [err, setErr] = useState("");
  const [view, setView] = useState<"2d" | "3d">("2d");
  const select = useCallback((id: string) => setSel(id), []);

  useEffect(() => {
    const load = () => api.get<Plant>("/api/twin").then(setPlant).catch((e) => setErr(String(e)));
    load();
    const i = setInterval(load, 20000);
    return () => clearInterval(i);
  }, []);
  useEffect(() => { api.get<MachineTwin>(`/api/twin/${sel}`).then(setT).catch(() => setT(null)); }, [sel]);

  if (err) return <p className="error">{err}</p>;
  return (
    <>
      <h1>Digital twin</h1>
      <p className="sub">Live virtual plant: machine health from sensors, component health from the knowledge graph, and predicted degradation</p>

      <div className="card">
        <div className="row between wrap">
          <div className="row">
            <b>Forecast:</b>
            <input type="range" min={0} max={plant?.forecast_days ?? 30} value={day} onChange={(e) => setDay(Number(e.target.value))} style={{ width: 260 }} aria-label="Forecast day" />
            <span>{day === 0 ? "now" : `+${day} days (no maintenance)`}</span>
          </div>
          <div className="toggle" role="group" aria-label="View">
            <button aria-pressed={view === "2d"} onClick={() => setView("2d")}>2D plan</button>
            <button aria-pressed={view === "3d"} onClick={() => setView("3d")}>3D</button>
          </div>
          <div className="legend">
            <span><i style={{ background: "#3fb950" }} />≥80</span><span><i style={{ background: "#d29922" }} />60-80</span>
            <span><i style={{ background: "#f0883e" }} />40-60</span><span><i style={{ background: "#f85149" }} />&lt;40 failure zone</span>
          </div>
        </div>
        {plant && view === "2d" && <PlantView plant={plant} day={day} selected={sel} onSelect={select} />}
        {plant && view === "3d" && <Twin3D layout={plant.layout} machines={plant.machines} day={day} selected={sel} onSelect={select} />}
      </div>

      {t && (
        <>
          <div className="row between mt">
            <div>
              <h2 style={{ margin: 0 }}>{t.asset.id} · {t.asset.name}</h2>
              <span className="muted">{prettyType(t.asset.asset_type)} · {t.asset.manufacturer} {t.asset.model} · as of {t.as_of ? new Date(t.as_of).toLocaleString() : "–"} · models {t.models.anomaly || "cold-start"}, {t.models.rul}</span>
            </div>
            <div className="row">
              <Link href={`/troubleshoot?asset=${t.asset.id}`}><button>Troubleshoot</button></Link>
              <Link href={`/assistant?asset=${t.asset.id}`}><button className="primary">Ask AI</button></Link>
            </div>
          </div>
          <div className="grid g4 mt">
            <div className="card kpi"><div className="label">Health</div><div className="value" style={{ color: healthColor(t.health) }}>{t.health.toFixed(0)}</div></div>
            <div className="card kpi"><div className="label">Remaining useful life</div><div className="value">{t.rul_days === null ? "stable" : `${t.rul_days} d`}</div>
              <div className="muted">{t.predicted_failure_date ? `predicted failure ≈ ${t.predicted_failure_date}` : "no degradation trend"}</div></div>
            <div className="card kpi"><div className="label">Status</div><div className="value"><Badge v={t.asset.status} /></div><div className="muted">{t.open_alerts} open alerts · {t.open_work_orders} open WOs</div></div>
            <div className="card kpi"><div className="label">Most likely failure mode</div>
              <div style={{ marginTop: 8 }}>{t.likely_failure_modes[0] ? <><b>{t.likely_failure_modes[0].name}</b><div className="muted">{t.likely_failure_modes[0].component} · {(t.likely_failure_modes[0].likelihood * 100).toFixed(0)}%</div></> : <span className="muted">none - no abnormal symptoms</span>}</div></div>
          </div>
          <div className="card mt"><h3>Machine schematic - component health</h3>
            <div style={{ maxWidth: 780, margin: "0 auto" }}><Schematic t={t} /></div>
            <div className="legend"><span>Dashed = component not observable by current sensors</span><span>Badges = live sensor (6 h average)</span><span>Hover a component for details</span></div></div>
          <div className="grid g2 mt">
            <div className="card"><h3>Degradation: history & 30-day forecast</h3><Degradation d={t.degradation} rul={t.rul_days} />
              <div className="legend"><span><i style={{ background: "#58a6ff" }} />measured daily health</span><span><i style={{ background: "#f5a524" }} />forecast ± uncertainty</span></div></div>
            <div className="card">
              <h3>Sensors vs baseline</h3>
              <table><thead><tr><th>Signal</th><th>Now (6 h)</th><th>Baseline</th><th>Limits</th><th>Status</th></tr></thead>
                <tbody>{t.signals.map((s) => (
                  <tr key={s.signal}><td>{s.label}</td><td><b>{s.avg_6h}</b></td><td className="muted">{s.baseline}</td>
                    <td className="muted">{s.limits ? `${s.limits[0]} / ${s.limits[1]}` : "–"}</td>
                    <td><Badge v={s.status === "ok" ? "running" : s.status} label={s.status} /></td></tr>))}</tbody></table>
            </div>
          </div>
          <WhatIf assetId={t.asset.id} />
          <div className="grid g2 mt">
            <div className="card">
              <h3>Components</h3>
              <table><thead><tr><th>Component</th><th>Health</th><th>Top risk</th></tr></thead>
                <tbody>{t.components.map((c) => (
                  <tr key={c.id}><td>{c.name}<div className="muted">{c.sensors.join(", ")}</div></td>
                    <td style={{ color: healthColor(c.health) }}>{c.health === null ? <span className="muted">not instrumented</span> : `${c.health.toFixed(0)}%`}</td>
                    <td className="muted">{c.top_risk ?? "–"}</td></tr>))}</tbody></table>
            </div>
            <div className="card">
              <h3>Likely failure modes (knowledge graph)</h3>
              {t.likely_failure_modes.length === 0 && <p className="muted">No abnormal symptoms - nothing to rank.</p>}
              {t.likely_failure_modes.map((f) => (
                <div key={f.name} className="src">
                  <div className="row between"><b>{f.name}</b><span>{(f.likelihood * 100).toFixed(0)}%</span></div>
                  <div className="bar" style={{ margin: "6px 0" }}><div style={{ width: `${f.likelihood * 100}%` }} /></div>
                  <div className="s">{f.component}</div>
                </div>
              ))}
              <Link href={`/graph`} className="muted">Explore the reasoning in the knowledge graph →</Link>
            </div>
          </div>
        </>
      )}
    </>
  );
}

export default function TwinPage() {
  return <Suspense><Twin /></Suspense>;
}
