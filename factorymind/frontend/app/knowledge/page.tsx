"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui";
import { api } from "@/lib/api";

type Doc = { id: number; filename: string; doc_type: string; asset_type: string; num_chunks: number; uploaded_at: string };
type Hit = { source: string; section: string; title: string; doc_type: string; text: string; score: number };
type Stats = { chunks: number; sources: number; by_doc_type: Record<string, number>; embedder: string };

const ASSET_TYPES = ["", "centrifugal_pump", "induction_motor", "air_compressor", "cnc_spindle", "conveyor", "general"];

export default function KnowledgePage() {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [docType, setDocType] = useState("manual");
  const [assetType, setAssetType] = useState("");
  const [msg, setMsg] = useState("");
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[]>([]);

  const load = useCallback(() => {
    api.get<Doc[]>("/api/documents").then(setDocs);
    api.get<Stats>("/api/documents/stats").then(setStats);
  }, []);
  useEffect(load, [load]);

  async function upload() {
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    form.append("doc_type", docType);
    form.append("asset_type", assetType);
    setMsg("Indexing…");
    try {
      const d = await api.upload<Doc>("/api/documents/upload", form);
      setMsg(`Indexed ${d.filename}: ${d.num_chunks} chunks`);
      setFile(null);
      load();
    } catch (e) {
      setMsg(String(e));
    }
  }

  async function remove(name: string) {
    await api.del(`/api/documents/${encodeURIComponent(name)}`);
    load();
  }

  async function search() {
    if (q.trim()) setHits(await api.get<Hit[]>(`/api/search?q=${encodeURIComponent(q)}`));
  }

  return (
    <>
      <h1>Knowledge base</h1>
      <p className="sub">
        OEM manuals, SOPs and work history indexed for retrieval
        {stats && ` · ${stats.sources} sources · ${stats.chunks} chunks · embeddings: ${stats.embedder}`}
      </p>

      <div className="grid g2">
        <div className="card">
          <h2>Add documents</h2>
          <p className="muted">PDF, DOCX, Markdown, TXT, or CSV work-order exports (one record per row).</p>
          <div className="row wrap">
            <input type="file" accept=".pdf,.docx,.md,.txt,.csv" aria-label="Document to upload" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <select aria-label="Document type" value={docType} onChange={(e) => setDocType(e.target.value)}>
              <option value="manual">OEM manual</option><option value="sop">SOP</option><option value="log">Work history</option><option value="other">Other</option>
            </select>
            <select aria-label="Equipment type" value={assetType} onChange={(e) => setAssetType(e.target.value)}>
              {ASSET_TYPES.map((t) => <option key={t} value={t}>{t ? t.replace(/_/g, " ") : "Any equipment"}</option>)}
            </select>
            <button className="primary" disabled={!file} onClick={upload}>Upload & index</button>
          </div>
          {msg && <p className="muted">{msg}</p>}
        </div>

        <div className="card">
          <h2>Test retrieval</h2>
          <div className="row">
            <input style={{ flex: 1 }} value={q} placeholder="e.g. AF-BRG-150 or 'belt slipping'" onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && search()} />
            <button onClick={search}>Search</button>
          </div>
          <div className="mt" style={{ maxHeight: 300, overflowY: "auto" }}>
            {hits.map((h, i) => (
              <div key={i} className="src">
                <div className="row between"><span className="t">{h.title}</span><span className="muted">{h.score}</span></div>
                <div className="s">{h.section}</div>
                <div className="x">{h.text}</div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="card mt">
        <h2>Indexed documents</h2>
        <table>
          <thead><tr><th>File</th><th>Type</th><th>Equipment</th><th>Chunks</th><th /></tr></thead>
          <tbody>
            {docs.map((d) => (
              <tr key={d.id}>
                <td>{d.filename}</td>
                <td><Badge v="none" label={d.doc_type} /></td>
                <td className="muted">{d.asset_type || "-"}</td>
                <td>{d.num_chunks}</td>
                <td><button onClick={() => remove(d.filename)}>Remove</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
