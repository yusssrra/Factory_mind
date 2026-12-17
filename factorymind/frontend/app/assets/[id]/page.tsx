"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import Waveform from "@/components/Waveform";
import { Badge, HealthBar, LineChart } from "@/components/ui";
import { Alert, api, Asset, prettyType, Reading, WorkOrder } from "@/lib/api";

type Detail = {
  asset: Asset;
  limits: Record<string, [number, number]>;
  alerts: Alert[];
  work_orders: WorkOrder[];
  history: { id: number; date: string; technician: string; issue: string; root_cause: string; action_taken: string; downtime_hours: number }[];
};

export default function AssetDetail() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<Detail | null>(null);
  const [tele, setTele] = useState<Reading[]>([]);
  const [hours, setHours] = useState(168);

  useEffect(() => {
    api.get<Detail>(`/api/assets/${id}`).then(setD);
  }, [id]);
  useEffect(() => {
    api.get<Reading[]>(`/api/assets/${id}/telemetry?hours=${hours}`).then(setTele);
  }, [id, hours]);

  if (!d) return <p className="muted">Loading…</p>;
  const a = d.asset;

  return (
    <>
      <div className="row between">
        <div>
          <h1>{a.id} · {a.name}</h1>
          <p className="sub">{prettyType(a.asset_type)} · {a.manufacturer} {a.model} · {a.rated_power_kw} kW · {a.location}</p>
        </div>
        <Link href={`/assistant?asset=${a.id}`}><button className="primary">Ask AI about this asset</button></Link>
      </div>

      <div className="grid g4">
        <div className="card kpi"><div className="label">Status</div><div className="value"><Badge v={a.status} /></div></div>
        <div className="card kpi"><div className="label">Health index</div><div className="value"><HealthBar value={a.health_score} /></div></div>
        <div className="card kpi"><div className="label">Predicted RUL</div><div className="value">{a.rul_days === null ? "stable" : `${a.rul_days} d`}</div></div>
        <div className="card kpi"><div className="label">Criticality</div><div className="value"><Badge v={a.criticality} /></div></div>
      </div>

      <div className="row mt">
        <h2 style={{ margin: 0 }}>Telemetry</h2>
        {[24, 72, 168, 336].map((h) => (
          <button key={h} className={hours === h ? "primary" : ""} onClick={() => setHours(h)}>{h < 48 ? `${h} h` : `${h / 24} d`}</button>
        ))}
      </div>
      <div className="grid g2 mt">
        <LineChart data={tele} field="vibration_mm_s" label="Vibration" unit="mm/s" limits={d.limits.vibration_mm_s} />
        <LineChart data={tele} field="temperature_c" label="Bearing temperature" unit="°C" limits={d.limits.temperature_c} />
        <LineChart data={tele} field="current_a" label="Motor current" unit="A" />
        <LineChart data={tele} field="pressure_bar" label="Pressure" unit="bar" />
      </div>

      <div className="grid g2 mt">
        <div className="card">
          <h2>Alerts</h2>
          {d.alerts.length === 0 && <p className="muted">None</p>}
          {d.alerts.map((al) => (
            <div key={al.id} className="src">
              <div className="row"><Badge v={al.severity} /><span className="muted">{new Date(al.created_at).toLocaleString()}</span>{al.acknowledged && <Badge v="none" label="closed" />}</div>
              <div className="x" style={{ marginTop: 4 }}>{al.message}</div>
            </div>
          ))}
        </div>
        <div className="card">
          <h2>Maintenance history</h2>
          <table>
            <thead><tr><th>Date</th><th>Issue → root cause</th><th>Downtime</th></tr></thead>
            <tbody>
              {d.history.map((h) => (
                <tr key={h.id}>
                  <td className="mono">{h.date}</td>
                  <td>{h.issue}<div className="muted">{h.root_cause}</div></td>
                  <td>{h.downtime_hours} h</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <Waveform assetId={d.asset.id} />
    </>
  );
}
