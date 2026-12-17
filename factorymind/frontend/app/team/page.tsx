"use client";

import { useEffect, useState } from "react";
import { Badge, ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

type Member = { username: string; full_name: string; role: string; skills: string; shift: string; phone: string; language: string;
  on_shift: boolean; open_work_orders: number; workload_hours: number };

const SHIFTS: Record<string, string> = { A: "06:00-14:00", B: "14:00-22:00", C: "22:00-06:00", General: "09:00-17:30" };

export default function TeamPage() {
  const { t } = useI18n();
  const [team, setTeam] = useState<Member[]>([]);
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => { api.get<Member[]>("/api/team").then(setTeam).catch(setErr); }, []);
  const techs = team.filter((m) => m.role === "technician");
  return (
    <>
      <h1>{t("team")}</h1>
      <p className="sub">Skills, shifts (plant time) and current workload. Assignment suggestions on a work order use the same data.</p>
      <ErrorNote error={err} />
      <div className="grid g4">
        <div className="card kpi"><div className="label">Technicians</div><div className="value">{techs.length}</div></div>
        <div className="card kpi"><div className="label">On shift now</div><div className="value">{techs.filter((m) => m.on_shift).length}</div></div>
        <div className="card kpi"><div className="label">Open jobs</div><div className="value">{team.reduce((a, m) => a + m.open_work_orders, 0)}</div></div>
        <div className="card kpi"><div className="label">Hours assigned</div><div className="value">{team.reduce((a, m) => a + m.workload_hours, 0).toFixed(1)}</div></div>
      </div>
      <div className="card mt table-wrap">
        <table>
          <thead><tr><th>Name</th><th>Role</th><th>Skills</th><th>Shift</th><th>Now</th><th>Open jobs</th><th>Hours</th><th>{t("language")}</th></tr></thead>
          <tbody>
            {team.map((m) => (
              <tr key={m.username}>
                <td><b>{m.full_name || m.username}</b><div className="muted small">{m.username}{m.phone ? ` · ${m.phone}` : ""}</div></td>
                <td>{m.role}</td>
                <td>{(m.skills || "").split(",").filter(Boolean).map((s) => <span key={s} className="pill">{s}</span>)}</td>
                <td>{m.shift} <span className="muted small">{SHIFTS[m.shift] || ""}</span></td>
                <td>{m.on_shift ? <Badge v="running" label="on shift" /> : <Badge v="none" label="off" />}</td>
                <td>{m.open_work_orders}</td><td>{m.workload_hours}</td><td>{m.language}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
