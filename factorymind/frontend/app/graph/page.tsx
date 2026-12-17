"use client";

import { Fragment, useEffect, useMemo, useState } from "react";
import FMEA from "@/components/FMEA";
import { api, Asset, RankedFM } from "@/lib/api";

type GNode = { id: string; label: string; name: string; props: Record<string, unknown> };
type GEdge = { source: string; target: string; rel: string; props: Record<string, unknown> };
type Detail = { id: string; label: string; name: string; props: Record<string, unknown>;
  out: { rel: string; id: string; label: string; name: string }[]; in: { rel: string; id: string; label: string; name: string }[] };

const COLORS: Record<string, string> = {
  Machine: "#f5a524", AssetType: "#e6edf3", Component: "#58a6ff", FailureMode: "#f85149", Symptom: "#d29922",
  Signal: "#a371f7", Procedure: "#3fb950", SparePart: "#2dd4bf", SOP: "#8b949e", MaintenanceEvent: "#ff7b72",
  ErrorCode: "#ffa657", Document: "#6e7681",
};
const RING: Record<string, number> = { Machine: 0, AssetType: 0, Component: 1, Signal: 1.6, FailureMode: 2, MaintenanceEvent: 2.4,
  Symptom: 3, ErrorCode: 3.5, Procedure: 3, SparePart: 4, SOP: 4 };

/** Small force-directed layout (repulsion + springs + label-based radial bias), computed once per graph. */
function layout(nodes: GNode[], edges: GEdge[], W: number, H: number) {
  const idx = new Map(nodes.map((n, i) => [n.id, i]));
  const P = nodes.map((n, i) => {
    const r = 60 + (RING[n.label] ?? 3) * 70, a = (i / nodes.length) * Math.PI * 2 * 3.1;
    return { x: W / 2 + r * Math.cos(a), y: H / 2 + r * Math.sin(a), vx: 0, vy: 0 };
  });
  const E = edges.map((e) => [idx.get(e.source)!, idx.get(e.target)!]).filter(([a, b]) => a !== undefined && b !== undefined);
  for (let it = 0; it < 320; it++) {
    const cool = 1 - it / 320;
    for (let i = 0; i < P.length; i++) for (let j = i + 1; j < P.length; j++) {
      const dx = P[i].x - P[j].x, dy = P[i].y - P[j].y, d2 = dx * dx + dy * dy + 0.01, f = 1800 / d2;
      P[i].vx += dx * f; P[i].vy += dy * f; P[j].vx -= dx * f; P[j].vy -= dy * f;
    }
    for (const [a, b] of E) {
      const dx = P[b].x - P[a].x, dy = P[b].y - P[a].y, d = Math.sqrt(dx * dx + dy * dy) || 1, f = (d - 70) * 0.02;
      P[a].vx += (dx / d) * f * d * 0.05; P[a].vy += (dy / d) * f * d * 0.05; P[b].vx -= (dx / d) * f * d * 0.05; P[b].vy -= (dy / d) * f * d * 0.05;
    }
    nodes.forEach((n, i) => {
      const target = 60 + (RING[n.label] ?? 3) * 70;
      const dx = P[i].x - W / 2, dy = P[i].y - H / 2, d = Math.sqrt(dx * dx + dy * dy) || 1;
      P[i].vx += (dx / d) * (target - d) * 0.02; P[i].vy += (dy / d) * (target - d) * 0.02;
      P[i].x += Math.max(-20, Math.min(20, P[i].vx * cool)); P[i].y += Math.max(-20, Math.min(20, P[i].vy * cool));
      P[i].vx *= 0.5; P[i].vy *= 0.5;
    });
  }
  const xs = P.map((p) => p.x), ys = P.map((p) => p.y);
  return { pos: new Map(nodes.map((n, i) => [n.id, P[i]])), box: [Math.min(...xs) - 60, Math.min(...ys) - 30, Math.max(...xs) - Math.min(...xs) + 120, Math.max(...ys) - Math.min(...ys) + 60] };
}

