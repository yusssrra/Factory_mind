"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui";
import { SpeakButton, VoiceInput } from "@/components/Voice";
import { api, postSSE, type Asset, type ChatResponse, type Citation } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

type Msg = { role: "user" | "assistant"; content: string; meta?: ChatResponse; feedback?: number };

const LANGS: [string, string][] = [
  ["en", "English"], ["hi", "हिन्दी"], ["ml", "മലയാളം"], ["ta", "தமிழ்"], ["te", "తెలుగు"],
  ["kn", "ಕನ್ನಡ"], ["mr", "मराठी"], ["bn", "বাংলা"], ["gu", "ગુજરાતી"],
];

const SUGGESTIONS = [
  "Pump is vibrating heavily and the bearing is hot. What should I check?",
  "How much grease goes into the 6309 DE bearing?",
  "Compressor discharge temperature is 97 °C - probable causes?",
  "What are the LOTO steps before opening a pump?",
  "Motor keeps tripping on overload. What to do?",
];

function Answer({ text, onCite }: { text: string; onCite: (n: number) => void }) {
  const parts = text.split(/(\[\d+\])/g);
  return (
    <>
      {parts.map((p, i) => {
        const m = p.match(/^\[(\d+)\]$/);
        if (m) return <button key={i} type="button" className="cite ghost small" style={{ padding: 0, border: 0, minHeight: 0 }} aria-label={`Show source ${m[1]}`} onClick={() => onCite(Number(m[1]))}>{p}</button>;
        // minimal **bold** support
        return p.split(/(\*\*[^*]+\*\*)/g).map((s, j) =>
          s.startsWith("**") ? <b key={`${i}-${j}`}>{s.slice(2, -2)}</b> : <span key={`${i}-${j}`}>{s}</span>);
      })}
    </>
  );
}

type Conv = { id: number; title: string; updated_at: string; asset_id: string };
type Stored = { id: number; role: "user" | "assistant"; content: string; meta: ChatResponse; feedback: number };

