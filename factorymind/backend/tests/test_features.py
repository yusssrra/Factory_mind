"""Digital twin, GraphRAG / Neo4j store, multimodal troubleshooting, cost optimisation, model monitoring."""
import io
import shutil
import wave

import numpy as np
import pytest

from app.graph.builder import apply_triples, build_from_ontology, load_ontology
from app.graph.store import MemoryGraphStore, Neo4jGraphStore
from app.multimodal.audio import analyse, symptoms_from_features


def _wav(x: np.ndarray, sr: int = 22050) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x / np.max(np.abs(x)) * 0.8, -1, 1) * 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def _bearing_fault(sr=22050, seconds=6.0, rpm=2950):
    rng = np.random.default_rng(0)
    t = np.arange(int(sr * seconds)) / sr
    fr = rpm / 60
    x = 0.05 * np.sin(2 * np.pi * fr * t) + 0.01 * rng.normal(size=len(t))
    ring = np.exp(-np.arange(88) / 18) * np.sin(2 * np.pi * 3600 * np.arange(88) / sr)
    for k in np.arange(0, seconds, 1 / (3.05 * fr)):
        i = int(k * sr)
        if i < len(x) - 88:
            x[i:i + 88] += 0.35 * ring
    return x


# ------------------------------------------------------------------ knowledge graph
def test_graph_entity_linking_and_ranking(client):
    from app.graph import get_graph

    g = get_graph()
    le = g.link_entities("Compressor shows A-115 and is running hot", None)
    assert le.codes and le.codes[0]["code"] == "A-115" and le.codes[0]["asset_type"] == "air_compressor"
    ranked = g.rank_failure_modes("air_compressor", le.symptoms)
    assert ranked[0]["name"] == "Clogged oil filter"
    assert ranked[0]["procedure"]["parts"][0]["part_no"] == "PX-OF-75"

    d = client.post("/api/graph/diagnose", json={"asset_id": "PUMP-101", "use_sensors": True}).json()
    assert d["ranked"][0]["id"] == "fm:pump_bearing_wear"
    assert any("past event" in p for p in d["ranked"][0]["paths"])


def test_llm_triples_are_schema_validated():
    g = MemoryGraphStore()
    build_from_ontology(g, load_ontology())
    n = apply_triples(g, [
        {"head": "impeller", "head_type": "Component", "relation": "HAS_FAILURE_MODE", "tail": "erosion", "tail_type": "FailureMode"},
        {"head": "erosion", "head_type": "FailureMode", "relation": "MANIFESTS_AS", "tail": "low pressure", "tail_type": "Symptom"},
        {"head": "x", "head_type": "Machine", "relation": "DELETES", "tail": "y", "tail_type": "Symptom"},  # rejected
    ], "centrifugal_pump", "test")
    assert n == 2
    assert g.get("fm:x_erosion") and g.get("fm:x_erosion").props["extracted"]


class _FakeSession:
    def __init__(self, log):
        self.log = log

    def run(self, query, **params):
        self.log.append((query, params))
        return []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeDriver:
    def __init__(self):
        self.log = []

    def verify_connectivity(self):
        pass

    def session(self, database=None):
        return _FakeSession(self.log)


def test_neo4j_store_writes_cypher(monkeypatch):
    neo4j = pytest.importorskip("neo4j")
    drv = _FakeDriver()
    monkeypatch.setattr(neo4j.GraphDatabase, "driver", lambda *a, **k: drv)
    store = Neo4jGraphStore("bolt://x", "neo4j", "pw")
    store.upsert_node("fm:test", "FailureMode", name="Test", keywords=["a", "b"], layout={"x": 1})
    store.upsert_node("symptom:s", "Symptom", name="S")
    store.upsert_edge("fm:test", "MANIFESTS_AS", "symptom:s", weight=0.7)
    queries = [q for q, _ in drv.log]
    assert any("MERGE (n:FM {id: $id}) SET n:FailureMode" in q for q in queries)
    assert any("MERGE (a)-[r:MANIFESTS_AS]->(b)" in q for q in queries)
    assert store.out("fm:test")[0][1].id == "symptom:s"  # in-process mirror for fast GraphRAG reads
    with pytest.raises(PermissionError):
        store.cypher("MATCH (n) DETACH DELETE n")
    with pytest.raises(ValueError):
        store.upsert_node("x", "Bad Label; DROP", name="x")


# ------------------------------------------------------------------ digital twin
def test_digital_twin(client):
    t = client.get("/api/twin/PUMP-101").json()
    comps = {c["key"]: c for c in t["components"]}
    assert comps["de_bearing"]["health"] == min(c["health"] for c in t["components"] if c["health"] is not None)
    assert comps["nde_bearing"]["instrumented"] is False
    assert t["degradation"]["forecast"][0] >= t["degradation"]["forecast"][-1]
    plant = client.get("/api/twin").json()
    assert len(plant["machines"]) == 7 and all(len(m["forecast"]) == 31 for m in plant["machines"])


