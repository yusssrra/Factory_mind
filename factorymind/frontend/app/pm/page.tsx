"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { RoleGate } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

type Ev = { date: string; plan_id: number; asset_id: string; title: string; overdue: boolean; estimated_hours: number };
type Plan = { id: number; asset_id: string; title: string; interval_days: number; last_done: string; next_due: string; estimated_hours: number;
  required_skill: string; active: boolean; checklist: string[]; source: string };

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

export default function PMPage() {
  const { t } = useI18n();
  const [month, setMonth] = useState(() => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1); });
  const [events, setEvents] = useState<Ev[]>([]);
  const [plans, setPlans] = useState<Plan[]>([]);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState<unknown>(null);

  const load = useCallback(() => {
    const start = new Date(month.getFullYear(), month.getMonth(), 1 - ((month.getDay() + 6) % 7));
    api.get<Ev[]>(`/api/pm/calendar?start=${iso(start)}&days=42`).then(setEvents).catch(setErr);
    api.get<Plan[]>("/api/pm/plans").then(setPlans).catch(setErr);
  }, [month]);
  useEffect(load, [load]);

  const days = useMemo(() => {
    const first = new Date(month);
    const offset = (first.getDay() + 6) % 7; // Monday first
    const cells: { date: Date; inMonth: boolean }[] = [];
    for (let i = -offset; i < 42 - offset; i++) {
      const d = new Date(month.getFullYear(), month.getMonth(), 1 + i);
      cells.push({ date: d, inMonth: d.getMonth() === month.getMonth() });
    }
    return cells;
  }, [month]);
  const byDay = useMemo(() => {
    const m: Record<string, Ev[]> = {};
    events.forEach((e) => (m[e.date] ||= []).push(e));
    return m;
  }, [events]);
  const today = iso(new Date());

  return (
    <>
      <div className="row between wrap">
        <div>
          <h1>{t("pm")}</h1>
          <p className="sub">Preventive maintenance plans from the OEM manuals. Jobs due within the lead time (PM_LEAD_DAYS) become work orders automatically.</p>
        </div>
        <div className="row">
          <button onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))} aria-label="Previous month">‹</button>
          <b aria-live="polite">{month.toLocaleString(undefined, { month: "long", year: "numeric" })}</b>
          <button onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))} aria-label="Next month">›</button>
          <RoleGate role="planner" silent>
            <button className="primary" onClick={async () => {
              const r = await api.post<unknown[]>("/api/pm/generate");
              setMsg(`${r.length} work order(s) created`);
              load();
            }}>Generate due work orders</button>
          </RoleGate>
        </div>
      </div>
      {msg && <p className="banner ok" role="status">{msg}</p>}
      <ErrorNote error={err} />
      <div className="cal">
        {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => <div key={d} className="dow" aria-hidden="true">{d}</div>)}
        {days.map(({ date, inMonth }) => {
          const k = iso(date);
          const ev = byDay[k] || [];
          return (
            <div key={k} className={`day ${inMonth ? "" : "other"} ${k === today ? "today" : ""} ${!ev.length ? "empty" : ""}`}>
              <div className="n"><span aria-hidden="true">{date.getDate()}</span><span className="sr-only">{date.toDateString()}{ev.length ? `, ${ev.length} job(s)` : ""}</span></div>
              {ev.slice(0, 4).map((e, i) => (
                <span key={i} className={`ev ${e.overdue ? "overdue" : ""}`} title={`${e.asset_id}: ${e.title} (${e.estimated_hours} h)`}>
                  {e.asset_id} {e.title}
                </span>
              ))}
              {ev.length > 4 && <span className="muted">+{ev.length - 4} more</span>}
            </div>
          );
        })}
      </div>

      <div className="card mt table-wrap">
        <h2>Plans</h2>
        <table>
          <thead><tr><th>{t("asset")}</th><th>Task</th><th>Every</th><th>Last done</th><th>Next due</th><th>Hours</th><th>Skill</th><th>Source</th><th>Active</th></tr></thead>
          <tbody>
            {plans.map((p) => (
              <tr key={p.id}>
                <td><Link className="cite" href={`/assets/${p.asset_id}`}>{p.asset_id}</Link></td>
                <td>{p.title}<div className="muted small">{p.checklist.slice(0, 2).join(" · ")}{p.checklist.length > 2 ? " …" : ""}</div></td>
                <td>{p.interval_days} d</td><td>{p.last_done}</td>
                <td className={p.next_due < today ? "error" : ""}>{p.next_due}</td>
                <td>{p.estimated_hours}</td><td>{p.required_skill}</td><td className="muted small">{p.source}</td>
                <td>
                  <RoleGate role="planner" silent>
                    <input type="checkbox" aria-label={`Plan ${p.title} active`} checked={p.active}
                      onChange={async (e) => { await api.patch(`/api/pm/plans/${p.id}`, { active: e.target.checked }); load(); }} />
                  </RoleGate>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
