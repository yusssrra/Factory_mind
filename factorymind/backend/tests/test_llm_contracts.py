"""Provider wire contracts and every generative code path, without paid API keys: the real provider classes talk
to a fake upstream (tests/fake_llm_server.py) through the providers' single HTTP hook."""
import io
import json

import httpx
import pytest
from fake_llm_server import FakeUpstream

PROVIDERS = ["openai", "groq", "anthropic", "gemini", "ollama"]


@pytest.fixture
def setting():
    """Settings is a frozen dataclass: patch fields directly and restore afterwards."""
    from app.config import settings

    saved = {}

    def set_(k, v):
        saved.setdefault(k, getattr(settings, k))
        object.__setattr__(settings, k, v)

    yield set_
    for k, v in saved.items():
        object.__setattr__(settings, k, v)


@pytest.fixture
def upstream(monkeypatch, setting):
    from app.llm import providers

    for k in ("openai_api_key", "groq_api_key", "anthropic_api_key", "gemini_api_key"):
        setting(k, "test-key")
    up = FakeUpstream()
    monkeypatch.setattr(providers, "_stream_transport", httpx.MockTransport(up))
    return up


@pytest.mark.parametrize("name", PROVIDERS)
def test_provider_chat_json_stream_vision(upstream, name):
    from app.llm import Message
    from app.llm.router import build_provider, parse_json_loose

    p = build_provider(name)
    r = p.chat([Message("system", "You answer from manuals."), Message("user", "how much grease?")])
    assert "15 g" in r.text and r.provider == name
    j = p.chat([Message("system", "Draft a work order as JSON."), Message("user", "pump vibration")], json_mode=True)
    assert parse_json_loose(j.text)["title"].startswith("LLM:")
    streamed = "".join(p.stream([Message("user", "how much grease?")]))
    assert streamed == "Use 15 g of lithium-complex grease for the 6309 DE bearing [1]."
    v = p.vision("Describe the equipment image as JSON", b"\x89PNG fake", "image/png")
    assert parse_json_loose(v.text)["symptoms"] == ["leakage"]
    # request shapes
    req = upstream.requests[0]
    body = json.loads(req.content)
    if name in ("openai", "groq"):
        assert req.url.path.endswith("/chat/completions") and body["messages"][0]["role"] == "system"
        assert json.loads(upstream.requests[1].content)["response_format"] == {"type": "json_object"}
        assert json.loads(upstream.requests[3].content)["messages"][0]["content"][1]["type"] == "image_url"
    elif name == "anthropic":
        assert body["system"] == "You answer from manuals." and all(m["role"] != "system" for m in body["messages"])
        assert json.loads(upstream.requests[3].content)["messages"][0]["content"][0]["type"] == "image"
    elif name == "gemini":
        assert body["systemInstruction"]["parts"][0]["text"] == "You answer from manuals."
        assert upstream.requests[2].url.params.get("alt") == "sse"
    elif name == "ollama":
        assert json.loads(upstream.requests[1].content)["format"] == "json"
        assert json.loads(upstream.requests[3].content)["messages"][0]["images"]


@pytest.mark.parametrize("name", PROVIDERS)
def test_provider_errors_and_router_fallback(monkeypatch, setting, name):
    from app.llm import LLMError, Message, providers
    from app.llm.router import LLMRouter, build_provider

    for k in ("openai_api_key", "groq_api_key", "anthropic_api_key", "gemini_api_key"):
        setting(k, "test-key")
    monkeypatch.setattr(providers, "_stream_transport", httpx.MockTransport(FakeUpstream(fail_with=500)))
    p = build_provider(name)
    with pytest.raises(LLMError):
        p.chat([Message("user", "hi")])
    with pytest.raises(LLMError):
        list(p.stream([Message("user", "hi")]))
    router = LLMRouter(p, build_provider("extractive"))
    msgs = [Message("system", "x"), Message("user", "<context>\n[1] Grease 15 g.\n</context>\nQuestion: grease?")]
    assert router.chat(msgs).provider == "extractive"
    assert all(prov == "extractive" for _, prov, _ in router.stream(msgs))


def test_transcription_and_embedding_contracts(upstream, setting):
    from app.multimodal import audio
    from app.rag.embeddings import OllamaEmbedder, OpenAIEmbedder

    setting("transcription", "auto")
    text, engine = audio.transcribe(b"RIFF....", "clip.wav")
    assert text == "pump is making a grinding noise" and "whisper" in engine
    req = next(r for r in upstream.requests if r.url.path.endswith("/audio/transcriptions"))
    assert b"whisper" in req.content and req.headers["authorization"] == "Bearer test-key"
    assert OpenAIEmbedder().embed(["a", "b"]).shape == (2, 8)
    assert OllamaEmbedder().dim == 8


@pytest.fixture
def generative(upstream, monkeypatch):
    """Switch the running app to a generative LLM (OpenAI wire format against the fake upstream)."""
    from app.llm import router as router_mod
    from app.llm.router import LLMRouter, build_provider
    from app.multimodal import vision
    from app.rag.pipeline import get_rag

    llm = LLMRouter(build_provider("openai", "gpt-test"), build_provider("extractive"))
    rag = get_rag()
    monkeypatch.setattr(rag, "llm", llm)
    monkeypatch.setattr(vision, "get_llm", lambda: llm)
    monkeypatch.setattr(router_mod, "get_llm", lambda: llm)
    return upstream


def test_generative_chat_translation_condense_and_stream(client, generative):
    r = client.post("/api/chat", json={"question": "6309 बेयरिंग में कितना ग्रीस डालना है?"}).json()
    assert r["detected_language"] == "hi" and r["retrieval_query"] == "How much grease is needed for the 6309 bearing?"
    assert r["translation"].startswith("llm") and r["provider"] == "openai" and "15 g" in r["answer"]
    assert r["citations"]
    conv = r["conversation_id"]
    r2 = client.post("/api/chat", json={"question": "and the other one?", "conversation_id": conv}).json()
    assert "6311" in r2["retrieval_query"] or "NDE" in r2["retrieval_query"]
    with client.stream("POST", "/api/chat/stream", json={"question": "how much grease for the 6309 bearing?"}) as s:
        body = "".join(s.iter_text())
    events = [b.split("\n", 1) for b in body.strip().split("\n\n")]
    deltas = [json.loads(d[len("data: "):]) for e, d in events if e == "event: delta"]
    assert "".join(deltas).startswith("Use 15 g") and len(deltas) > 3  # token-by-token from the provider
    assert events[-1][0] == "event: done"


def test_generative_work_order_troubleshoot_and_vision(client, generative):
    alert = client.get("/api/alerts").json()[0]
    d = client.post(f"/api/alerts/{alert['id']}/diagnose").json()
    wo = d.get("work_order", d)
    assert wo["title"].startswith("LLM:") and wo["priority"] == "high"
    assert any("LLM (openai)" in str(t) for t in d.get("trace", []))
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (90, 90, 90)).save(buf, "PNG")
    r = client.post("/api/troubleshoot", data={"asset_id": "PUMP-102", "description": "oil under the pump"},
                    files={"image": ("p.png", buf.getvalue(), "image/png")}).json()
    assert r["report"]["engine"] == "LLM (openai)" and r["report"]["summary"].startswith("LLM synthesis")
    assert any("vision LLM" in e for e in r["modalities"]["image"]["engines"])
    assert any(e["symptom"] == "leakage" for e in r["evidence"])