export default function GraphPage() {
  const [assets, setAssets] = useState<Asset[]>([]);
  const [assetId, setAssetId] = useState("PUMP-101");
  const [g, setG] = useState<{ nodes: GNode[]; edges: GEdge[] } | null>(null);
  const [stats, setStats] = useState<{ backend: string; nodes: number; edges: number } | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [symptoms, setSymptoms] = useState<{ key: string; name: string }[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [useSensors, setUseSensors] = useState(true);
  const [ranked, setRanked] = useState<RankedFM[] | null>(null);
  const [hi, setHi] = useState<Set<string>>(new Set());

  useEffect(() => {
    api.get<Asset[]>("/api/assets").then(setAssets);
    api.get<{ backend: string; nodes: number; edges: number }>("/api/graph/stats").then(setStats);
  }, []);
  const asset = assets.find((a) => a.id === assetId);
  useEffect(() => {
    api.get<{ nodes: GNode[]; edges: GEdge[] }>(`/api/graph?asset_id=${assetId}`).then(setG);
    setDetail(null); setRanked(null); setPicked([]); setHi(new Set());
  }, [assetId]);
  useEffect(() => { if (asset) api.get<{ key: string; name: string }[]>(`/api/graph/symptoms?asset_type=${asset.asset_type}`).then(setSymptoms); }, [asset]);

  const L = useMemo(() => (g ? layout(g.nodes, g.edges, 1000, 800) : null), [g]);
  const k = L ? Math.max(1, L.box[2] / 750) : 1; // keep labels readable whatever the layout extent

  async function diagnose() {
    const r = await api.post<{ ranked: RankedFM[] }>("/api/graph/diagnose", { asset_id: assetId, symptoms: picked, text, use_sensors: useSensors });
    setRanked(r.ranked);
    const ids = new Set<string>();
    r.ranked.slice(0, 1).forEach((fm) => { ids.add(fm.id); fm.matched.forEach((m) => ids.add(`symptom:${m.symptom}`)); });
    setHi(ids);
  }
  const openNode = (id: string) => api.get<Detail>(`/api/graph/node/${encodeURIComponent(id)}`).then(setDetail);

  return (
    <>
      <div className="row between">
        <div>
          <h1>Knowledge graph · GraphRAG</h1>
          <p className="sub">Machines → components → failure modes → symptoms → sensors, with procedures, spare parts, SOPs and work history
            {stats && ` · ${stats.nodes} nodes, ${stats.edges} relationships (${stats.backend === "neo4j" ? "Neo4j" : "in-memory"})`}</p>
        </div>
        <select value={assetId} onChange={(e) => setAssetId(e.target.value)} aria-label="Machine">
          {assets.map((a) => <option key={a.id} value={a.id}>{a.id} - {a.name}</option>)}
        </select>
      </div>

      <div className="grid graph-grid">
        <div className="card" style={{ padding: 8 }}>
          <div className="legend" style={{ padding: 8 }}>{Object.entries(COLORS).filter(([k]) => k !== "Document").map(([k, c]) => <span key={k}><i style={{ background: c }} />{k}</span>)}</div>
          {g && L && (
            <svg viewBox={L.box.join(" ")} width="100%" style={{ height: "calc(100vh - 230px)" }} role="img" aria-label="Knowledge graph">
              {g.edges.map((e, i) => {
                const a = L.pos.get(e.source), b = L.pos.get(e.target);
                if (!a || !b) return null;
                const on = hi.has(e.source) && hi.has(e.target);
                return <line key={i} x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke={on ? "#f5a524" : "#334252"} strokeWidth={(on ? 3 : 1.2) * k} />;
              })}
              {g.nodes.map((n) => {
                const p = L.pos.get(n.id)!;
                const big = ["Machine", "AssetType", "FailureMode", "Component"].includes(n.label);
                const dim = hi.size > 0 && !hi.has(n.id);
                return (
                  <g key={n.id} transform={`translate(${p.x},${p.y})`} onClick={() => openNode(n.id)} style={{ cursor: "pointer" }} opacity={dim ? 0.35 : 1}>
                    <circle r={(big ? 9 : 6) * k} fill={COLORS[n.label] ?? "#888"} stroke={detail?.id === n.id || hi.has(n.id) ? "#fff" : "none"} strokeWidth={2 * k}>
                      <title>{`${n.label}: ${n.name}`}</title>
                    </circle>
                    {(big || hi.has(n.id)) && <text x={12 * k} y={4 * k} fontSize={12 * k} fill="#c9d4de">{n.name.length > 32 ? n.name.slice(0, 31) + "…" : n.name}</text>}
                  </g>
                );
              })}
            </svg>
          )}
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card">
            <h3>Diagnose from symptoms</h3>
            <div className="chips">
              {symptoms.map((s) => (
                <button key={s.key} className={picked.includes(s.key) ? "primary" : ""}
                  onClick={() => setPicked((p) => (p.includes(s.key) ? p.filter((x) => x !== s.key) : [...p, s.key]))}>{s.name}</button>
              ))}
            </div>
            <input aria-label="Describe the problem or paste an alarm code" style={{ width: "100%" }} placeholder="or describe it / paste an alarm code" value={text} onChange={(e) => setText(e.target.value)} />
            <div className="row between mt">
              <label className="row muted"><input type="checkbox" checked={useSensors} onChange={(e) => setUseSensors(e.target.checked)} /> include live sensor evidence</label>
              <button className="primary" onClick={diagnose}>Rank causes</button>
            </div>
          </div>

          {ranked && (
            <div className="card" style={{ maxHeight: 420, overflowY: "auto" }}>
              <h3>Ranked failure modes</h3>
              {ranked.length === 0 && <p className="muted">No failure mode matches this evidence.</p>}
              {ranked.map((r) => (
                <div key={r.id} className="src">
                  <div className="row between"><b>{r.name}</b><span>{(r.likelihood * 100).toFixed(0)}%</span></div>
                  <div className="bar" style={{ margin: "6px 0" }}><div style={{ width: `${r.likelihood * 100}%` }} /></div>
                  <div className="s">{r.component}{r.history.length ? ` · seen before ${r.history.join(", ")}` : ""}</div>
                  {r.paths.map((p, i) => <div key={i} className="x mono">{p}</div>)}
                  {r.procedure && <div className="x" style={{ marginTop: 6 }}>Fix: {r.procedure.name} {r.procedure.parts.map((p) => <span key={p.part_no} className="pill">{p.part_no}{p.stock ? "" : " ⚠ not in stock"}</span>)}</div>}
                </div>
              ))}
            </div>
          )}

          {detail && (
            <div className="card" style={{ maxHeight: 360, overflowY: "auto" }}>
              <h3><span style={{ color: COLORS[detail.label] }}>●</span> {detail.name}</h3>
              <div className="muted mono" style={{ marginBottom: 8 }}>{detail.label} · {detail.id}</div>
              <div className="kv">
                {Object.entries(detail.props).filter(([k]) => !["layout", "aliases", "keywords", "key", "name"].includes(k)).map(([k, v]) => (
                  <Fragment key={k}><span className="k">{k}</span><span>{Array.isArray(v) ? v.join(", ") : String(v)}</span></Fragment>
                ))}
              </div>
              <h3 className="mt">Relationships</h3>
              {[...detail.out.map((r) => ({ ...r, dir: "→" })), ...detail.in.map((r) => ({ ...r, dir: "←" }))].map((r, i) => (
                <div key={i} className="x" style={{ cursor: "pointer", marginBottom: 3 }} onClick={() => openNode(r.id)}>
                  <span className="muted mono">{r.dir} {r.rel}</span> <span style={{ color: COLORS[r.label] }}>●</span> {r.name}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
      <FMEA />
    </>
  );
}
