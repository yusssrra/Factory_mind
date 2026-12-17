export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

const TOKEN_KEY = "fm_token";

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(t: string | null) {
  try {
    if (t) window.localStorage.setItem(TOKEN_KEY, t);
    else window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* private mode: token lives for this page only */
  }
}

export class ApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(`${status}: ${detail}`);
  }
}

function authHeaders(): Record<string, string> {
  const t = getToken();
  return t ? { Authorization: `Bearer ${t}` } : {};
}

function onUnauthorized() {
  setToken(null);
  if (typeof window !== "undefined" && !window.location.pathname.startsWith("/login")) {
    const next = encodeURIComponent(window.location.pathname + window.location.search);
    window.location.href = `/login?next=${next}`;
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const isForm = init?.body instanceof FormData;
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { ...(isForm ? {} : { "Content-Type": "application/json" }), ...authHeaders(), ...(init?.headers || {}) },
    cache: "no-store",
  });
  if (res.status === 401 && !path.startsWith("/api/auth/login")) onUnauthorized();
  if (!res.ok) {
    const text = await res.text();
    let detail = text;
    try {
      const j = JSON.parse(text);
      detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  const ct = res.headers.get("content-type") || "";
  return (ct.includes("application/json") ? res.json() : res.text()) as Promise<T>;
}

export const api = {
  get: <T>(p: string) => req<T>(p),
  post: <T>(p: string, body?: unknown) => req<T>(p, { method: "POST", body: body !== undefined ? JSON.stringify(body) : undefined }),
  patch: <T>(p: string, body: unknown) => req<T>(p, { method: "PATCH", body: JSON.stringify(body) }),
  put: <T>(p: string, body: unknown) => req<T>(p, { method: "PUT", body: JSON.stringify(body) }),
  del: <T>(p: string) => req<T>(p, { method: "DELETE" }),
  upload: <T>(p: string, form: FormData) => req<T>(p, { method: "POST", body: form }),
};

/** Download a protected file (reports, attachments) with the auth header and hand it to the browser. */
export async function download(path: string, filename: string) {
  const res = await fetch(`${API_URL}${path}`, { headers: authHeaders() });
  if (res.status === 401) return onUnauthorized();
  if (!res.ok) throw new ApiError(res.status, await res.text());
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

/** URL usable in <img src> / <audio src> for protected files (the API also accepts ?token=). */
export const authedUrl = (path: string) => `${API_URL}${path}${path.includes("?") ? "&" : "?"}token=${encodeURIComponent(getToken() || "")}`;

/** POST that returns Server-Sent Events (chat streaming). Calls onEvent(event, data) per event. */
export async function postSSE(path: string, body: unknown, onEvent: (event: string, data: unknown) => void, signal?: AbortSignal) {
  const res = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...authHeaders() },
    body: JSON.stringify(body),
    signal,
  });
  if (res.status === 401) return onUnauthorized();
  if (!res.ok || !res.body) throw new ApiError(res.status, await res.text());
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      let ev = "message";
      const data: string[] = [];
      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) ev = line.slice(6).trim();
        else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
      }
      if (data.length) {
        try {
          onEvent(ev, JSON.parse(data.join("\n")));
        } catch {
          onEvent(ev, data.join("\n"));
        }
      }
    }
  }
}

export type Role = "technician" | "planner" | "manager" | "admin";
export const ROLE_RANK: Record<Role, number> = { technician: 1, planner: 2, manager: 3, admin: 4 };

export type User = {
  username: string;
  full_name: string;
  role: Role;
  skills: string[];
  shift: string;
  email?: string;
  phone?: string;
  language?: string;
  notify_channels?: string[];
};

export type Asset = {
  id: string;
  name: string;
  asset_type: string;
  manufacturer: string;
  model: string;
  location: string;
  criticality: "low" | "medium" | "high";
  status: "running" | "warning" | "critical" | "down" | "maintenance";
  health_score: number;
  rul_days: number | null;
  rated_power_kw: number;
};

export type Alert = {
  id: number;
  asset_id: string;
  created_at: string;
  severity: "info" | "warning" | "critical";
  signal: string;
  message: string;
  anomaly_score: number;
  acknowledged: boolean;
  work_order_id: number | null;
  feedback?: string;
  method?: string;
  model_version?: string;
};

export type WorkOrder = {
  id: number;
  asset_id: string;
  title: string;
  description: string;
  probable_cause: string;
  steps: string;
  safety_notes: string;
  spare_parts: string;
  priority: "low" | "medium" | "high" | "urgent";
  status: "open" | "approved" | "permit_issued" | "in_progress" | "done" | "verified" | "cancelled";
  source: string;
  citations: string | { n: number; source: string; section: string; title: string }[];
  assigned_to: string;
  estimated_hours: number;
  created_at: string;
  resolution_notes: string;
  wo_type?: string;
  required_skill?: string;
  created_by?: string;
  due_date?: string | null;
  checklist?: { item: string; done: boolean; by?: string; at?: string }[];
  parts_used?: { part_no: string; qty: number }[];
  isolation_points?: { point: string; method?: string; locked: boolean; lock_no?: string }[];
  approved_by?: string;
  approved_at?: string | null;
  permit_no?: string;
  permit_issued_by?: string;
  started_at?: string | null;
  completed_at?: string | null;
  verified_by?: string;
  verified_at?: string | null;
  external_id?: string;
  attachments?: { id: number; filename: string; content_type: string; size: number; uploaded_by: string; kind?: string }[];
};

export const WO_FLOW: WorkOrder["status"][] = ["open", "approved", "permit_issued", "in_progress", "done", "verified"];

export type Reading = {
  ts: string;
  vibration_mm_s: number;
  temperature_c: number;
  current_a: number;
  pressure_bar: number;
  rpm: number;
};

export type Citation = {
  n: number;
  source: string;
  section: string;
  title: string;
  doc_type: string;
  snippet: string;
  score: number;
  page?: number | null;
};

export type ChatResponse = {
  answer: string;
  detected_language?: string;
  retrieval_query?: string;
  translation?: string;
  conversation_id?: number;
  message_id?: number;
  citations: Citation[];
  used_citations: number[];
  confidence: "high" | "medium" | "low" | "none";
  standalone_question: string;
  provider: string;
  model: string;
  graph?: { id: string; name: string; component: string; likelihood: number; matched: string[]; history: string[]; paths: string[]; procedure: string | null }[];
};

export const prettyType = (t: string) => t.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());

export const inr = (v: number | null | undefined) =>
  v === null || v === undefined ? "–" : "₹" + Math.round(v).toLocaleString("en-IN");

export const healthColor = (h: number | null | undefined) =>
  h === null || h === undefined ? "#3a4654" : h >= 80 ? "#3fb950" : h >= 60 ? "#d29922" : h >= 40 ? "#f0883e" : "#f85149";

export type RankedFM = {
  id: string;
  name: string;
  component: string;
  likelihood: number;
  matched: { symptom: string; name: string; weight: number; confidence: number; sources: string[]; detail: string }[];
  missing: { symptom: string; name: string; weight: number }[];
  history: string[];
  paths: string[];
  procedure: { name: string; sops: string[]; parts: { part_no: string; name: string; cost_inr: number; stock: number; lead_time_days: number }[] } | null;
};
