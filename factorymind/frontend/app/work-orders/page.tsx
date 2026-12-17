"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { Badge, ErrorNote, rowProps } from "@/components/ui";
import { api, type Asset, type WorkOrder } from "@/lib/api";
import { RoleGate } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

const STATUSES = ["open", "approved", "permit_issued", "in_progress", "done", "verified", "cancelled"];

function List() {
  const { t } = useI18n();
  const router = useRouter();
  const params = useSearchParams();
  const [mine, setMine] = useState(params.get("mine") === "1");
  const [status, setStatus] = useState(params.get("status") || "");
  const [wos, setWos] = useState<WorkOrder[] | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [creating, setCreating] = useState(false);

  const load = useCallback(() => {
    const q = new URLSearchParams();
    if (status) q.set("status", status);
    if (mine) q.set("mine", "true");
    api.get<WorkOrder[]>(`/api/work-orders?${q}`).then(setWos).catch(setErr);
  }, [status, mine]);
  useEffect(load, [load]);

  return (
    <>
      <div className="row between wrap">
        <div>
          <h1>{t("workOrders")}</h1>
          <p className="sub">Open → approved → permit issued (LOTO) → in progress → done → verified. AI-drafted orders cite their sources.</p>
        </div>
        <div className="row wrap">
          <div className="toggle" role="group" aria-label="Whose work orders">
            <button aria-pressed={!mine} onClick={() => setMine(false)}>All</button>
            <button aria-pressed={mine} onClick={() => setMine(true)}>{t("myJobs")}</button>
          </div>
          <label className="sr-only" htmlFor="wo-status">{t("status")}</label>
          <select id="wo-status" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All statuses</option>
            {STATUSES.map((s) => <option key={s} value={s}>{s.replace("_", " ")}</option>)}
          </select>
          <button className="primary" onClick={() => setCreating((c) => !c)} aria-expanded={creating}>+ New</button>
        </div>
      </div>
      {creating && <NewWorkOrder onDone={(id) => router.push(`/work-orders/${id}`)} />}
      <ErrorNote error={err} />
      <div className="card table-wrap">
        <table>
          <thead>
            <tr><th>#</th><th>{t("asset")}</th><th>Title</th><th>{t("status")}</th><th>{t("priority")}</th><th>{t("assignedTo")}</th><th>{t("due")}</th><th>Source</th></tr>
          </thead>
          <tbody>
            {wos?.map((wo) => (
              <tr key={wo.id} {...rowProps(() => router.push(`/work-orders/${wo.id}`))}>
                <td><Link href={`/work-orders/${wo.id}`} className="cite">WO-{wo.id}</Link></td>
                <td>{wo.asset_id}</td>
                <td>{wo.title}</td>
                <td><Badge v={wo.status} /></td>
                <td><Badge v={wo.priority} /></td>
                <td>{wo.assigned_to || <span className="muted">-</span>}</td>
                <td>{wo.due_date || "-"}</td>
                <td><Badge v={wo.source} /></td>
              </tr>
            ))}
            {wos && !wos.length && <tr><td colSpan={8} className="muted">No work orders.</td></tr>}
          </tbody>
        </table>
      </div>
      <p className="muted small mt">Tip: <Link href="/pm" className="cite">PM calendar</Link> generates preventive orders automatically.</p>
    </>
  );
}

function NewWorkOrder({ onDone }: { onDone: (id: number) => void }) {
  const [assets, setAssets] = useState<Asset[]>([]);
  const [f, setF] = useState({ asset_id: "", title: "", description: "", priority: "medium", wo_type: "corrective", estimated_hours: 2 });
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => {
    api.get<Asset[]>("/api/assets").then((a) => { setAssets(a); setF((x) => ({ ...x, asset_id: a[0]?.id || "" })); });
  }, []);
  return (
    <form className="card mt" onSubmit={async (e) => {
      e.preventDefault();
      try {
        const wo = await api.post<WorkOrder>("/api/work-orders", f);
        onDone(wo.id);
      } catch (e) { setErr(e); }
    }}>
      <h2>New work order</h2>
      <div className="form-grid">
        <label className="field"><span>Asset</span>
          <select value={f.asset_id} onChange={(e) => setF({ ...f, asset_id: e.target.value })}>
            {assets.map((a) => <option key={a.id} value={a.id}>{a.id} - {a.name}</option>)}
          </select>
        </label>
        <label className="field"><span>Title</span><input required value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></label>
        <label className="field"><span>Type</span>
          <select value={f.wo_type} onChange={(e) => setF({ ...f, wo_type: e.target.value })}>
            <option>corrective</option><option>preventive</option><option>inspection</option><option>breakdown</option>
          </select>
        </label>
        <label className="field"><span>Priority</span>
          <select value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })}>
            <option>low</option><option>medium</option><option>high</option><option>urgent</option>
          </select>
        </label>
        <label className="field"><span>Estimated hours</span>
          <input type="number" min={0.25} step={0.25} value={f.estimated_hours} onChange={(e) => setF({ ...f, estimated_hours: Number(e.target.value) })} />
        </label>
      </div>
      <label className="field mt"><span>Description</span>
        <textarea rows={3} value={f.description} onChange={(e) => setF({ ...f, description: e.target.value })} />
      </label>
      <ErrorNote error={err} />
      <div className="row mt"><button className="primary" type="submit">Create</button>
        <RoleGate role="planner" silent><span className="muted small">You can approve it on the next screen.</span></RoleGate></div>
    </form>
  );
}

export default function WorkOrdersPage() {
  return <Suspense><List /></Suspense>;
}
