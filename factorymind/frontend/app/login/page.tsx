"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { useAuth } from "@/lib/auth";
import { LANGS, useI18n, type Lang } from "@/lib/i18n";

function LoginForm() {
  const { login } = useAuth();
  const { t, lang, setLang } = useI18n();
  const router = useRouter();
  const params = useSearchParams();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const u = await login(username.trim(), password);
      if (u.language && u.language in { en: 1, hi: 1, mr: 1, ml: 1, ta: 1, te: 1, kn: 1, bn: 1, gu: 1 }) setLang(u.language as Lang);
      const next = params.get("next");
      router.replace(next && next.startsWith("/") && !next.startsWith("//") ? next : u.role === "technician" ? "/work-orders?mine=1" : "/");
    } catch (e) {
      setErr(e instanceof Error && e.message.startsWith("429") ? "Too many attempts - wait a minute." : "Wrong username or password.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card login-card">
      <div className="brand"><div className="logo" aria-hidden="true">F</div> FactoryMind</div>
      <h1>{t("login")}</h1>
      <form onSubmit={submit}>
        <label>
          <span>{t("username")}</span>
          <input autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
        </label>
        <label>
          <span>{t("password")}</span>
          <input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
        </label>
        {err && <p className="error" role="alert">{err}</p>}
        <button className="primary" type="submit" disabled={busy}>{busy ? "…" : t("login")}</button>
        <label>
          <span>{t("language")}</span>
          <select value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
            {LANGS.map((l) => <option key={l.code} value={l.code}>{l.name}</option>)}
          </select>
        </label>
      </form>
      <p className="muted small mt">Demo accounts are listed in data/users.json - change their passwords before real use.</p>
    </div>
  );
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginForm />
    </Suspense>
  );
}
