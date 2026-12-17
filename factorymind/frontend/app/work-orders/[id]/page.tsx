"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { Badge, ErrorNote } from "@/components/ui";
import { SpeakButton } from "@/components/Voice";
import { api, authedUrl, WO_FLOW, type WorkOrder } from "@/lib/api";
import { RoleGate, useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

type Suggestion = { username: string; full_name: string; score: number; reasons: string[]; on_shift: boolean };
type Part = { part_no: string; name: string; stock: number };
type Att = { id: number; filename: string; caption?: string; uploaded_by: string; content_type?: string };

export default function WorkOrderDetail() {
  const { id } = useParams<{ id: string }>();
  const { t } = useI18n();
  const { user, can } = useAuth();
  const [wo, setWo] = useState<WorkOrder | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [sugg, setSugg] = useState<Suggestion[]>([]);
  const [points, setPoints] = useState<{ point: string; method?: string; locked: boolean; lock_no?: string }[]>([]);
  const [notes, setNotes] = useState("");
  const [parts, setParts] = useState<Part[]>([]);
  const [used, setUsed] = useState<{ part_no: string; qty: number }[]>([]);
  const [cancelReason, setCancelReason] = useState("");

  const load = useCallback(async () => {
    try {
      const w = await api.get<WorkOrder>(`/api/work-orders/${id}`);
      setWo(w);
      setPoints((w.isolation_points || []).map((p) => ({ ...p })));
    } catch (e) {
      setErr(e);
    }
  }, [id]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (can("planner")) api.get<Suggestion[]>(`/api/work-orders/${id}/suggest-assignee`).then(setSugg).catch(() => {});
    api.get<Part[]>("/api/inventory/parts").then(setParts).catch(() => {});
  }, [id, can]);

  async function act(path: string, body?: unknown) {
    setBusy(true);
    setErr(null);
    try {
      setWo(await api.post<WorkOrder>(`/api/work-orders/${id}/${path}`, body ?? {}));
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
      load();
    }
  }

  if (!wo) return <><ErrorNote error={err} /><p className="muted">Loading…</p></>;
  const idx = WO_FLOW.indexOf(wo.status);
  const mineOrPlanner = wo.assigned_to === user?.username || can("planner");
  const checklist = wo.checklist || [];
  const openItems = checklist.filter((c) => !c.done).length;
  const cites = Array.isArray(wo.citations) ? wo.citations : [];

  return (
    <>
      <p className="small"><Link href="/work-orders" className="cite">← {t("workOrders")}</Link></p>
      <div className="row between wrap">
        <div>
          <h1>WO-{wo.id}: {wo.title}</h1>
          <p className="sub">
            <Link href={`/assets/${wo.asset_id}`} className="cite">{wo.asset_id}</Link> · {wo.wo_type} · <Badge v={wo.priority} /> · <Badge v={wo.source} />
            {wo.permit_no && <> · permit <b>{wo.permit_no}</b></>}
            {wo.external_id && <> · CMMS {wo.external_id}</>}
          </p>
        </div>
        <Badge v={wo.status} />
      </div>
      {wo.status !== "cancelled" && (
        <ol className="stepper" aria-label="Work order progress">
          {WO_FLOW.map((s, i) => (
            <li key={s} className={i < idx ? "done" : i === idx ? "current" : ""} aria-current={i === idx ? "step" : undefined}>{s.replace("_", " ")}</li>
          ))}
        </ol>
      )}
      <ErrorNote error={err} />

      <div className="grid g2">
        <div className="card">
          <div className="row between"><h2>Job</h2><SpeakButton text={`${wo.title}. ${wo.steps}. ${wo.safety_notes}`} /></div>
          {wo.description && <p>{wo.description}</p>}
          {wo.probable_cause && <p><b>Probable cause:</b> {wo.probable_cause}</p>}
          <h3>Steps</h3>
          <pre className="steps">{wo.steps || "-"}</pre>
          {wo.safety_notes && <div className="banner warn mt"><b>Safety:</b> {wo.safety_notes}</div>}
          {wo.spare_parts && <p><b>Parts:</b> {wo.spare_parts}</p>}
          {cites.length > 0 && (
            <>
              <h3>Sources</h3>
              <ul>{cites.map((c) => <li key={c.n} className="small">[{c.n}] {c.title || c.source} - {c.section}</li>)}</ul>
            </>
          )}
          <div className="kv mt">
            <span className="k">{t("assignedTo")}</span><span>{wo.assigned_to || "-"}</span>
            <span className="k">Skill</span><span>{wo.required_skill || "-"}</span>
            <span className="k">Estimate</span><span>{wo.estimated_hours} h</span>
            <span className="k">{t("due")}</span><span>{wo.due_date || "-"}</span>
            <span className="k">Created</span><span>{new Date(wo.created_at).toLocaleString()} by {wo.created_by || "-"}</span>
            {wo.approved_by && <><span className="k">Approved</span><span>{wo.approved_by}</span></>}
            {wo.permit_issued_by && <><span className="k">Permit by</span><span>{wo.permit_issued_by}</span></>}
            {wo.verified_by && <><span className="k">Verified</span><span>{wo.verified_by}</span></>}
          </div>
          {wo.resolution_notes && <p className="mt"><b>Resolution:</b> {wo.resolution_notes}</p>}
        </div>

        <div className="grid" style={{ alignContent: "start" }}>
          {/* ---- approve + assign (planner) */}
          {["open", "approved"].includes(wo.status) && (
            <RoleGate role="planner" silent>
              <div className="card">
                <h2>{wo.status === "open" ? t("approve") : "Assign"}</h2>
                {sugg.length > 0 && (
                  <ul className="checklist">
                    {sugg.map((s) => (
                      <li key={s.username} className="row between">
                        <span><b>{s.full_name || s.username}</b> <span className="muted small">{s.reasons.join(" · ")}</span></span>
                        <button className="small" disabled={busy || wo.assigned_to === s.username}
                          onClick={async () => { await api.patch(`/api/work-orders/${wo.id}`, { assigned_to: s.username }); load(); }}>
                          {wo.assigned_to === s.username ? "Assigned" : "Assign"}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
                {wo.status === "open" && <button className="primary mt" disabled={busy} onClick={() => act("approve")}>{t("approve")}</button>}
              </div>
            </RoleGate>
          )}

          {/* ---- permit-to-work with lockout points (planner) */}
          {wo.status === "approved" && (
            <RoleGate role="planner">
              <form className="card" onSubmit={(e) => { e.preventDefault(); act("permit", { isolation_points: points }); }}>
                <h2>{t("issuePermit")} - lockout / tagout</h2>
                <p className="muted small">Every isolation point must be locked and its lock number recorded.</p>
                <ul className="checklist">
                  {points.map((p, i) => (
                    <li key={p.point}>
                      <label>
                        <input type="checkbox" checked={p.locked} onChange={(e) => setPoints(points.map((x, j) => j === i ? { ...x, locked: e.target.checked } : x))} />
                        <span>{p.point}{p.method ? <span className="muted"> ({p.method})</span> : null}</span>
                      </label>
                      <input aria-label={`Lock number for ${p.point}`} placeholder="Lock / tag no." value={p.lock_no || ""} className="mt"
                        onChange={(e) => setPoints(points.map((x, j) => j === i ? { ...x, lock_no: e.target.value } : x))} />
                    </li>
                  ))}
                </ul>
                <button className="primary mt" type="submit" disabled={busy || points.some((p) => !p.locked || !p.lock_no)}>{t("issuePermit")}</button>
              </form>
            </RoleGate>
          )}

          {wo.status === "permit_issued" && mineOrPlanner && (
            <div className="card">
              <h2>{t("start")}</h2>
              <p className="muted small">Confirm the isolation is in place at the machine before starting.</p>
              <button className="primary" disabled={busy} onClick={() => act("start")}>{t("start")}</button>
            </div>
          )}

          {/* ---- checklist + completion (assigned technician) */}
          {wo.status === "in_progress" && (
            <div className="card">
              <h2>Checklist ({checklist.length - openItems}/{checklist.length})</h2>
              <ul className="checklist">
                {checklist.map((c, i) => (
                  <li key={i}>
                    <label>
                      <input type="checkbox" checked={c.done} disabled={busy || !mineOrPlanner} onChange={(e) => {
                        const done = e.target.checked;
                        setWo({ ...wo, checklist: checklist.map((x, j) => (j === i ? { ...x, done } : x)) }); // optimistic
                        act("checklist", { index: i, done });
                      }} />
                      <span>{c.item}{c.by && <span className="muted small"> - {c.by}</span>}</span>
                    </label>
                  </li>
                ))}
              </ul>
              <h3 className="mt">Parts used</h3>
              {used.map((u, i) => (
                <div className="row mt" key={i}>
                  <select aria-label="Part" value={u.part_no} onChange={(e) => setUsed(used.map((x, j) => j === i ? { ...x, part_no: e.target.value } : x))}>
                    {parts.map((p) => <option key={p.part_no} value={p.part_no}>{p.part_no} - {p.name} (stock {p.stock})</option>)}
                  </select>
                  <input aria-label="Quantity" type="number" min={1} style={{ width: 70 }} value={u.qty} onChange={(e) => setUsed(used.map((x, j) => j === i ? { ...x, qty: Number(e.target.value) } : x))} />
                  <button type="button" className="small ghost" onClick={() => setUsed(used.filter((_, j) => j !== i))} aria-label="Remove part">✕</button>
                </div>
              ))}
              <button type="button" className="small mt" onClick={() => setUsed([...used, { part_no: parts[0]?.part_no || "", qty: 1 }])}>+ part</button>
              <label className="field mt"><span>What was found and done</span>
                <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
              </label>
              <button className="primary mt" disabled={busy || openItems > 0 || notes.trim().length < 5}
                onClick={() => act("complete", { resolution_notes: notes, parts_used: used })}>{t("complete")}</button>
              {openItems > 0 && <p className="muted small">{openItems} checklist item(s) still open.</p>}
            </div>
          )}

          {wo.status === "done" && (
            <RoleGate role="planner">
              <div className="card">
                <h2>{t("verify")}</h2>
                <p className="muted small">Confirm the machine runs normally, then return it to service (removes locks).</p>
                <button className="primary" disabled={busy} onClick={() => act("verify")}>{t("verify")}</button>
              </div>
            </RoleGate>
          )}

          <Attachments wo={wo} onChange={load} />

          {!["done", "verified", "cancelled"].includes(wo.status) && (
            <RoleGate role="planner" silent>
              <div className="card">
                <h3>{t("cancel")}</h3>
                <div className="row">
                  <input aria-label="Reason" placeholder="Reason" value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} />
                  <button className="danger" disabled={busy || !cancelReason} onClick={() => act("cancel", { reason: cancelReason })}>{t("cancel")}</button>
                </div>
              </div>
            </RoleGate>
          )}
        </div>
      </div>
    </>
  );
}

function Attachments({ wo, onChange }: { wo: WorkOrder; onChange: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [caption, setCaption] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const atts = (wo.attachments || []) as unknown as Att[];
  return (
    <div className="card">
      <h2>Photos &amp; documents</h2>
      <div className="row wrap">
        {atts.map((a) => (
          <a key={a.id} href={authedUrl(`/api/work-orders/${wo.id}/attachments/${a.id}`)} target="_blank" rel="noreferrer" className="pill">
            {a.content_type?.startsWith("image/")
              // eslint-disable-next-line @next/next/no-img-element
              ? <img src={authedUrl(`/api/work-orders/${wo.id}/attachments/${a.id}`)} alt={a.caption || a.filename} style={{ height: 64, borderRadius: 4, display: "block" }} />
              : a.filename}
            <span className="muted small"> {a.caption || ""} - {a.uploaded_by}</span>
          </a>
        ))}
        {!atts.length && <span className="muted small">None yet. Before/after photos help the next technician.</span>}
      </div>
      <form className="row wrap mt" onSubmit={async (e) => {
        e.preventDefault();
        if (!file) return;
        const f = new FormData();
        f.append("file", file);
        f.append("caption", caption);
        try { await api.upload(`/api/work-orders/${wo.id}/attachments`, f); setFile(null); setCaption(""); onChange(); } catch (e) { setErr(e); }
      }}>
        <input type="file" accept="image/*,application/pdf,video/mp4" capture="environment" aria-label="Attachment" onChange={(e) => setFile(e.target.files?.[0] || null)} />
        <input placeholder="Caption" aria-label="Caption" value={caption} onChange={(e) => setCaption(e.target.value)} />
        <button type="submit" disabled={!file}>Upload</button>
      </form>
      <ErrorNote error={err} />
    </div>
  );
}
