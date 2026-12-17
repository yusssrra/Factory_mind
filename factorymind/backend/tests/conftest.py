import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

# isolated storage + offline providers for every test run
_TMP = tempfile.mkdtemp(prefix="factorymind-test-")
os.environ["STORAGE_DIR"] = _TMP
os.environ["LLM_PROVIDER"] = "extractive"
os.environ["EMBEDDING_PROVIDER"] = "hashing"
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["RATE_LIMIT"] = "false"
os.environ["GATEWAY_API_KEY"] = "test-gateway-key"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:  # lifespan seeds the demo plant
        c.headers.update(_auth(c, "admin", "admin@123"))
        yield c
    shutil.rmtree(_TMP, ignore_errors=True)


def _auth(c, user, pw):
    r = c.post("/api/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(scope="session")
def headers(client):
    """Auth headers per demo user: headers('ravi') etc."""
    pw = {"admin": "admin@123", "manager": "manager@123", "planner": "planner@123"}
    cache = {}

    def get(user):
        if user not in cache:
            cache[user] = _auth(client, user, pw.get(user, "tech@123"))
        return cache[user]

    return get


def run_workflow(client, wo_id, tech_headers, parts=None, notes="Replaced bearings, aligned 0.02 mm"):
    """Drive a work order through approve -> assign -> permit -> start -> checklist -> complete."""
    wo = client.post(f"/api/work-orders/{wo_id}/approve").json()
    client.patch(f"/api/work-orders/{wo_id}", json={"assigned_to": "ravi"})
    pts = [{"point": p["point"], "locked": True, "lock_no": f"L-{i}"} for i, p in enumerate(wo["isolation_points"])]
    assert client.post(f"/api/work-orders/{wo_id}/permit", json={"isolation_points": pts}).status_code == 200
    assert client.post(f"/api/work-orders/{wo_id}/start", headers=tech_headers).status_code == 200
    for i in range(len(wo["checklist"])):
        client.post(f"/api/work-orders/{wo_id}/checklist", json={"index": i, "done": True}, headers=tech_headers)
    r = client.post(f"/api/work-orders/{wo_id}/complete", json={"resolution_notes": notes, "parts_used": parts or []}, headers=tech_headers)
    assert r.status_code == 200, r.text
    return r.json()
