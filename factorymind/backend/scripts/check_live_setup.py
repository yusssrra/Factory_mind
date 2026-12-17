"""Check a real deployment's external services before a demo or go-live.

    python -m scripts.check_live_setup                 # everything that is configured
    python -m scripts.check_live_setup --send-test you@example.com   # also send a real e-mail / SMS test

Each check makes ONE small real call (a few tokens for LLMs). Services that are not configured are reported as
"skipped", not as failures. Exit code 1 if any configured service fails.
"""
from __future__ import annotations

import argparse
import io
import sys
import time

from app.config import settings

results: list[tuple[str, str, str]] = []


def check(name: str):
    def deco(fn):
        def run(*a, **kw):
            t = time.time()
            try:
                out = fn(*a, **kw)
                status, detail = ("skipped", out[8:]) if isinstance(out, str) and out.startswith("SKIPPED:") else ("ok", str(out or ""))
            except Exception as e:  # report and continue
                status, detail = "FAIL", f"{type(e).__name__}: {e}"[:300]
            results.append((name, status, f"{detail} ({time.time() - t:.1f}s)" if status != "skipped" else detail))
        return run
    return deco


@check("LLM chat")
def llm_chat():
    from app.llm import Message
    from app.llm.router import get_llm

    llm = get_llm()
    if not llm.is_generative:
        return "SKIPPED: LLM_PROVIDER=extractive (offline mode)"
    r = llm.primary.chat([Message("user", "Reply with the single word: ready")])
    assert r.text.strip(), "empty reply"
    return f"{r.provider}:{r.model} -> {r.text.strip()[:40]!r}"


@check("LLM JSON mode")
def llm_json():
    from app.llm import Message
    from app.llm.router import get_llm, parse_json_loose

    llm = get_llm()
    if not llm.is_generative:
        return "SKIPPED: offline mode"
    r = llm.primary.chat([Message("user", 'Return the JSON object {"ok": true} and nothing else.')], json_mode=True)
    assert parse_json_loose(r.text) is not None, f"not JSON: {r.text[:80]!r}"
    return "valid JSON"


@check("LLM streaming")
def llm_stream():
    from app.llm import Message
    from app.llm.router import get_llm

    llm = get_llm()
    if not llm.is_generative:
        return "SKIPPED: offline mode"
    parts = list(llm.primary.stream([Message("user", "Count from 1 to 5.")]))
    assert parts, "no tokens"
    return f"{len(parts)} chunks"


@check("LLM vision")
def llm_vision():
    from PIL import Image, ImageDraw

    from app.llm.router import get_llm

    llm = get_llm()
    if not llm.is_generative:
        return "SKIPPED: offline mode"
    img = Image.new("RGB", (320, 120), "white")
    ImageDraw.Draw(img).text((20, 50), "ALARM A-102", fill="black")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    r = llm.primary.vision('What text is in the image? Answer as JSON {"visible_text": str}.', buf.getvalue(), "image/png")
    return f"{r.provider}:{r.model} -> {r.text.strip()[:60]!r}"


@check("Speech-to-text")
def stt():
    import wave

    import numpy as np

    from app.multimodal.audio import transcribe

    if settings.transcription == "none":
        return "SKIPPED: TRANSCRIPTION=none"
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((np.sin(np.arange(16000) * 2 * np.pi * 440 / 16000) * 3000).astype("<i2").tobytes())
    text, engine = transcribe(buf.getvalue(), "tone.wav")
    if text is None and "no speech-to-text configured" in engine:
        return "SKIPPED: " + engine
    return f"{engine} (a pure tone, so an empty transcript is fine)"


@check("Embeddings")
def embeddings():
    from app.rag.embeddings import get_embedder

    e = get_embedder()
    v = e.embed(["bearing temperature high"])
    return f"{e.signature} dim={v.shape[1]}"


@check("Database")
def database():
    from sqlalchemy import text
    from sqlmodel import Session

    from app.db.session import engine

    with Session(engine) as s:
        ver = s.exec(text("SELECT version_num FROM alembic_version")).first()
        n = s.exec(text("SELECT COUNT(*) FROM asset")).first()
    kind = engine.dialect.name
    extra = ""
    if kind == "postgresql":
        with Session(engine) as s:
            ts = s.exec(text("SELECT extversion FROM pg_extension WHERE extname='timescaledb'")).first()
        extra = f", TimescaleDB {ts[0]}" if ts else ", no TimescaleDB extension"
    return f"{kind}, migration {ver[0] if ver else '?'}, {n[0]} assets{extra}"


@check("Neo4j")
def neo4j():
    if settings.graph_backend != "neo4j":
        return "SKIPPED: GRAPH_BACKEND=memory"
    from neo4j import GraphDatabase

    with GraphDatabase.driver(settings.neo4j_uri, auth=(settings.neo4j_user, settings.neo4j_password)) as d:
        d.verify_connectivity()
        n = d.execute_query("MATCH (n) RETURN count(n) AS n").records[0]["n"]
    return f"{settings.neo4j_uri}, {n} nodes"


@check("Notifications")
def notifications(send_to: str | None):
    from app.maintenance.notifications import channel_status

    ch = {k: v for k, v in channel_status().items() if v}
    if not send_to:
        return f"configured: {', '.join(ch)} (use --send-test ADDRESS to send a real message)"
    from app.maintenance import notifications as n

    sent = []
    if "@" in send_to and ch.get("email"):
        n.send_email(send_to, "FactoryMind test", "Test message from check_live_setup.")
        sent.append("email")
    if send_to.startswith("+") and ch.get("sms"):
        n.send_twilio(send_to, "FactoryMind test message")
        sent.append("sms")
    if ch.get("webhook"):
        n.send_webhook("FactoryMind check_live_setup test")
        sent.append("webhook")
    return f"sent via {', '.join(sent) or 'nothing (no matching channel)'}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--send-test", metavar="EMAIL_OR_PHONE")
    a = ap.parse_args()
    for fn in (llm_chat, llm_json, llm_stream, llm_vision, stt, embeddings, database, neo4j):
        fn()
    notifications(a.send_test)
    w = max(len(r[0]) for r in results)
    for name, status, detail in results:
        print(f"{name:<{w}}  {status:<7}  {detail}")
    return 1 if any(s == "FAIL" for _, s, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
