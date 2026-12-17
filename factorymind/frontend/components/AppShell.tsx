"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import Nav from "@/components/Nav";
import { AuthProvider, useAuth } from "@/lib/auth";
import { I18nProvider, useI18n } from "@/lib/i18n";

function Guard({ children }: { children: React.ReactNode }) {
  const { user, ready } = useAuth();
  const path = usePathname();
  const router = useRouter();
  const { t } = useI18n();
  const [online, setOnline] = useState(true);
  const [menuOpen, setMenuOpen] = useState(false);
  const isLogin = path.startsWith("/login");

  useEffect(() => {
    if (ready && !user && !isLogin) router.replace(`/login?next=${encodeURIComponent(path)}`);
  }, [ready, user, isLogin, path, router]);

  useEffect(() => {
    setMenuOpen(false);
  }, [path]);

  useEffect(() => {
    const up = () => setOnline(navigator.onLine);
    up();
    window.addEventListener("online", up);
    window.addEventListener("offline", up);
    if ("serviceWorker" in navigator && process.env.NODE_ENV === "production") {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    return () => {
      window.removeEventListener("online", up);
      window.removeEventListener("offline", up);
    };
  }, []);

  if (isLogin) return <main id="main" className="login-main">{children}</main>;
  if (!ready || !user) return <main id="main" className="center muted" aria-busy="true">Loading…</main>;
  return (
    <div className={`shell ${menuOpen ? "menu-open" : ""}`}>
      <a href="#main" className="skip-link">{t("skipToContent")}</a>
      <button className="menu-toggle" aria-expanded={menuOpen} aria-controls="side-nav" onClick={() => setMenuOpen((o) => !o)}>
        ☰ <span className="sr-only">{t("menu")}</span>
      </button>
      <Nav />
      <main id="main" tabIndex={-1}>
        {!online && <div className="offline-banner" role="status">{t("offline")}</div>}
        {children}
      </main>
    </div>
  );
}

export default function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <I18nProvider>
      <AuthProvider>
        <Guard>{children}</Guard>
      </AuthProvider>
    </I18nProvider>
  );
}
