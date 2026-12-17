"use client";

import { useRef, useState } from "react";

/** Records microphone audio straight to 16-bit mono WAV (no codecs needed on the server). */
export default function WavRecorder({ onDone }: { onDone: (f: File) => void }) {
  const [rec, setRec] = useState(false);
  const [secs, setSecs] = useState(0);
  const ctx = useRef<AudioContext | null>(null);
  const chunks = useRef<Float32Array[]>([]);
  const stop = useRef<() => void>(() => {});

  async function start() {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    const ac = new AudioContext();
    ctx.current = ac;
    const src = ac.createMediaStreamSource(stream);
    const proc = ac.createScriptProcessor(4096, 1, 1);
    chunks.current = [];
    proc.onaudioprocess = (e) => {
      chunks.current.push(new Float32Array(e.inputBuffer.getChannelData(0)));
      setSecs((s) => s + 4096 / ac.sampleRate);
    };
    src.connect(proc);
    proc.connect(ac.destination);
    setSecs(0);
    setRec(true);
    stop.current = () => {
      proc.disconnect(); src.disconnect(); stream.getTracks().forEach((t) => t.stop());
      const n = chunks.current.reduce((a, c) => a + c.length, 0);
      const buf = new ArrayBuffer(44 + n * 2), v = new DataView(buf);
      const w = (o: number, s: string) => [...s].forEach((ch, i) => v.setUint8(o + i, ch.charCodeAt(0)));
      w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true);
      v.setUint16(22, 1, true); v.setUint32(24, ac.sampleRate, true); v.setUint32(28, ac.sampleRate * 2, true); v.setUint16(32, 2, true);
      v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, n * 2, true);
      let o = 44;
      for (const c of chunks.current) for (let i = 0; i < c.length; i++, o += 2) v.setInt16(o, Math.max(-1, Math.min(1, c[i])) * 0x7fff, true);
      ac.close();
      setRec(false);
      onDone(new File([buf], `recording-${Date.now()}.wav`, { type: "audio/wav" }));
    };
  }

  return rec ? (
    <button className="primary" onClick={() => stop.current()}>■ Stop ({secs.toFixed(0)} s)</button>
  ) : (
    <button onClick={() => start().catch((e) => alert(`Microphone unavailable: ${e}`))}>● Record</button>
  );
}
