import numpy as np

from app.llm.base import Message
from app.llm.providers import ExtractiveProvider
from app.llm.router import parse_json_loose
from app.rag.chunker import chunk_document
from app.rag.embeddings import HashingEmbedder
from app.rag.loaders import RawDocument

DOC = RawDocument(
    "# Pump\n\n## Troubleshooting\n\n### High vibration\nProbable causes: misalignment.\n\n1. Check alignment.\n2. Check bolts.\n\n"
    "## Lubrication\nRe-grease bearings: 15 g for 6309.",
    "pump.md",
    {"title": "Pump manual", "doc_type": "manual"},
)


def test_chunker_keeps_section_path():
    chunks = chunk_document(DOC, size=200, overlap=20)
    sections = [c.section for c in chunks]
    assert "Pump > Troubleshooting > High vibration" in sections
    assert any("15 g" in c.text and c.section.endswith("Lubrication") for c in chunks)


def test_chunker_respects_size():
    long = RawDocument("word " * 2000, "long.txt", {})
    chunks = chunk_document(long, size=300, overlap=50)
    assert len(chunks) > 5
    assert all(len(c.text) <= 360 for c in chunks)


def test_hashing_embedder_similarity():
    e = HashingEmbedder()
    v = e.embed(["pump bearing vibration high", "high vibration on pump bearing", "biryani recipe"])
    assert np.allclose(np.linalg.norm(v, axis=1), 1, atol=1e-5)
    assert v[0] @ v[1] > v[0] @ v[2]


def test_synonyms_bridge_shop_floor_language():
    e = HashingEmbedder()
    v = e.embed(["pump is shaking", "pump vibration", "pump flow rate"])
    assert v[0] @ v[1] > v[0] @ v[2]


def test_extractive_provider_cites_passages():
    p = ExtractiveProvider("none")
    prompt = "<context>\n[1] Manual > Grease\nRe-grease the 6309 bearing with 15 g every 2000 hours.\n</context>\n<question>how much grease for 6309</question>"
    out = p.chat([Message("user", prompt)]).text
    assert "15 g" in out and "[1]" in out


def test_parse_json_loose():
    assert parse_json_loose('Sure!\n```json\n{"title": "x"}\n```') == {"title": "x"}
    assert parse_json_loose('{"_extractive": true}') is None
    assert parse_json_loose("not json") is None
