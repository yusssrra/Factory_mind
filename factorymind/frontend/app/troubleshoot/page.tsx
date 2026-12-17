"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, Suspense, useEffect, useState } from "react";
import { Badge } from "@/components/ui";
import WavRecorder from "@/components/WavRecorder";
import { api, API_URL, Asset, RankedFM } from "@/lib/api";

type Ev = { symptom: string; confidence: number; source: string; detail: string };
type Result = {
  case_id: number; asset_id: string | null; asset_type: string; evidence: Ev[]; ranked_failure_modes: RankedFM[]; trace: string[];
  modalities: {
    text?: { codes: { code: string; text: string }[]; components_mentioned: string[] };
    image?: { engines: string[]; observations: string[]; visible_text: string; thermal?: { looks_thermal: boolean; hotspot?: { region: string; contrast: number } }; vision_error?: string };
    audio?: { acoustic?: Record<string, unknown>; transcript?: string; transcription_engine: string; error?: string };
    sensors?: { findings: string[] };
  };
  report: { engine: string; summary: string; confidence: string; safety: string; parts: string[]; recommended_actions: string[];
    hypotheses: { failure_mode: string; likelihood: string; supporting_evidence: string[]; contradicting_or_missing: string[]; checks_to_confirm: string[] }[] };
  citations: { n: number; title: string; section: string; doc_type: string }[];
};

const SRC_ICON: Record<string, string> = { sensor: "📈", text: "📝", error_code: "⚠️", image: "📷", audio: "🔊", voice: "🗣️", user: "👤" };
const SAMPLES: { label: string; file: string; kind: "image" | "audio"; asset?: string; text?: string }[] = [
  { label: "Bearing-fault sound (PUMP-102)", file: "pump_bearing_fault.wav", kind: "audio", asset: "PUMP-102", text: "Pump making a strange noise since morning" },
  { label: "Cavitation sound", file: "pump_cavitation.wav", kind: "audio", asset: "PUMP-102" },
  { label: "Compressor HMI alarm photo", file: "compressor_hmi_alarm_A-102.png", kind: "image", asset: "COMP-301", text: "Compressor tripped during second shift" },
  { label: "Thermal image of motor", file: "thermal_motor_bearing_hotspot.png", kind: "image", asset: "MOTOR-202", text: "Motor body feels hot" },
  { label: "Misalignment sound (motor)", file: "motor_misalignment.wav", kind: "audio", asset: "MOTOR-202" },
];

