def test_health(client):
    r = client.get("/api/health").json()
    assert r["status"] == "ok" and r["indexed_chunks"] > 0


def test_dashboard_reports_at_risk_assets(client):
    d = client.get("/api/dashboard").json()
    assert d["assets_total"] == 7
    assert d["at_risk"][0]["id"] == "PUMP-101"


def test_chat_grounded_answer_with_citations(client):
    r = client.post("/api/chat", json={"question": "how much grease for the 6309 bearing?", "asset_id": "PUMP-101"}).json()
    assert r["citations"] and r["confidence"] in ("high", "medium")
    assert "15 g" in r["answer"]


def test_chat_refuses_out_of_scope(client):
    r = client.post("/api/chat", json={"question": "who won the cricket world cup?"}).json()
    assert r["confidence"] == "none" and not r["citations"]


def test_alert_to_work_order_to_learning_loop(client, headers):
    from tests.conftest import run_workflow

    alerts = client.get("/api/alerts").json()
    crit = next(a for a in alerts if a["severity"] == "critical")
    res = client.post(f"/api/alerts/{crit['id']}/diagnose").json()
    wo = res["work_order"]
    assert wo["source"] == "ai_agent" and wo["priority"] == "urgent" and wo["status"] == "open"
    assert "AF-BRG-150" in wo["spare_parts"]
    assert [s["step"] for s in res["trace"]][0] == "read_asset_state"

    done = run_workflow(client, wo["id"], headers("ravi"), notes="Replaced bearings zeta-test")
    assert done["status"] == "done"
    hits = client.get("/api/search", params={"q": "zeta-test replaced bearings"}).json()
    assert any(h["source"] == f"WO-{wo['id']}.md" for h in hits)


def test_sensor_ingest_and_upload(client):
    r = client.post("/api/sensors/ingest", json=[{"asset_id": "CONV-501", "vibration_mm_s": 2.1, "temperature_c": 40}])
    assert r.status_code == 200
    files = {"file": ("SOP-TEST.md", b"# Hydraulic press\n\n1. Release accumulator pressure before opening valves.", "text/markdown")}
    up = client.post("/api/documents/upload", files=files, data={"doc_type": "sop"})
    assert up.status_code == 200 and up.json()["num_chunks"] >= 1
    assert client.delete("/api/documents/SOP-TEST.md").json()["removed_chunks"] >= 1
