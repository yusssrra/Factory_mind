"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, ErrorNote } from "@/components/ui";
import { api, inr } from "@/lib/api";
import { RoleGate } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

type Part = { part_no: string; name: string; stock: number; reorder_point: number; reorder_qty: number; lead_time_days: number;
  cost_inr: number; location: string; below_reorder: boolean; open_request: { id: number; status: string; qty: number } | null };
type PR = { id: number; part_no: string; qty: number; status: string; reason: string; urgent: boolean; created_by: string; created_at: string;
  expected_date?: string | null };
type Move = { id: number; ts: string; part_no: string; qty: number; reason: string; wo_id: number | null; username: string };

export default function InventoryPage() {
  const { t } = useI18n();
  const [parts, setParts] = useState<Part[]>([]);
  const [prs, setPrs] = useState<PR[]>([]);
  const [moves, setMoves] = useState<Move[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [q, setQ] = useState("");

  const load = useCallback(() => {
    api.get<Part[]>("/api/inventory/parts").then(setParts).catch(setErr);
    api.get<PR[]>("/api/inventory/purchase-requests").then(setPrs).catch(() => {});
    api.get<Move[]>("/api/inventory/movements").then(setMoves).catch(() => {});
  }, []);
  useEffect(load, [load]);

  async function run(fn: () => Promise<unknown>) {
    setErr(null);
    try { await fn(); } catch (e) { setErr(e); } finally { load(); }
  }

  const shown = parts.filter((p) => !q || `${p.part_no} ${p.name}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <>
      <h1>{t("inventory")}</h1>
      <p className="sub">Stock is issued when a work order is completed. Below the reorder point a purchase request is raised; a short RUL expedites it.</p>
      <ErrorNote error={err} />
      <div className="card table-wrap">
        <div className="row between wrap">
          <h2>Parts</h2>
          <input type="search" placeholder="Search part no. or name" aria-label="Search parts" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <table>
          <thead><tr><th>Part</th><th>Stock</th><th>Reorder at</th><th>Lead time</th><th>Cost</th><th>Location</th><th>Request</th><th /></tr></thead>
          <tbody>
            {shown.map((p) => (
              <tr key={p.part_no}>
                <td><b className="mono">{p.part_no}</b><div className="muted small">{p.name}</div></td>
                <td className={p.below_reorder ? "error" : ""}>{p.stock}{p.below_reorder && <span className="sr-only"> (below reorder point)</span>}</td>
                <td>{p.reorder_point} (+{p.reorder_qty})</td><td>{p.lead_time_days} d</td><td>{inr(p.cost_inr)}</td><td>{p.location}</td>
                <td>{p.open_request ? <Badge v="open" label={`PR-${p.open_request.id} ${p.open_request.status}`} /> : "-"}</td>
                <td>
                  {!p.open_request && (
                    <RoleGate role="planner" silent><button className="small" onClick={() => run(() => api.post("/api/inventory/purchase-requests", { part_no: p.part_no, qty: p.reorder_qty, reason: "manual" }))}>Request</button></RoleGate>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="grid g2 mt">
        <div className="card table-wrap">
          <h2>Purchase requests</h2>
          <table>
            <thead><tr><th>#</th><th>Part</th><th>Qty</th><th>{t("status")}</th><th>Reason</th><th /></tr></thead>
            <tbody>
              {prs.map((r) => (
                <tr key={r.id}>
                  <td>PR-{r.id}</td><td className="mono">{r.part_no}</td><td>{r.qty}</td>
                  <td><Badge v={r.urgent ? "urgent" : r.status} label={`${r.status}${r.urgent ? " · urgent" : ""}`} /></td>
                  <td className="small">{r.reason}{r.expected_date ? ` · expected ${r.expected_date}` : ""}</td>
                  <td>
                    {r.status === "requested" && <RoleGate role="manager" silent><button className="small" onClick={() => run(() => api.post(`/api/inventory/purchase-requests/${r.id}/order`))}>Order</button></RoleGate>}
                    {r.status === "ordered" && <RoleGate role="planner" silent><button className="small" onClick={() => run(() => api.post(`/api/inventory/purchase-requests/${r.id}/receive`))}>Receive</button></RoleGate>}
                  </td>
                </tr>
              ))}
              {!prs.length && <tr><td colSpan={6} className="muted">None.</td></tr>}
            </tbody>
          </table>
        </div>
        <div className="card table-wrap">
          <h2>Movements</h2>
          <table>
            <thead><tr><th>When</th><th>Part</th><th>Qty</th><th>Reason</th><th>By</th></tr></thead>
            <tbody>
              {moves.slice(0, 50).map((m) => (
                <tr key={m.id}><td className="small">{new Date(m.ts).toLocaleString()}</td><td className="mono">{m.part_no}</td>
                  <td>{m.qty > 0 ? `+${m.qty}` : m.qty}</td><td>{m.reason}{m.wo_id ? ` WO-${m.wo_id}` : ""}</td><td>{m.username}</td></tr>
              ))}
              {!moves.length && <tr><td colSpan={5} className="muted">None yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
