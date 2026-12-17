"use client";

import { Reading } from "@/lib/api";

export function Badge({ v, label }: { v: string; label?: string }) {
  return <span className={`badge b-${v}`}>{(label ?? v).replace(/_/g, " ")}</span>;
}

export function HealthBar({ value }: { value: number }) {
  const color = value >= 80 ? "var(--ok)" : value >= 60 ? "var(--warn)" : "var(--crit)";
  return (
    <div className="row">
      <div className="health">
        <div style={{ width: `${Math.max(2, value)}%`, background: color }} />
      </div>
      <span className="muted">{value.toFixed(0)}</span>
    </div>
  );
}

/** Dependency-free SVG line chart with optional warning/critical limit lines. */
export function LineChart({
  data,
  field,
  label,
  unit,
  limits,
  height = 160,
}: {
  data: Reading[];
  field: keyof Reading;
  label: string;
  unit: string;
  limits?: [number, number];
  height?: number;
}) {
  const W = 600, H = height, P = 28;
  const ys = data.map((d) => Number(d[field]));
  if (!ys.length || ys.every((y) => y === 0)) return null;
  const maxY = Math.max(...ys, ...(limits ?? [])) * 1.08;
  const minY = Math.min(...ys) * 0.92;
  const x = (i: number) => P + (i / Math.max(1, ys.length - 1)) * (W - P - 6);
  const y = (v: number) => H - P + 6 - ((v - minY) / (maxY - minY || 1)) * (H - P - 4);
  const path = ys.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const last = ys[ys.length - 1];
  const color = limits && last >= limits[1] ? "var(--crit)" : limits && last >= limits[0] ? "var(--warn)" : "var(--info)";

  return (
    <div className="card">
      <div className="row between">
        <h3>{label}</h3>
        <span style={{ color, fontWeight: 700 }}>
          {last.toFixed(2)} {unit}
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img" aria-label={`${label} trend`}>
        {limits && (
          <>
            <line x1={P} x2={W} y1={y(limits[0])} y2={y(limits[0])} stroke="var(--warn)" strokeDasharray="4 4" />
            <text x={W - 4} y={y(limits[0]) - 4} fill="var(--warn)" fontSize="10" textAnchor="end">alarm {limits[0]}</text>
            <line x1={P} x2={W} y1={y(limits[1])} y2={y(limits[1])} stroke="var(--crit)" strokeDasharray="4 4" />
            <text x={W - 4} y={y(limits[1]) - 4} fill="var(--crit)" fontSize="10" textAnchor="end">trip {limits[1]}</text>
          </>
        )}
        <text x={2} y={y(maxY / 1.08) + 4} fill="var(--muted)" fontSize="10">{(maxY / 1.08).toFixed(1)}</text>
        <text x={2} y={H - P + 10} fill="var(--muted)" fontSize="10">{(minY / 0.92).toFixed(1)}</text>
        <path d={path} fill="none" stroke={color} strokeWidth="1.8" />
      </svg>
      <div className="row between muted" style={{ fontSize: 11 }}>
        <span>{new Date(data[0].ts).toLocaleString()}</span>
        <span>{new Date(data[data.length - 1].ts).toLocaleString()}</span>
      </div>
    </div>
  );
}

/** Mouse convenience for a whole clickable row. Keyboard and screen-reader users get a real link or button in the
 *  row's first cell, so the table keeps its semantics (a row with role="button" would hide its cells). */
export function rowProps(onActivate: () => void) {
  return { className: "click", onClick: onActivate };
}

/** Small SVG multi-series line chart for arbitrary numeric series (spectra, forecasts). */
export function SeriesChart({
  x, series, height = 200, xLabel, yLabel, markers = [], threshold,
}: {
  x: number[];
  series: { name: string; y: number[]; color: string; dashed?: boolean }[];
  height?: number;
  xLabel?: string;
  yLabel?: string;
  markers?: { x: number; label: string }[];
  threshold?: { y: number; label: string };
}) {
  const W = 640, H = height, PL = 40, PB = 26;
  const all = series.flatMap((s) => s.y).concat(threshold ? [threshold.y] : []);
  if (!x.length || !all.length) return null;
  const minX = Math.min(...x), maxX = Math.max(...x);
  const minY = Math.min(...all), maxY = Math.max(...all);
  const sx = (v: number) => PL + ((v - minX) / (maxX - minX || 1)) * (W - PL - 8);
  const sy = (v: number) => H - PB - ((v - minY) / (maxY - minY || 1)) * (H - PB - 8);
  return (
    <figure style={{ margin: 0 }}>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} role="img" aria-label={`${yLabel || ""} vs ${xLabel || ""}: ${series.map((s) => s.name).join(", ")}`}>
        {threshold && (
          <>
            <line x1={PL} x2={W} y1={sy(threshold.y)} y2={sy(threshold.y)} stroke="var(--crit)" strokeDasharray="4 4" />
            <text x={W - 4} y={sy(threshold.y) - 4} fill="var(--crit)" fontSize="10" textAnchor="end">{threshold.label}</text>
          </>
        )}
        {markers.filter((m) => m.x >= minX && m.x <= maxX).map((m) => (
          <g key={m.label}>
            <line x1={sx(m.x)} x2={sx(m.x)} y1={8} y2={H - PB} stroke="var(--accent)" strokeDasharray="2 3" />
            <text x={sx(m.x) + 3} y={16} fill="var(--accent)" fontSize="10">{m.label}</text>
          </g>
        ))}
        {series.map((s) => (
          <path key={s.name} fill="none" stroke={s.color} strokeWidth="1.6" strokeDasharray={s.dashed ? "5 4" : undefined}
            d={s.y.map((v, i) => `${i ? "L" : "M"}${sx(x[i]).toFixed(1)},${sy(v).toFixed(1)}`).join(" ")} />
        ))}
        <text x={4} y={14} fill="var(--muted)" fontSize="10">{maxY.toFixed(1)}</text>
        <text x={4} y={H - PB} fill="var(--muted)" fontSize="10">{minY.toFixed(1)}</text>
        <text x={PL} y={H - 6} fill="var(--muted)" fontSize="10">{minX.toFixed(0)}</text>
        <text x={W - 4} y={H - 6} fill="var(--muted)" fontSize="10" textAnchor="end">{maxX.toFixed(0)} {xLabel}</text>
      </svg>
      <figcaption className="legend">
        {series.map((s) => (
          <span key={s.name}><i style={{ background: s.color }} />{s.name}</span>
        ))}
        {yLabel && <span>y: {yLabel}</span>}
      </figcaption>
    </figure>
  );
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return <p className="error" role="alert">{error instanceof Error ? error.message : String(error)}</p>;
}