# ------------------------------------------------------------------ costs
def test_cost_optimisation(client):
    o = client.get("/api/costs/optimize?horizon_days=30&labour_hours=40").json()
    items = {i["asset_id"]: i for i in o["items"]}
    assert items["COMP-301"]["net_benefit"] > 0 and items["COMP-301"]["scheduled"]
    assert items["PUMP-101"]["urgent"] and items["PUMP-101"]["scheduled"]
    assert len(items["PUMP-101"]["failure_modes_considered"]) == 3
    assert o["summary"]["expected_savings"] >= 0
    tight = client.get("/api/costs/optimize?horizon_days=30&labour_hours=4").json()
    non_urgent = [i for i in tight["items"] if i["scheduled"] and not i["urgent"]]
    urgent_h = sum(i["labour_hours"] for i in tight["items"] if i["urgent"])
    assert sum(i["labour_hours"] for i in non_urgent) <= max(0, 4 - urgent_h)
    assert o["shutdown_windows"] and any(i["window"] for i in o["items"] if i["scheduled"])


# ------------------------------------------------------------------ multimodal
def test_audio_bearing_signature():
    f = analyse(_bearing_fault(), 22050, rpm=2950)
    assert "BPFO" in f.get("bearing_match", "")
    assert ("impulsive_noise", 0.9) in [(s, c) for s, c, _ in symptoms_from_features(f)]


def test_troubleshoot_audio(client):
    files = {"audio": ("bearing.wav", _wav(_bearing_fault()), "audio/wav")}
    r = client.post("/api/troubleshoot", data={"asset_id": "PUMP-102", "description": "strange noise"}, files=files).json()
    assert "bearing" in r["ranked_failure_modes"][0]["name"].lower()
    assert r["modalities"]["audio"]["acoustic"]["bearing_match"].startswith("BPFO")
    wo = client.post(f"/api/troubleshoot/{r['case_id']}/work-order").json()
    assert wo["asset_id"] == "PUMP-102" and wo["source"] == "troubleshoot" and wo["status"] == "open"


def test_troubleshoot_image_ocr(client):
    if not shutil.which("tesseract"):
        pytest.skip("tesseract not installed")
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (640, 200), (255, 255, 255))
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 36)
    except OSError:
        font = ImageFont.load_default()
    ImageDraw.Draw(img).text((20, 60), "ALARM A-102 HIGH TEMP", font=font, fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    r = client.post("/api/troubleshoot", data={}, files={"image": ("hmi.png", buf.getvalue(), "image/png")}).json()
    assert r["asset_type"] == "air_compressor"
    assert any(c["code"] == "A-102" for c in r["modalities"]["image"]["codes"])


def test_troubleshoot_requires_input(client):
    assert client.post("/api/troubleshoot", data={}).status_code == 400


# ------------------------------------------------------------------ model monitoring
def test_model_lifecycle_with_drift(client):
    models = client.get("/api/models").json()
    assert models["anomaly-detector"]["production"] == 1 and models["rul-model"]["production"] == 1
    assert client.get("/api/models/monitoring").json()["drift"]["retraining_recommended"] is False

    client.post("/api/models/demo/heat-wave")
    mon = client.get("/api/models/monitoring").json()
    assert mon["drift"]["retraining_recommended"] is True

    cand = client.post("/api/models/anomaly-detector/retrain?wait=true").json()["result"]
    assert cand["status"] == "staging" and cand["gate"]["passed"]
    assert "PUMP-101" in cand["notes"]  # fault-aware guard froze the faulty pump's baseline
    client.post(f"/api/models/anomaly-detector/versions/{cand['version']}/promote")
    assert client.get("/api/models/monitoring").json()["drift"]["retraining_recommended"] is False

    rul = client.post("/api/models/rul-model/retrain?wait=true").json()["result"]
    assert rul["metrics"]["mae_days_critical_window"] < rul["gate"]["production"]["mae_days_critical_window"]
    client.post(f"/api/models/rul-model/versions/{rul['version']}/promote")
    assert client.get("/api/models").json()["rul-model"]["production"] == rul["version"]
    assert client.post("/api/models/rul-model/rollback").json()["version"] == 1


def test_alert_feedback_drives_precision(client):
    alerts = client.get("/api/alerts").json()
    client.post(f"/api/alerts/{alerts[0]['id']}/feedback", json={"label": "confirmed"})
    prec = client.get("/api/models/monitoring").json()["alert_precision"]
    assert any(v["confirmed"] >= 1 for v in prec.values())
