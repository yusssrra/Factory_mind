"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api, type Role } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { LANGS, useI18n, type Key, type Lang } from "@/lib/i18n";

const LINKS: { href: string; key: Key; role: Role }[] = [
  { href: "/", key: "dashboard", role: "technician" },
  { href: "/work-orders", key: "workOrders", role: "technician" },
  { href: "/assistant", key: "assistant", role: "technician" },
  { href: "/troubleshoot", key: "troubleshoot", role: "technician" },
  { href: "/twin", key: "twin", role: "technician" },
  { href: "/assets", key: "assets", role: "technician" },
  { href: "/pm", key: "pm", role: "technician" },
  { href: "/inventory", key: "inventory", role: "technician" },
  { href: "/graph", key: "graph", role: "technician" },
  { href: "/knowledge", key: "knowledge", role: "technician" },
  { href: "/team", key: "team", role: "planner" },
  { href: "/reports", key: "reports", role: "planner" },
  { href: "/costs", key: "costs", role: "planner" },
  { href: "/models", key: "models", role: "planner" },
  { href: "/admin", key: "admin", role: "admin" },
];

type Health = { llm: { provider: string; model: string }; embeddings: string; indexed_chunks: number };

export default function Nav() {
  const path = usePathname();
  const { user, can, logout } = useAuth();
  const { t, lang, setLang } = useI18n();
  const [h, setH] = useState<Health | null>(null);
  const [err, setErr] = useState(false);
  const [unread, setUnread] = useState(0);

  useEffect(() => {
    api.get<Health>("/api/health").then(setH).catch(() => setErr(true));
    const poll = () =>
      api.get<{ read: boolean }[]>("/api/notifications?unread_only=true").then((n) => setUnread(n.filter((x) => !x.read).length)).catch(() => {});
    poll();
    const id = setInterval(poll, 30000);
    return () => clearInterval(id);
  }, []);

  const active = (href: string) => (href === "/" ? path === "/" : path.startsWith(href));

  return (
    <aside className="side" id="side-nav" aria-label="Sidebar">
      <div className="brand">
        <div className="logo" aria-hidden="true">F</div> FactoryMind
      </div>
      <nav className="nav" aria-label="Main navigation">
        {LINKS.filter((l) => can(l.role)).map((l) => (
          <Link key={l.href} href={l.href} className={active(l.href) ? "active" : ""} aria-current={active(l.href) ? "page" : undefined}>
            {t(l.key)}
          </Link>
        ))}
        <Link href="/notifications" className={active("/notifications") ? "active" : ""} aria-current={active("/notifications") ? "page" : undefined}>
          {t("notifications")}
          {unread > 0 && <span className="badge-count" aria-label={`${unread} unread`}>{unread}</span>}
        </Link>
      </nav>
      <div className="foot">
        <label className="lang">
          <span>{t("language")}</span>
          <select value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
            {LANGS.map((l) => (
              <option key={l.code} value={l.code}>{l.name}</option>
            ))}
          </select>
        </label>
        {user && (
          <div className="me">
            <div><b>{user.full_name || user.username}</b></div>
            <div className="muted">{user.role}{user.shift ? ` · shift ${user.shift}` : ""}</div>
            <button className="btn ghost small" onClick={logout}>{t("logout")}</button>
          </div>
        )}
        {err && <span className="error">API offline</span>}
        {h && (
          <div className="muted small">
            LLM: {h.llm.provider}{h.llm.model !== "none" ? ` (${h.llm.model})` : ""} · {h.indexed_chunks} chunks
          </div>
        )}
      </div>
    </aside>
  );
}
