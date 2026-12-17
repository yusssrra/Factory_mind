"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, getToken, ROLE_RANK, setToken, type Role, type User } from "@/lib/api";

type RawUser = Omit<User, "skills"> & { skills: string | string[] };
type Ctx = {
  user: User | null;
  ready: boolean;
  login: (username: string, password: string) => Promise<User>;
  logout: () => void;
  can: (role: Role) => boolean;
  refresh: () => Promise<void>;
};

const AuthCtx = createContext<Ctx>({
  user: null, ready: false, login: async () => { throw new Error("no provider"); }, logout: () => {}, can: () => false, refresh: async () => {},
});

const norm = (u: RawUser): User => ({ ...u, skills: Array.isArray(u.skills) ? u.skills : (u.skills || "").split(",").filter(Boolean) });

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);

  const refresh = useCallback(async () => {
    if (!getToken()) {
      setUser(null);
      setReady(true);
      return;
    }
    try {
      setUser(norm(await api.get<RawUser>("/api/auth/me")));
    } catch {
      setUser(null);
    } finally {
      setReady(true);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const login = useCallback(async (username: string, password: string) => {
    const r = await api.post<{ access_token: string; user: RawUser }>("/api/auth/login", { username, password });
    setToken(r.access_token);
    const u = norm(r.user);
    setUser(u);
    return u;
  }, []);

  const logout = useCallback(() => {
    setToken(null);
    setUser(null);
    window.location.href = "/login";
  }, []);

  const can = useCallback((role: Role) => !!user && ROLE_RANK[user.role] >= ROLE_RANK[role], [user]);

  return <AuthCtx.Provider value={{ user, ready, login, logout, can, refresh }}>{children}</AuthCtx.Provider>;
}

export const useAuth = () => useContext(AuthCtx);

/** Renders children only for users with at least `role`; otherwise a short notice (or nothing with `silent`). */
export function RoleGate({ role, children, silent }: { role: Role; children: React.ReactNode; silent?: boolean }) {
  const { can } = useAuth();
  if (can(role)) return <>{children}</>;
  return silent ? null : <p className="muted">This needs the {role} role or higher.</p>;
}
