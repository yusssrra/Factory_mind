"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Badge, HealthBar, rowProps } from "@/components/ui";
import { api, Asset, prettyType } from "@/lib/api";

export default function AssetsPage() {
  const router = useRouter();
  const [assets, setAssets] = useState<Asset[]>([]);
  const [err, setErr] = useState("");
  useEffect(() => { api.get<Asset[]>("/api/assets").then(setAssets).catch((e) => setErr(String(e))); }, []);

  return (
    <>
      <h1>Assets</h1>
      <p className="sub">Equipment register with live health index and remaining-useful-life prediction</p>
      {err && <p className="error">{err}</p>}
      <div className="card">
        <table>
          <thead>
            <tr><th>ID</th><th>Name</th><th>Type</th><th>Location</th><th>Criticality</th><th>Status</th><th>Health</th><th>RUL</th></tr>
          </thead>
          <tbody>
            {assets.map((a) => (
              <tr key={a.id} {...rowProps(() => router.push(`/assets/${a.id}`))}>
                <td><Link href={`/assets/${a.id}`}><b>{a.id}</b></Link></td>
                <td>{a.name}<div className="muted">{a.manufacturer} {a.model}</div></td>
                <td>{prettyType(a.asset_type)}</td>
                <td className="muted">{a.location}</td>
                <td><Badge v={a.criticality} /></td>
                <td><Badge v={a.status} /></td>
                <td><HealthBar value={a.health_score} /></td>
                <td>{a.rul_days === null ? <span className="muted">stable</span> : `${a.rul_days} d`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
