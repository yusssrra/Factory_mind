"""Multilingual retrieval, OCR ingestion, conversations, streaming, feedback, answer evaluation."""
import io
import json
import shutil

import pytest

from app.rag.multilingual import detect_language, lexicon_translate, to_english_query


@pytest.mark.parametrize("q,lang,must", [
    ("पंप में बहुत कंपन है और बेयरिंग गरम है", "hi", ["pump", "vibration", "bearing"]),
    ("पंपचे बेअरिंग गरम झाले आहे", "mr", ["pump", "bearing", "hot"]),
    ("പമ്പിന് കുലുക്കം കൂടുതലാണ്", "ml", ["pump", "vibration"]),
    ("கம்ப்ரஸர் A-102 அலாரம்", "ta", ["compressor", "A-102"]),
    ("మోటార్ ట్రిప్ అవుతోంది", "te", ["motor", "trip"]),
    ("ಮೋಟಾರ್ ಬಿಸಿ ಆಗುತ್ತಿದೆ", "kn", ["motor", "hot"]),
    ("কনভেয়ার বেল্ট এক দিকে যাচ্ছে", "bn", ["conveyor", "mistracking"]),
    ("પંપમાંથી લીક થાય છે", "gu", ["pump", "leak"]),
    ("pump bahut hil raha hai aur bearing garam hai", "hi-Latn", ["pump", "vibration", "hot"]),
])
def test_detect_and_translate(q, lang, must):
    assert detect_language(q) == lang
    out = lexicon_translate(q, lang)
    assert all(m in out for m in must), out


def test_english_passthrough():
    assert detect_language("pump bearing is hot") == "en"
    assert to_english_query("pump bearing is hot", "en") == ("pump bearing is hot", "none")


def test_multilingual_retrieval_benchmark(client):
    from scripts.evaluate_rag import main

    r = main(file="questions_multilingual.jsonl")
    assert r["hit_rate"] >= 0.9


def test_chat_detects_language_and_persists(client, headers):
    H = headers("sana")
    r = client.post("/api/chat", json={"question": "6309 बेयरिंग में कितना ग्रीस डालना है?"}, headers=H).json()
    assert r["detected_language"] == "hi" and "grease" in r["retrieval_query"] and "15 g" in r["answer"], (r["answer"], r["citations"])
    conv = r["conversation_id"]
    r2 = client.post("/api/chat", json={"question": "and for the NDE bearing?", "conversation_id": conv}, headers=H).json()
    assert r2["conversation_id"] == conv
    msgs = client.get(f"/api/conversations/{conv}", headers=H).json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert client.get(f"/api/conversations/{conv}", headers=headers("ravi")).status_code == 404  # private to the owner
    assert client.post(f"/api/chat/messages/{r2['message_id']}/feedback", json={"rating": -1, "comment": "wrong bearing"}, headers=H).json()["ok"]
    stats = client.get("/api/chat/feedback-stats").json()
    assert stats["rated"] >= 1 and stats["recent_negative"]


def test_chat_stream_sse(client, headers):
    with client.stream("POST", "/api/chat/stream", json={"question": "How much grease for the 6309 bearing?", "asset_id": "PUMP-101"},
                       headers=headers("ravi")) as s:
        lines = [l for l in s.iter_lines() if l]
    events = [l.split(": ", 1)[1] for l in lines if l.startswith("event:")]
    assert events[0] == "meta" and events[-1] == "done" and events.count("delta") > 3
    datas = [l[6:] for l in lines if l.startswith("data:")]
    meta, done = json.loads(datas[0]), json.loads(datas[-1])
    text = "".join(json.loads(d) for d in datas[1:-1])
    assert meta["citations"] and "15 g" in text and done["message_id"]


def test_scanned_pdf_and_table_ingestion(client):
    if not shutil.which("tesseract"):
        pytest.skip("tesseract not installed")
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1240, 600), "white")
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 34)
    except OSError:
        font = ImageFont.load_default()
    ImageDraw.Draw(img).text((60, 100), "Replace hydraulic filter HF-200-10 every 1000 hours.", font=font, fill="black")
    buf = io.BytesIO()
    img.save(buf, "PDF")
    r = client.post("/api/documents/upload", files={"file": ("press_note_scanned.pdf", buf.getvalue(), "application/pdf")}, data={"doc_type": "manual"})
    assert r.status_code == 200 and r.json()["num_chunks"] >= 1
    hits = client.get("/api/search", params={"q": "HF-200-10 hydraulic filter"}).json()
    assert hits and hits[0]["source"] == "press_note_scanned.pdf"
    client.delete("/api/documents/press_note_scanned.pdf")


def test_answer_evaluation_runs(client):
    from scripts.evaluate_answers import evaluate

    r = evaluate()
    assert r["refusal_accuracy"] == 1.0 and r["fact_recall"] >= 0.8
