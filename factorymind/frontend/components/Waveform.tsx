"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, ErrorNote, SeriesChart } from "@/components/ui";
import { api } from "@/lib/api";
import { RoleGate } from "@/lib/auth";

type Finding = { source: string; label: string; confidence: number; message: string };
type Capture = { capture_id?: number; id?: number; location: string; bearing?: string | null; rpm: number | null; sample_rate: number;
  classifier?: { label: string; fault: boolean; p_fault: number; likely_fault_type: string; model: string } | null;
  findings: Finding[]; spectrum: { spectrum: { freq_hz: number[]; db: number[] }; envelope?: { freq_hz: number[]; db: number[] }; markers: Record<string, number> };
  alert_id?: number | null; ts?: string };
type Row = { id: number; ts: string; location: string; rpm: number; findings: Finding[]; uploaded_by: string };

/** Upload a vibration capture (WAV or CSV) and see the spectrum, envelope spectrum with bearing defect frequencies, and the diagnosis. */
export default function Waveform({ assetId }: { assetId: string }) {
  const [rows, setRows] = useState<Row[]>([]);
  const [cap, setCap] = useState<Capture | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [rpm, setRpm] = useState("");
  const [sr, setSr] = useState("");
  const [loc, setLoc] = useState("DE");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const load = useCallback(() => { api.get<Row[]>(`/api/sensors/${assetId}/waveforms`).then(setRows).catch(() => {}); }, [assetId]);
  useEffect(load, [load]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    const f = new FormData();
    f.append("file", file);
    f.append("location", loc);
    if (rpm) f.append("rpm", rpm);
    if (sr) f.append("sample_rate", sr);
    setBusy(true); setErr(null);
    try { setCap(await api.upload<Capture>(`/api/sensors/${assetId}/waveform`, f)); load(); } catch (e) { setErr(e); } finally { setBusy(false); }
  }

  const env = cap?.spectrum.envelope;
  const markers = cap ? Object.entries(cap.spectrum.markers || {}).map(([k, v]) => ({ x: v, label: k })) : [];
  return (
    <div className="card mt">
      <h2>Vibration analysis (waveform)</h2>
      <p className="muted small">Upload an accelerometer capture from a data collector or online module: WAV, or CSV with one sample per row (last column). The bearing-defect classifier was trained on the CWRU bearing dataset.</p>
      <RoleGate role="technician">
        <form className="row wrap" onSubmit={submit}>
          <input type="file" accept=".wav,.csv,.txt,audio/wav,text/csv" aria-label="Waveform file" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <label className="field"><span>Location</span>
            <select value={loc} onChange={(e) => setLoc(e.target.value)}><option>DE</option><option>NDE</option></select></label>
          <label className="field"><span>Speed rpm (blank = latest)</span><input inputMode="decimal" value={rpm} onChange={(e) => setRpm(e.target.value)} style={{ width: 110 }} /></label>
          <label className="field"><span>Sample rate Hz (CSV)</span><input inputMode="numeric" value={sr} onChange={(e) => setSr(e.target.value)} style={{ width: 110 }} /></label>
          <button className="primary" type="submit" disabled={!file || busy}>{busy ? "Analysing…" : "Analyse"}</button>
        </form>
      </RoleGate>
      <ErrorNote error={err} />
      {cap && (
        <div className="mt">
          <div className="row wrap">
            <b>{cap.location} bearing {cap.bearing || "(unknown)"}</b>
            {cap.classifier
              ? <Badge v={cap.classifier.fault ? "critical" : "running"} label={cap.classifier.fault ? `${cap.classifier.label.replace("_", " ")} · P(fault) ${(cap.classifier.p_fault * 100).toFixed(0)}%` : `no bearing defect · P(fault) ${(cap.classifier.p_fault * 100).toFixed(0)}%`} />
              : <span className="muted small">classifier needs the running speed</span>}
            {cap.alert_id && <Badge v="warning" label={`alert #${cap.alert_id} raised`} />}
          </div>
          <ul>{cap.findings.map((f, i) => <li key={i} className="small">[{f.source}] {f.message}</li>)}</ul>
          <div className="grid g2">
            {env && <div><h3>Envelope spectrum (0-500 Hz) with defect frequencies</h3>
              <SeriesChart x={env.freq_hz} xLabel="Hz" yLabel="dB" series={[{ name: "envelope", y: env.db, color: "#f5a524" }]} markers={markers} /></div>}
            <div><h3>Spectrum</h3>
              <SeriesChart x={cap.spectrum.spectrum.freq_hz} xLabel="Hz" yLabel="dB" series={[{ name: "acceleration", y: cap.spectrum.spectrum.db, color: "#58a6ff" }]} /></div>
          </div>
        </div>
      )}
      {rows.length > 0 && (
        <div className="table-wrap mt">
          <h3>Previous captures</h3>
          <table>
            <thead><tr><th>When</th><th>Location</th><th>rpm</th><th>Findings</th><th>By</th><th /></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}><td className="small">{new Date(r.ts).toLocaleString()}</td><td>{r.location}</td><td>{r.rpm || "–"}</td>
                  <td className="small">{r.findings.map((f) => f.message).join("; ") || "none"}</td><td>{r.uploaded_by}</td>
                  <td><button className="small" onClick={() => api.get<Capture>(`/api/waveforms/${r.id}`).then(setCap)}>View</button></td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