function Troubleshoot() {
  const params = useSearchParams();
  const [assets, setAssets] = useState<Asset[]>([]);
  const [assetId, setAssetId] = useState(params.get("asset") ?? "");
  const [desc, setDesc] = useState("");
  const [errText, setErrText] = useState("");
  const [image, setImage] = useState<File | null>(null);
  const [audio, setAudio] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Result | null>(null);
  const [err, setErr] = useState("");
  const [wo, setWo] = useState<number | null>(null);

  useEffect(() => { api.get<Asset[]>("/api/assets").then(setAssets); }, []);

  async function loadSample(s: (typeof SAMPLES)[number]) {
    const blob = await (await fetch(`${API_URL}/api/troubleshoot/samples/${s.file}`)).blob();
    const f = new File([blob], s.file, { type: blob.type });
    if (s.kind === "image") setImage(f); else setAudio(f);
    if (s.asset) setAssetId(s.asset);
    if (s.text) setDesc(s.text);
  }

  async function run() {
    setBusy(true); setErr(""); setRes(null); setWo(null);
    const fd = new FormData();
    fd.append("asset_id", assetId); fd.append("description", desc); fd.append("error_text", errText);
    if (image) fd.append("image", image);
    if (audio) fd.append("audio", audio);
    try { setRes(await api.upload<Result>("/api/troubleshoot", fd)); } catch (e) { setErr(String(e)); } finally { setBusy(false); }
  }

  async function createWo() {
    if (!res) return;
    const w = await api.post<{ id: number }>(`/api/troubleshoot/${res.case_id}/work-order`);
    setWo(w.id);
  }

  const bySource = (res?.evidence ?? []).reduce<Record<string, Ev[]>>((acc, e) => ({ ...acc, [e.source]: [...(acc[e.source] ?? []), e] }), {});

  return (
    <>
      <h1>Multimodal troubleshooting</h1>
      <p className="sub">Describe the problem, add the alarm text, a photo (thermal image, HMI screen, leak…) and/or a sound recording. Evidence is combined with live sensor data, the knowledge graph and the manuals.</p>

      <div className="grid g2">
        <div className="card">
          <div className="grid g2">
            <label>Machine<br />
              <select value={assetId} onChange={(e) => setAssetId(e.target.value)} style={{ width: "100%" }}>
                <option value="">Unknown / identify from alarm code</option>
                {assets.map((a) => <option key={a.id} value={a.id}>{a.id} - {a.name}</option>)}
              </select></label>
            <label>Error / alarm message<br />
              <input style={{ width: "100%" }} value={errText} placeholder="e.g. A-115, MPR-46, SP-2010" onChange={(e) => setErrText(e.target.value)} /></label>
          </div>
          <label className="mt" style={{ display: "block" }}>What is happening?<br />
            <textarea style={{ width: "100%", height: 70 }} value={desc} placeholder="e.g. pump is noisy and the bearing housing is hot to touch" onChange={(e) => setDesc(e.target.value)} /></label>
          <div className="grid g2 mt">
            <div className="drop">
              <b>📷 Photo</b><br />
              <input type="file" accept="image/*" capture="environment" aria-label="Machine photo" onChange={(e) => setImage(e.target.files?.[0] ?? null)} />
              {/* local preview of a just-picked file: next/image cannot optimise blob: URLs */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {image && <div className="mt"><img src={URL.createObjectURL(image)} alt={`Photo to analyse: ${image.name}`} style={{ maxWidth: "100%", maxHeight: 160, borderRadius: 6 }} /><div className="muted">{image.name} <button onClick={() => setImage(null)} aria-label="Remove photo">✕</button></div></div>}
            </div>
            <div className="drop">
              <b>🔊 Sound / voice note</b><br />
              <div className="row wrap"><input type="file" accept="audio/*" aria-label="Audio recording" onChange={(e) => setAudio(e.target.files?.[0] ?? null)} /><WavRecorder onDone={setAudio} /></div>
              {audio && <div className="mt"><audio controls src={URL.createObjectURL(audio)} style={{ width: "100%" }} /><div className="muted">{audio.name} <button onClick={() => setAudio(null)}>✕</button></div></div>}
            </div>
          </div>
          <div className="row between mt">
            <span className="muted">Tip: hold the phone mic against the bearing housing for 10 s.</span>
            <button className="primary" disabled={busy} onClick={run}>{busy ? "Investigating…" : "Investigate"}</button>
          </div>
          {err && <p className="error">{err}</p>}
        </div>
        <div className="card">
          <h3>Demo samples</h3>
          <div className="chips">{SAMPLES.map((s) => <button key={s.file} onClick={() => loadSample(s)}>{s.kind === "image" ? "📷" : "🔊"} {s.label}</button>)}</div>
          {res && (
            <>
              <h3 className="mt">Agent trace</h3>
              <ol className="trace">{res.trace.map((t, i) => <li key={i} className="muted">{t}</li>)}</ol>
            </>
          )}
        </div>
      </div>

      {res && (
        <>
          <div className="card mt">
            <div className="row between">
              <h2 style={{ margin: 0 }}>Diagnosis</h2>
              <div className="row"><Badge v={res.report.confidence === "high" ? "high-conf" : res.report.confidence} label={`${res.report.confidence} confidence`} /><span className="muted">{res.report.engine}</span>
                {res.asset_id && (wo ? <Link href="/work-orders"><button>WO-{wo} created →</button></Link> : <button className="primary" onClick={createWo}>Create work order</button>)}</div>
            </div>
            <p style={{ fontSize: 15 }}>{res.report.summary}</p>
            <div className="grid g2">
              <div>
                {res.report.hypotheses.map((h, i) => (
                  <div key={i} className="src">
                    <div className="row between"><b>{h.failure_mode}</b><Badge v={h.likelihood === "high" ? "critical" : h.likelihood === "medium" ? "warning" : "none"} label={h.likelihood} /></div>
                    {h.supporting_evidence.map((x, j) => <div key={j} className="x">✓ {x}</div>)}
                    {h.contradicting_or_missing.map((x, j) => <div key={j} className="x muted">? {x}</div>)}
                    {h.checks_to_confirm.length > 0 && <div className="x" style={{ marginTop: 4 }}>Confirm: {h.checks_to_confirm.join("; ")}</div>}
                  </div>
                ))}
              </div>
              <div>
                <h3>Recommended actions</h3>
                <ol>{res.report.recommended_actions.map((a, i) => <li key={i}>{a}</li>)}</ol>
                <h3>Safety</h3><p className="src">{res.report.safety}</p>
                {res.report.parts.length > 0 && <><h3>Parts</h3>{res.report.parts.map((p) => <span key={p} className="pill">{p}</span>)}</>}
              </div>
            </div>
          </div>

          <div className="grid g2 mt">
            <div className="card">
              <h3>Evidence by modality</h3>
              {Object.entries(bySource).map(([src, evs]) => (
                <div key={src} className="src">
                  <b>{SRC_ICON[src] ?? "•"} {src.replace("_", " ")}</b>
                  {evs.map((e, i) => <div key={i} className="x"><span className="pill">{e.symptom.replace(/_/g, " ")} {(e.confidence * 100).toFixed(0)}%</span>{e.detail}</div>)}
                </div>
              ))}
              {res.modalities.image && (
                <div className="src"><b>📷 Image analysis</b> <span className="muted">({res.modalities.image.engines.join(", ")})</span>
                  {res.modalities.image.visible_text && <div className="x mono">Text read: {res.modalities.image.visible_text}</div>}
                  {res.modalities.image.observations.map((o, i) => <div key={i} className="x">{o}</div>)}
                  {res.modalities.image.thermal?.looks_thermal && <div className="x">Thermal image detected · hotspot {res.modalities.image.thermal.hotspot?.region}</div>}
                  {res.modalities.image.vision_error && <div className="x muted">Vision LLM unavailable: {res.modalities.image.vision_error.slice(0, 120)}</div>}
                </div>
              )}
              {res.modalities.audio && (
                <div className="src"><b>🔊 Audio analysis</b>
                  {res.modalities.audio.error && <div className="x error">{res.modalities.audio.error}</div>}
                  {res.modalities.audio.acoustic && (
                    <div className="kv mt">{Object.entries(res.modalities.audio.acoustic).map(([k, v]) => (
                      <Fragment key={k}><span className="k">{k.replace(/_/g, " ")}</span><span>{typeof v === "object" ? JSON.stringify(v) : String(v)}</span></Fragment>))}</div>
                  )}
                  <div className="x muted mt">Speech-to-text: {res.modalities.audio.transcript ? `"${res.modalities.audio.transcript}"` : res.modalities.audio.transcription_engine}</div>
                </div>
              )}
            </div>
            <div className="card">
              <h3>Knowledge-graph ranking</h3>
              {res.ranked_failure_modes.map((r) => (
                <div key={r.id} className="src">
                  <div className="row between"><b>{r.name}</b><span>{(r.likelihood * 100).toFixed(0)}%</span></div>
                  <div className="bar" style={{ margin: "6px 0" }}><div style={{ width: `${r.likelihood * 100}%` }} /></div>
                  {r.paths.slice(1).map((p, i) => <div key={i} className="x mono">{p}</div>)}
                </div>
              ))}
              <h3 className="mt">Sources</h3>
              {res.citations.map((c) => <div key={c.n} className="muted">[{c.n}] {c.title} › {c.section}</div>)}
            </div>
          </div>
        </>
      )}
    </>
  );
}

export default function TroubleshootPage() {
  return <Suspense><Troubleshoot /></Suspense>;
}
