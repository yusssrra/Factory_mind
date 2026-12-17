"use client";

import { useCallback, useEffect, useState } from "react";
import { ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { RoleGate } from "@/lib/auth";

type Counts = Record<string, { total: number; synthetic: number }>;
const LABELS: Record<string, string> = { normal: "Normal", corrosion: "Corrosion / rust", oil_leak: "Oil or fluid leak", thermal_hotspot: "Thermal hotspot" };

/** Technicians add labelled photos; managers train the image classifier (registered as staging, promoted by a person). */
export default function ImageDataset({ onTrained }: { onTrained?: () => void }) {
  const [counts, setCounts] = useState<Counts>({});
  const [label, setLabel] = useState("corrosion");
  const [files, setFiles] = useState<FileList | null>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => { api.get<Counts>("/api/vision/dataset").then(setCounts).catch(() => {}); }, []);
  useEffect(load, [load]);

  async function upload(e: React.FormEvent) {
    e.preventDefault();
    if (!files) return;
    setBusy(true); setErr(null);
    try {
      for (const f of Array.from(files)) {
        const fd = new FormData();
        fd.append("label", label);
        fd.append("file", f);
        await api.upload("/api/vision/dataset", fd);
      }
      setMsg(`${files.length} photo(s) added as "${LABELS[label]}".`);
      setFiles(null);
    } catch (e) { setErr(e); } finally { setBusy(false); load(); }
  }

  async function train() {
    setBusy(true); setErr(null); setMsg("Training…");
    try {
      const job = await api.post<{ id: number }>("/api/models/image-classifier/retrain");
      for (;;) {
        const j = await api.get<{ status: string; error: string; result: { version: number; metrics: { cv_accuracy: number; n_images: number } } }>(`/api/jobs/${job.id}`);
        if (j.status === "done") { setMsg(`Version ${j.result.version} registered as staging - cross-validated accuracy ${(j.result.metrics.cv_accuracy * 100).toFixed(0)}% on ${j.result.metrics.n_images} images. Promote it above if it is good enough.`); break; }
        if (j.status === "failed") throw new Error(j.error);
        await new Promise((r) => setTimeout(r, 1500));
      }
      onTrained?.();
    } catch (e) { setErr(e); setMsg(""); } finally { setBusy(false); load(); }
  }

  const synthetic = Object.values(counts).reduce((a, c) => a + c.synthetic, 0);
  return (
    <div className="card mt">
      <h2>Image classifier training data</h2>
      <p className="muted small">Photos from the shop floor, labelled by technicians. With an empty set, training generates a synthetic demo set; that model is only a demo - add real photos before relying on it.</p>
      <div className="row wrap">
        {Object.entries(counts).map(([k, c]) => <span key={k} className="pill">{LABELS[k] || k}: {c.total}{c.synthetic ? ` (${c.synthetic} synthetic)` : ""}</span>)}
      </div>
      <form className="row wrap mt" onSubmit={upload}>
        <label className="sr-only" htmlFor="img-label">Label</label>
        <select id="img-label" value={label} onChange={(e) => setLabel(e.target.value)}>
          {Object.entries(LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <input type="file" accept="image/*" multiple capture="environment" aria-label="Photos" onChange={(e) => setFiles(e.target.files)} />
        <button type="submit" disabled={!files || busy}>Add photos</button>
        <RoleGate role="manager" silent><button type="button" className="primary" disabled={busy} onClick={train}>Train → staging</button></RoleGate>
      </form>
      {synthetic > 0 && <p className="banner warn mt">{synthetic} synthetic images are in the set.</p>}
      {msg && <p role="status">{msg}</p>}
      <ErrorNote error={err} />
    </div>
  );
}
