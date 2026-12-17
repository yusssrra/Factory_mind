"use client";

import { useCallback, useEffect, useState } from "react";
import { ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { RoleGate } from "@/lib/auth";

type Row = { id: string; name: string; asset_type: string; rpn: number; s: number; o: number; d: number; severity: string; provenance: string };
type Result = { created: number; updated: number; warnings: string[]; stored_as: string };

/** Import the plant's FMEA worksheet into the knowledge graph and rank failure modes by RPN. */
export default function FMEA({ onImported }: { onImported?: () => void }) {
  const [rows, setRows] = useState<Row[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [res, setRes] = useState<Result | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const load = useCallback(() => { api.get<Row[]>("/api/graph/fmea").then(setRows).catch(() => {}); }, []);
  useEffect(load, [load]);
  return (
    <div className="card mt">
      <h2>FMEA (risk priority)</h2>
      <p className="muted small">CSV columns: asset_type, component, failure_mode, effect, cause, symptoms (key:weight;…), severity, occurrence, detection, procedure. See data/graph/fmea_sample.csv. RPN slightly raises a failure mode&apos;s rank in diagnosis.</p>
      <RoleGate role="planner" silent>
        <form className="row wrap" onSubmit={async (e) => {
          e.preventDefault();
          if (!file) return;
          const f = new FormData();
          f.append("file", file);
          setErr(null);
          try { setRes(await api.upload<Result>("/api/graph/fmea", f)); load(); onImported?.(); } catch (e) { setErr(e); }
        }}>
          <input type="file" accept=".csv,text/csv" aria-label="FMEA CSV" onChange={(e) => setFile(e.target.files?.[0] || null)} />
          <button type="submit" disabled={!file}>Import FMEA</button>
        </form>
      </RoleGate>
      <ErrorNote error={err} />
      {res && (
        <div className="banner ok mt" role="status">
          {res.created} new, {res.updated} updated failure modes (kept as {res.stored_as}).
          {res.warnings.length > 0 && <ul>{res.warnings.map((w) => <li key={w} className="small">{w}</li>)}</ul>}
        </div>
      )}
      {rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead><tr><th>RPN</th><th>Failure mode</th><th>Equipment</th><th>S × O × D</th><th>Source</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}><td><b>{r.rpn}</b></td><td>{r.name}</td><td>{r.asset_type.replace("_", " ")}</td><td>{r.s} × {r.o} × {r.d}</td><td className="muted small">{r.provenance}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
