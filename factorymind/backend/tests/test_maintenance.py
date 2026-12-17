"""Security, maintenance workflow, inventory, PM, notifications/escalation, reports, CMMS export, jobs, metrics."""
import json
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from tests.conftest import run_workflow


# ------------------------------------------------------------------ security
def test_requires_login_and_roles(client, headers):
    from fastapi.testclient import TestClient

    from app.main import app

    anon = TestClient(app)
    assert anon.get("/api/assets").status_code == 401
    assert anon.get("/api/health").status_code == 200
    assert anon.post("/api/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401
    tech = headers("ravi")
    assert client.get("/api/assets", headers=tech).status_code == 200
    assert client.post("/api/models/rul-model/retrain", headers=tech).status_code == 403
    assert client.post("/api/documents/reindex", headers=tech).status_code == 403
    assert client.get("/api/users", headers=headers("planner")).status_code == 403
    assert client.get("/api/users").status_code == 200  # admin


def test_gateway_api_key(client):
    from fastapi.testclient import TestClient

    from app.main import app

    anon = TestClient(app)
    body = [{"asset_id": "CONV-501", "vibration_mm_s": 2.0, "temperature_c": 40}]
    assert anon.post("/api/sensors/ingest", json=body).status_code == 401
    assert anon.post("/api/sensors/ingest", json=body, headers={"X-API-Key": "wrong"}).status_code == 401
    assert anon.post("/api/sensors/ingest", json=body, headers={"X-API-Key": "test-gateway-key"}).status_code == 200


def test_audit_log_records_writes(client):
    client.post("/api/pm/generate")
    rows = client.get("/api/audit").json()
    assert any(r["path"] == "/api/pm/generate" and r["username"] == "admin" for r in rows)


def test_password_hashing_and_change(client, headers):
    from app.auth import hash_password, verify_password

    h = hash_password("s3cret-pass")
    assert verify_password("s3cret-pass", h) and not verify_password("nope", h) and "s3cret" not in h
    u = client.post("/api/users", json={"username": "newtech", "password": "initial-pass", "role": "technician", "skills": "electrical"})
    assert u.status_code == 200
    tok = client.post("/api/auth/login", json={"username": "newtech", "password": "initial-pass"}).json()["access_token"]
    H = {"Authorization": f"Bearer {tok}"}
    assert client.post("/api/auth/change-password", json={"current_password": "initial-pass", "new_password": "changed-pass"}, headers=H).status_code == 200
    assert client.post("/api/auth/login", json={"username": "newtech", "password": "changed-pass"}).status_code == 200


def test_rate_limiter():
    from fastapi import HTTPException

    from app.auth import RateLimiter
    from app.config import settings

    class R:
        client = type("C", (), {"host": "1.2.3.4"})()

    rl = RateLimiter(3, 60)
    object.__setattr__(settings, "rate_limit_enabled", True)
    try:
        for _ in range(3):
            rl(R())
        with pytest.raises(HTTPException):
            rl(R())
    finally:
        object.__setattr__(settings, "rate_limit_enabled", False)


# ------------------------------------------------------------------ workflow, permit, inventory
def test_permit_to_work_and_inventory(client, headers):
    wo = client.post("/api/work-orders", json={"asset_id": "COMP-301", "title": "Replace oil filter", "steps": "Replace PX-OF-75",
                                               "spare_parts": "PX-OF-75"}, headers=headers("ravi")).json()
    assert wo["status"] == "open" and wo["isolation_points"] and wo["checklist"]
    assert client.post(f"/api/work-orders/{wo['id']}/start", headers=headers("ravi")).status_code == 409  # no permit
    client.post(f"/api/work-orders/{wo['id']}/approve")
    r = client.post(f"/api/work-orders/{wo['id']}/permit", json={"isolation_points": [{"point": "Main isolator", "locked": True, "lock_no": "1"}]})
    assert r.status_code == 409 and "LOTO incomplete" in r.json()["detail"]
    before = {p["part_no"]: p["stock"] for p in client.get("/api/inventory/parts").json()}["PX-OF-75"]
    client.post(f"/api/work-orders/{wo['id']}/cancel", json={"reason": "redo via helper"})
    wo2 = client.post("/api/work-orders", json={"asset_id": "COMP-301", "title": "Replace oil filter", "steps": "Replace PX-OF-75"}).json()
    done = run_workflow(client, wo2["id"], headers("ravi"), parts=[{"part_no": "PX-OF-75", "qty": 1}], notes="Filter replaced")
    assert done["status"] == "done" and done["permit_no"].startswith("PTW-")
    after = {p["part_no"]: p for p in client.get("/api/inventory/parts").json()}["PX-OF-75"]
    assert after["stock"] == before - 1
    assert client.post(f"/api/work-orders/{wo2['id']}/verify").json()["status"] == "verified"
    mv = client.get("/api/inventory/movements?part_no=PX-OF-75").json()
    assert mv[0]["qty"] == -1 and mv[0]["wo_id"] == wo2["id"]


def test_reorder_and_receive_syncs_graph(client):
    client.patch("/api/inventory/parts/PT-DS-40", json={"stock": 0})
    prs = [p for p in client.get("/api/inventory/purchase-requests").json() if p["part_no"] == "PT-DS-40" and p["status"] == "requested"]
    assert prs
    from app.graph import get_graph

    assert get_graph().g.get("part:PT-DS-40").props["stock"] == 0
    assert client.post(f"/api/inventory/purchase-requests/{prs[0]['id']}/order", headers={}).status_code == 200
    client.post(f"/api/inventory/purchase-requests/{prs[0]['id']}/receive")
    assert get_graph().g.get("part:PT-DS-40").props["stock"] == prs[0]["qty"]


def test_assignment_suggestion(client):
    wo = client.post("/api/work-orders", json={"asset_id": "MOTOR-201", "title": "Check winding insulation and relay setting"}).json()
    assert wo["required_skill"] == "electrical"
    sug = client.get(f"/api/work-orders/{wo['id']}/suggest-assignee").json()
    assert "electrical" in sug[0]["skills"]


def test_attachments(client, headers):
    wo = client.post("/api/work-orders", json={"asset_id": "CONV-501", "title": "Belt tracking"}).json()
    r = client.post(f"/api/work-orders/{wo['id']}/attachments", files={"file": ("before.png", b"\x89PNG fake", "image/png")},
                    data={"caption": "before"}, headers=headers("ravi"))
    assert r.status_code == 200
    got = client.get(f"/api/work-orders/{wo['id']}").json()["attachments"]
    assert got[0]["caption"] == "before"
    assert client.get(f"/api/work-orders/{wo['id']}/attachments/{got[0]['id']}").content == b"\x89PNG fake"
    bad = client.post(f"/api/work-orders/{wo['id']}/attachments", files={"file": ("x.exe", b"MZ", "application/x-msdownload")})
    assert bad.status_code == 400


# ------------------------------------------------------------------ preventive maintenance
def test_pm_generation_and_completion_reschedules(client, headers):
    from sqlmodel import Session

    from app.db.models import PMPlan
    from app.db.session import engine

    with Session(engine) as s:
        plan = PMPlan(asset_id="PUMP-102", title="Test PM", interval_days=10, next_due=date.today().isoformat(),
                      checklist=json.dumps(["Do the thing"]), estimated_hours=1)
        s.add(plan)
        s.commit()
        s.refresh(plan)
        pid = plan.id
    created = client.post("/api/pm/generate").json()
    wo = next(w for w in created if w["title"] == "PM: Test PM")
    assert not [w for w in client.post("/api/pm/generate").json() if w["title"] == "PM: Test PM"]  # no duplicates
    run_workflow(client, wo["id"], headers("ravi"), notes="Done")
    plan = next(p for p in client.get("/api/pm/plans?asset_id=PUMP-102").json() if p["id"] == pid)
    assert plan["next_due"] == (date.today() + timedelta(days=10)).isoformat()
    cal = client.get("/api/pm/calendar").json()
    assert cal and all("date" in e for e in cal)


# ------------------------------------------------------------------ notifications & escalation
def test_notifications_route_and_escalate(client, headers):
    from sqlmodel import Session, select

    from app.config import settings
    from app.db.models import Alert, Notification
    from app.db.session import engine
    from app.maintenance import notifications

    sent = []

    def handler(req: httpx.Request):
        sent.append((str(req.url), req.content.decode()))
        return httpx.Response(201, json={"sid": "SM1"})

    notifications.set_transport(httpx.MockTransport(handler))
    object.__setattr__(settings, "twilio_sid", "AC123")
    object.__setattr__(settings, "twilio_token", "tok")
    object.__setattr__(settings, "twilio_sms_from", "+15550001")
    object.__setattr__(settings, "twilio_whatsapp_from", "whatsapp:+15550002")
    try:
        with Session(engine) as s:
            a = Alert(asset_id="PUMP-102", severity="critical", signal="vibration_mm_s", message="test critical", method="limit",
                      created_at=datetime.now(UTC) - timedelta(minutes=40))
            s.add(a)
            s.commit()
            s.refresh(a)
            notifications.on_alert(s, a)
            assert any("Messages.json" in u for u, _ in sent)  # SMS/WhatsApp to on-shift technicians
            assert any("whatsapp%3A" in body or "whatsapp:" in body for _, body in sent)
            assert notifications.escalate(s) == 1
            levels = {n.escalation_level for n in s.exec(select(Notification).where(Notification.alert_id == a.id)).all()}
            assert 2 in levels  # 40 min > 2 x 15 min -> straight to level 2 (admins)
            assert notifications.escalate(s) == 0  # idempotent
    finally:
        notifications.set_transport(None)
        object.__setattr__(settings, "twilio_sid", "")
    inbox = client.get("/api/notifications", headers=headers("planner")).json()
    assert any("test critical" in n["body"] for n in inbox)
    client.post("/api/notifications/read-all", headers=headers("planner"))
    assert not client.get("/api/notifications?unread_only=true", headers=headers("planner")).json()
    assert client.get("/api/push/vapid-public-key").json()["key"]


# ------------------------------------------------------------------ reports, CMMS, jobs, metrics
def test_reports_and_exports(client):
    k = client.get("/api/reports/kpis").json()
    cnc = next(a for a in k["assets"] if a["asset_id"] == "CNC-401")
    assert 0.5 < cnc["oee"] < 1 and cnc["oee"] == pytest.approx(cnc["oee_availability"] * cnc["oee_performance"] * cnc["oee_quality"], abs=0.01)
    assert k["totals"]["failures"] > 0 and k["trend"]
    for fmt, magic in (("csv", b"asset_id"), ("xlsx", b"PK"), ("pdf", b"%PDF")):
        r = client.get(f"/api/reports/export?fmt={fmt}")
        assert r.status_code == 200 and r.content.startswith(magic)


@pytest.mark.parametrize("provider", ["maximo", "sap_pm", "webhook"])
def test_cmms_export(client, provider):
    from app.config import settings
    from app.integrations import cmms

    calls = []

    def handler(req: httpx.Request):
        calls.append((req.method, str(req.url), dict(req.headers)))
        if provider == "sap_pm" and req.method == "GET":
            return httpx.Response(200, headers={"x-csrf-token": "T0K"})
        if provider == "sap_pm":
            return httpx.Response(201, json={"d": {"MaintenanceOrder": "4000123"}})
        if provider == "maximo":
            return httpx.Response(201, json={"href": "https://mx/api/os/mxapiwodetail/_X", "wonum": "1001"})
        return httpx.Response(200, json={"id": "EXT-9"})

    cmms.set_transport(httpx.MockTransport(handler))
    object.__setattr__(settings, "cmms_provider", provider)
    object.__setattr__(settings, "cmms_url", "https://cmms.example.com/hook" if provider == "webhook" else "https://cmms.example.com")
    object.__setattr__(settings, "cmms_api_key", "k")
    try:
        wo = client.post("/api/work-orders", json={"asset_id": "PUMP-102", "title": f"CMMS {provider}"}).json()
        out = client.post(f"/api/work-orders/{wo['id']}/approve").json()
        assert out["external_id"] in ("https://mx/api/os/mxapiwodetail/_X", "4000123", "EXT-9")
        if provider == "sap_pm":
            assert calls[0][2].get("x-csrf-token") == "Fetch" and calls[1][2].get("x-csrf-token") == "T0K"
        if provider == "maximo":
            assert calls[0][2].get("apikey") == "k"
    finally:
        cmms.set_transport(None)
        object.__setattr__(settings, "cmms_provider", "")


def test_background_job_and_metrics(client):
    job = client.post("/api/models/anomaly-detector/retrain").json()
    assert job["status"] in ("queued", "running", "done")
    import time

    for _ in range(100):
        j = client.get(f"/api/jobs/{job['id']}").json()
        if j["status"] in ("done", "failed"):
            break
        time.sleep(0.2)
    assert j["status"] == "done" and j["result"]["status"] == "staging"
    m = client.get("/metrics").text
    assert "fm_http_requests_total" in m


def test_scheduler_ticks_run(client):
    from sqlmodel import Session

    from app import jobs
    from app.db.session import engine

    with Session(engine) as s:
        for fn in (jobs.monitoring_tick, jobs.escalation_tick, jobs.pm_tick, jobs.reorder_tick, jobs.drift_tick):
            fn(s)
