"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ErrorNote } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { useI18n } from "@/lib/i18n";

type N = { id: number; ts: string; title: string; body: string; link: string; read: boolean; severity?: string;
  channels: { channel: string; status: string; error?: string }[] };

function urlB64ToUint8Array(b64: string) {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)));
}

const CHANNELS = ["inapp", "push", "email", "sms", "whatsapp"];

export default function NotificationsPage() {
  const { t } = useI18n();
  const { user, refresh } = useAuth();
  const [items, setItems] = useState<N[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [pushState, setPushState] = useState("");
  const [available, setAvailable] = useState<Record<string, boolean>>({});

  const load = useCallback(() => {
    api.get<N[]>("/api/notifications").then(setItems).catch(setErr);
    api.get<Record<string, boolean>>("/api/notifications/channels").then(setAvailable).catch(() => {});
  }, []);
  useEffect(load, [load]);

  async function enablePush() {
    try {
      if (!("serviceWorker" in navigator) || !("PushManager" in window)) return setPushState("This browser does not support push notifications.");
      const perm = await Notification.requestPermission();
      if (perm !== "granted") return setPushState("Permission was not granted.");
      const reg = await navigator.serviceWorker.register("/sw.js");
      await navigator.serviceWorker.ready;
      const { key } = await api.get<{ key: string }>("/api/push/vapid-public-key");
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlB64ToUint8Array(key) });
      await api.post("/api/push/subscribe", sub.toJSON());
      setPushState("Push notifications are on for this device.");
    } catch (e) {
      setPushState(`Could not enable push: ${e}`);
    }
  }

  const [contact, setContact] = useState({ email: "", phone: "" });
  const [saved, setSaved] = useState(false);
  useEffect(() => { if (user) setContact({ email: user.email || "", phone: user.phone || "" }); }, [user]);
  return (
    <>
      <div className="row between wrap">
        <div>
          <h1>{t("notifications")}</h1>
          <p className="sub">Alerts, assignments, approvals and reorder requests. Unacknowledged critical alerts escalate to managers, then admins.</p>
        </div>
        <div className="row wrap">
          <button onClick={async () => { await api.post("/api/notifications/read-all"); load(); }}>Mark all read</button>
          <button onClick={enablePush}>Enable push on this device</button>
          <button onClick={async () => { await api.post("/api/notifications/test"); load(); }}>Send test</button>
        </div>
      </div>
      {pushState && <p className="banner" role="status">{pushState}</p>}
      <ErrorNote error={err} />
      <div className="grid g2">
        <div className="card">
          <h2>Inbox</h2>
          {items.map((n) => (
            <div key={n.id} className={`notif ${n.read ? "" : "unread"}`}>
              <div className="row between">
                <span className="title">{n.title}</span>
                <span className="muted small">{new Date(n.ts).toLocaleString()}</span>
              </div>
              <div className="small">{n.body}</div>
              <div className="row small mt">
                {n.link && <Link className="cite" href={n.link} onClick={() => api.post(`/api/notifications/${n.id}/read`)}>Open</Link>}
                {!n.read && <button className="small ghost" onClick={async () => { await api.post(`/api/notifications/${n.id}/read`); load(); }}>Mark read</button>}
                <span className="muted">{n.channels.map((c) => `${c.channel}: ${c.status}`).join(", ")}</span>
              </div>
            </div>
          ))}
          {!items.length && <p className="muted">Nothing yet.</p>}
        </div>
        <form className="card" onSubmit={async (e) => {
          e.preventDefault();
          try { await api.patch("/api/auth/me", contact); setSaved(true); refresh(); } catch (er) { setErr(er); }
        }}>
          <h2>My contact details</h2>
          <p className="muted small">Alerts for your machines and assignments are sent to these. Channels the server has not configured are skipped.</p>
          <div className="form-grid">
            <label className="field"><span>E-mail</span><input type="email" value={contact.email} onChange={(e) => { setContact({ ...contact, email: e.target.value }); setSaved(false); }} /></label>
            <label className="field"><span>Mobile (+91…)</span><input type="tel" value={contact.phone} onChange={(e) => { setContact({ ...contact, phone: e.target.value }); setSaved(false); }} /></label>
          </div>
          <button className="mt" type="submit">{t("save")}</button> {saved && <span className="muted small" role="status">Saved</span>}
          <h3 className="mt">Server channels</h3>
          <div className="row wrap">
            {CHANNELS.map((c) => <span key={c} className="pill">{c}: {available[c] ? "on" : "not configured"}</span>)}
          </div>
        </form>
      </div>
    </>
  );
}