function Assistant() {
  const params = useSearchParams();
  const { t, lang: uiLang } = useI18n();
  const [assets, setAssets] = useState<Asset[]>([]);
  const [assetId, setAssetId] = useState(params.get("asset") ?? "");
  const [lang, setLang] = useState("auto");
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [sources, setSources] = useState<{ cites: Citation[]; used: number[] } | null>(null);
  const [graph, setGraph] = useState<ChatResponse["graph"]>([]);
  const [focus, setFocus] = useState<number | null>(null);
  const [convs, setConvs] = useState<Conv[]>([]);
  const [convId, setConvId] = useState<number | null>(null);
  const [streaming, setStreaming] = useState(true);
  const end = useRef<HTMLDivElement>(null);
  const abort = useRef<AbortController | null>(null);

  const loadConvs = useCallback(() => api.get<Conv[]>("/api/conversations").then(setConvs).catch(() => {}), []);
  useEffect(() => { api.get<Asset[]>("/api/assets").then(setAssets).catch(() => {}); loadConvs(); }, [loadConvs]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs]);

  async function openConv(id: number) {
    const r = await api.get<{ messages: Stored[] }>(`/api/conversations/${id}`);
    setConvId(id);
    setMsgs(r.messages.map((m) => ({ role: m.role, content: m.content, meta: m.role === "assistant" ? { ...m.meta, message_id: m.id } as ChatResponse : undefined, feedback: m.feedback })));
    const last = [...r.messages].reverse().find((m) => m.role === "assistant");
    setSources(last ? { cites: last.meta.citations || [], used: last.meta.used_citations || [] } : null);
    setGraph(last?.meta.graph || []);
  }

  function newConv() {
    abort.current?.abort();
    setConvId(null);
    setMsgs([]);
    setSources(null);
    setGraph([]);
  }

  async function send(q: string) {
    if (!q.trim() || busy) return;
    setMsgs((m) => [...m, { role: "user", content: q }]);
    setInput("");
    setBusy(true);
    const body = { question: q, asset_id: assetId || null, language: lang, conversation_id: convId };
    try {
      if (!streaming) {
        const r = await api.post<ChatResponse>("/api/chat", body);
        setMsgs((m) => [...m, { role: "assistant", content: r.answer, meta: r }]);
        setSources({ cites: r.citations, used: r.used_citations });
        setGraph(r.graph ?? []);
        if (r.conversation_id) setConvId(r.conversation_id);
      } else {
        abort.current = new AbortController();
        let meta: ChatResponse | null = null;
        setMsgs((m) => [...m, { role: "assistant", content: "" }]);
        await postSSE("/api/chat/stream", body, (ev, data) => {
          if (ev === "meta") {
            meta = { ...(data as ChatResponse), answer: "" };
            setSources({ cites: meta.citations, used: meta.used_citations });
            setGraph(meta.graph ?? []);
            if (meta.conversation_id) setConvId(meta.conversation_id);
          } else if (ev === "delta") {
            setMsgs((m) => { const c = [...m]; const last = c[c.length - 1]; c[c.length - 1] = { ...last, content: last.content + String(data) }; return c; });
          } else if (ev === "done") {
            const d = data as { message_id: number; used_citations: number[]; provider: string; model: string };
            setMsgs((m) => { const c = [...m]; const last = c[c.length - 1];
              c[c.length - 1] = { ...last, meta: { ...(meta as ChatResponse), message_id: d.message_id, used_citations: d.used_citations, provider: d.provider, model: d.model } }; return c; });
            setSources((s) => s ? { ...s, used: d.used_citations } : s);
          }
        }, abort.current.signal);
      }
      setFocus(null);
      loadConvs();
    } catch (e) {
      if ((e as Error).name !== "AbortError") setMsgs((m) => [...m, { role: "assistant", content: `Error: ${e}` }]);
    } finally {
      setBusy(false);
    }
  }

  async function rate(i: number, rating: number) {
    const m = msgs[i];
    const id = m.meta?.message_id;
    if (!id) return;
    const comment = rating < 0 ? window.prompt("What was wrong? (optional)") || "" : "";
    await api.post(`/api/chat/messages/${id}/feedback`, { rating, comment });
    setMsgs((all) => all.map((x, j) => (j === i ? { ...x, feedback: rating } : x)));
  }

  const langName = (c?: string) => LANGS.find(([k]) => k === c)?.[1] || c;

  return (
    <>
      <div className="row between wrap">
        <div>
          <h1>{t("assistant")}</h1>
          <p className="sub">Answers grounded in OEM manuals, plant SOPs and past work orders. Ask in any of 9 languages.</p>
        </div>
        <div className="row wrap">
          <select value={assetId} onChange={(e) => setAssetId(e.target.value)} aria-label="Asset context">
            <option value="">All equipment</option>
            {assets.map((a) => <option key={a.id} value={a.id}>{a.id} - {a.name}</option>)}
          </select>
          <select value={lang} onChange={(e) => setLang(e.target.value)} aria-label="Answer language">
            <option value="auto">Answer in my question&apos;s language</option>
            {LANGS.map(([c, n]) => <option key={c} value={c}>{n}</option>)}
          </select>
          <label className="row small"><input type="checkbox" checked={streaming} onChange={(e) => setStreaming(e.target.checked)} /> stream</label>
        </div>
      </div>

      <div className="chat with-history">
        <nav className="card" aria-label="Conversation history">
          <button className="primary" style={{ width: "100%" }} onClick={newConv}>+ New chat</button>
          <div className="history mt">
            {convs.map((c) => (
              <button key={c.id} className={c.id === convId ? "active" : ""} aria-current={c.id === convId ? "true" : undefined}
                onClick={() => openConv(c.id)} title={c.title}>{c.title || `Chat ${c.id}`}</button>
            ))}
            {!convs.length && <span className="muted small">No saved chats yet.</span>}
          </div>
        </nav>
        <div className="card" style={{ display: "flex", flexDirection: "column", minHeight: 0 }}>
          <div className="msgs" style={{ flex: 1 }} aria-live="polite">
            {msgs.length === 0 && (
              <>
                <p className="muted">Ask anything about your machines. Pick an asset to include its live sensor data and open alerts.</p>
                <div className="chips">{SUGGESTIONS.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}</div>
              </>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={`msg ${m.role}`}>
                {m.role === "assistant" ? <Answer text={m.content || "…"} onCite={(n) => { if (m.meta) setSources({ cites: m.meta.citations, used: m.meta.used_citations }); setFocus(n); }} /> : m.content}
                {m.meta && (
                  <div className="row wrap muted" style={{ marginTop: 8, fontSize: 11 }}>
                    <Badge v={m.meta.confidence === "high" ? "high-conf" : m.meta.confidence} label={`${m.meta.confidence} confidence`} />
                    <span>{m.meta.provider}{m.meta.model && m.meta.model !== "none" ? ` · ${m.meta.model}` : ""}</span>
                    {m.meta.detected_language && m.meta.detected_language !== "en" && (
                      <span title={`searched as: ${m.meta.retrieval_query}`}>{langName(m.meta.detected_language)} → searched in English ({m.meta.translation})</span>
                    )}
                    <SpeakButton text={m.content} lang={m.meta.detected_language && m.meta.detected_language !== "en" ? m.meta.detected_language : uiLang === "en" ? undefined : uiLang} />
                    {m.meta.message_id && (
                      <span className="row" role="group" aria-label="Rate this answer">
                        <button className="small ghost" aria-pressed={m.feedback === 1} aria-label="Helpful" onClick={() => rate(i, 1)}>👍</button>
                        <button className="small ghost" aria-pressed={m.feedback === -1} aria-label="Not helpful" onClick={() => rate(i, -1)}>👎</button>
                      </span>
                    )}
                  </div>
                )}
              </div>
            ))}
            {busy && !streaming && <div className="msg assistant muted">Searching manuals and work history…</div>}
            <div ref={end} />
          </div>
          <form className="composer" onSubmit={(e) => { e.preventDefault(); send(input); }}>
            <label htmlFor="q" className="sr-only">{t("ask")}</label>
            <textarea id="q" value={input} placeholder={t("ask")}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(input); } }} />
            <VoiceInput onText={(tx) => setInput((x) => (x ? x + " " : "") + tx)} disabled={busy} />
            {busy && streaming
              ? <button type="button" onClick={() => abort.current?.abort()}>Stop</button>
              : <button className="primary" type="submit" disabled={busy}>{t("send")}</button>}
          </form>
        </div>

        <aside className="card" style={{ overflowY: "auto" }} aria-label="Sources">
          {graph && graph.length > 0 && (
            <>
              <h2>Knowledge-graph reasoning</h2>
              {graph.slice(0, 3).map((g) => (
                <div key={g.id} className="src">
                  <div className="row between"><span className="t">{g.name}</span><span>{(g.likelihood * 100).toFixed(0)}%</span></div>
                  <div className="bar" style={{ margin: "6px 0" }}><div style={{ width: `${g.likelihood * 100}%` }} /></div>
                  <div className="s">{g.component} · evidence: {g.matched.join(", ")}{g.history.length ? ` · seen ${g.history.join(", ")}` : ""}</div>
                  {g.procedure && <div className="x">Fix: {g.procedure}</div>}
                </div>
              ))}
            </>
          )}
          <h2>Sources</h2>
          {!sources && <p className="muted">Retrieved passages appear here.</p>}
          {sources?.cites.length === 0 && <p className="muted">Nothing relevant found in the knowledge base.</p>}
          {sources?.cites.map((c) => (
            <div key={c.n} className={`src ${sources.used.includes(c.n) || focus === c.n ? "used" : ""}`}
              style={focus === c.n ? { boxShadow: "0 0 0 2px var(--accent)" } : undefined}>
              <div className="row between"><span className="t">[{c.n}] {c.title}</span><Badge v="none" label={c.doc_type} /></div>
              <div className="s">{c.section}{c.page ? ` · p.${c.page}` : ""} · score {c.score}</div>
              <div className="x">{c.snippet}</div>
            </div>
          ))}
        </aside>
      </div>
    </>
  );
}

export default function AssistantPage() {
  return <Suspense><Assistant /></Suspense>;
}
