"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

type SR = { lang: string; interimResults: boolean; continuous: boolean; start: () => void; stop: () => void;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null; onend: (() => void) | null; onerror: (() => void) | null };

/** Speech input: the browser's speech recognition where available (Chrome/Edge/Android, many Indian languages);
 *  otherwise records audio and sends it to the server's speech-to-text (/api/stt). */
export function VoiceInput({ onText, disabled }: { onText: (t: string) => void; disabled?: boolean }) {
  const { t, speechLang } = useI18n();
  const [state, setState] = useState<"idle" | "listening" | "recording" | "sending">("idle");
  const [err, setErr] = useState("");
  const rec = useRef<SR | null>(null);
  const media = useRef<MediaRecorder | null>(null);

  function browserSR(): SR | null {
    const w = window as unknown as { SpeechRecognition?: new () => SR; webkitSpeechRecognition?: new () => SR };
    const C = w.SpeechRecognition || w.webkitSpeechRecognition;
    return C ? new C() : null;
  }

  async function start() {
    setErr("");
    const sr = browserSR();
    if (sr) {
      sr.lang = speechLang;
      sr.interimResults = false;
      sr.continuous = false;
      sr.onresult = (e) => onText(Array.from(e.results).map((r) => r[0].transcript).join(" "));
      sr.onend = () => setState("idle");
      sr.onerror = () => { setState("idle"); setErr("Speech not recognised - try again or type."); };
      rec.current = sr;
      sr.start();
      setState("listening");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const mr = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      mr.ondataavailable = (e) => chunks.push(e.data);
      mr.onstop = async () => {
        stream.getTracks().forEach((tr) => tr.stop());
        setState("sending");
        const f = new FormData();
        f.append("audio", new File(chunks, "speech.webm", { type: mr.mimeType || "audio/webm" }));
        f.append("language", speechLang.split("-")[0]);
        try {
          const r = await api.upload<{ text: string | null; engine: string }>("/api/stt", f);
          if (r.text) onText(r.text);
          else setErr(`No speech-to-text available on the server (${r.engine}).`);
        } catch (e) {
          setErr(String(e));
        } finally {
          setState("idle");
        }
      };
      media.current = mr;
      mr.start();
      setState("recording");
    } catch {
      setErr("Microphone not available.");
    }
  }

  function stop() {
    rec.current?.stop();
    media.current?.stop();
  }

  const active = state === "listening" || state === "recording";
  return (
    <span className="row">
      <button type="button" onClick={active ? stop : start} disabled={disabled || state === "sending"} aria-pressed={active}
        aria-label={active ? "Stop voice input" : t("speak")} title={t("speak")}>
        {active ? "■" : "🎤"} <span className="sr-only">{t("speak")}</span>
      </button>
      {state === "sending" && <span className="muted small" role="status">transcribing…</span>}
      {err && <span className="error small" role="alert">{err}</span>}
    </span>
  );
}

/** Read text aloud with the browser's speech synthesis in the selected UI language. */
export function SpeakButton({ text, lang }: { text: string; lang?: string }) {
  const { t, speechLang } = useI18n();
  const [speaking, setSpeaking] = useState(false);
  const [ok, setOk] = useState(false);
  useEffect(() => setOk(typeof window !== "undefined" && "speechSynthesis" in window), []);
  if (!ok) return null;
  const clean = text.replace(/\[\d+\]/g, "").replace(/[*#>`_]/g, "");
  return (
    <button type="button" className="small ghost" aria-pressed={speaking} onClick={() => {
      if (speaking) { window.speechSynthesis.cancel(); setSpeaking(false); return; }
      const u = new SpeechSynthesisUtterance(clean);
      u.lang = lang ? `${lang}-IN` : speechLang;
      u.onend = () => setSpeaking(false);
      window.speechSynthesis.speak(u);
      setSpeaking(true);
    }}>
      {speaking ? "■" : "🔊"} {t("listen")}
    </button>
  );
}
