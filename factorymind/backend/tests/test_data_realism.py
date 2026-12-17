"""Bearing physics, the CWRU-trained classifier, waveform ingest, FMEA import and the trainable image classifier."""
import io
import wave

import numpy as np
import pytest
from _synth_vibration import fault


def _wav(x: np.ndarray, sr: int) -> bytes:
    x = x / (np.max(np.abs(x)) or 1) * 0.9
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    return buf.getvalue()


def test_bearing_geometry_matches_cwru():
    from app.ml.bearings import orders

    o = orders("6205")
    assert abs(o["BPFO"] - 3.5848) < 0.01 and abs(o["BPFI"] - 5.4152) < 0.01 and abs(o["BSF"] - 2.357) < 0.01


def test_bearing_for_asset_by_location(client):
    from app.ml.bearings import bearing_for_asset

    assert bearing_for_asset("centrifugal_pump", "DE") == "6309 C3"
    assert bearing_for_asset("centrifugal_pump", "NDE") == "6311 C3"
    assert bearing_for_asset("induction_motor", "DE") == "6319 C3"


@pytest.mark.parametrize("kind", ["outer_race", "inner_race"])
def test_classifier_transfers_to_other_bearing_and_scale(client, kind):
    """Model trained on CWRU 6205 @ ~1750 rpm, applied to a 6309 @ 2950 rpm; units/gain must not matter."""
    from app.ml import bearing_classifier as bc

    for scale in (1, 1000):
        r = bc.classify(fault(kind, scale=scale), 12000, 2950, "6309 C3")
        assert r["fault"] and r["label"] == kind, r
    healthy = bc.classify(fault("normal"), 12000, 2950, "6309 C3")
    assert not healthy["fault"], healthy


def test_waveform_ingest_raises_alert(client, headers):
    wav = _wav(fault("outer_race", sr=12000), 12000)
    r = client.post("/api/sensors/PUMP-101/waveform", data={"rpm": "2950", "location": "DE"},
                    files={"file": ("de.wav", wav, "audio/wav")}, headers=headers("ravi"))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["bearing"] == "6309 C3" and j["classifier"]["label"] == "outer_race"
    assert j["alert_id"] and set(j["spectrum"]) >= {"spectrum", "envelope", "markers"}
    assert abs(j["spectrum"]["markers"]["BPFO"] - 3.0367 * 2950 / 60) < 1
    alerts = client.get("/api/alerts").json()
    a = next(a for a in alerts if a["id"] == j["alert_id"])
    assert a["method"] == "spectrum" and "6309" in a["message"]
    lst = client.get("/api/sensors/PUMP-101/waveforms").json()
    assert lst[0]["id"] == j["capture_id"]
    detail = client.get(f"/api/waveforms/{j['capture_id']}").json()
    assert len(detail["spectrum"]["envelope"]["freq_hz"]) <= 400


def test_waveform_csv_and_gateway_key(client):
    x = fault("normal", sr=10000, rpm=1480)
    csv = "t,acc_g\n" + "\n".join(f"{i / 10000:.5f},{v:.6f}" for i, v in enumerate(x))
    no_auth = {"Authorization": ""}
    r = client.post("/api/sensors/MOTOR-201/waveform", data={"rpm": "1480"}, files={"file": ("m.csv", csv, "text/csv")},
                    headers={**no_auth, "X-API-Key": "test-gateway-key"})
    assert r.status_code == 422 and "sample_rate" in r.text  # CSV needs a sample rate
    r = client.post("/api/sensors/MOTOR-201/waveform", data={"rpm": "1480", "sample_rate": "10000"},
                    files={"file": ("m.csv", csv, "text/csv")}, headers={**no_auth, "X-API-Key": "test-gateway-key"})
    assert r.status_code == 200, r.text
    assert r.json()["alert_id"] is None  # healthy motor: no alarm
    r = client.post("/api/sensors/MOTOR-201/waveform", data={"rpm": "1480", "sample_rate": "10000"},
                    files={"file": ("m.csv", csv, "text/csv")}, headers={**no_auth, "X-API-Key": "wrong"})
    assert r.status_code == 401


SAMPLE_FMEA_EXTRA = """asset_type,component,failure_mode,symptoms,severity,occurrence,detection,procedure
induction_motor,Cooling fan,Fan blade breakage,high_vibration:0.7;impulsive_noise:0.5,7,2,4,
centrifugal_pump,bogus,x,,11,1,1,
"""


def test_fmea_import(client, headers):
    from pathlib import Path

    sample = (Path(__file__).resolve().parents[2] / "data" / "graph" / "fmea_sample.csv").read_bytes()
    assert client.post("/api/graph/fmea", files={"file": ("f.csv", sample, "text/csv")}, headers=headers("ravi")).status_code == 403
    r = client.post("/api/graph/fmea", files={"file": ("plant_fmea.csv", sample, "text/csv")}, headers=headers("planner"))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["updated"] >= 1 and j["created"] >= 2  # bearing wear matched the existing failure mode by name
    assert j["top_rpn"][0]["rpn"] == 162  # terminal box: 9 x 3 x 6
    ranking = client.get("/api/graph/fmea", params={"asset_type": "centrifugal_pump"}).json()
    assert {r["name"] for r in ranking} >= {"Rolling bearing wear / spalling", "Impeller erosion from abrasive slurry"}
    bad = client.post("/api/graph/fmea", files={"file": ("bad.csv", SAMPLE_FMEA_EXTRA, "text/csv")}, headers=headers("planner"))
    assert bad.status_code == 422 and "severity" in bad.text
    # RPN shows up in graph diagnosis, and the import survives a rebuild
    d = client.post("/api/graph/diagnose", json={"asset_id": "MOTOR-201", "symptoms": ["current_unbalance", "overheating"], "use_sensors": False}).json()
    top = next(x for x in d["ranked"] if x["name"] == "Loose terminal connection")
    assert top["rpn"] == 162 and any("RPN 162" in p for p in top["paths"])
    client.post("/api/graph/rebuild")
    assert any(r["rpn"] == 162 for r in client.get("/api/graph/fmea").json())


def test_image_classifier_train_and_use(client, headers):
    from PIL import Image

    from app.ml import image_classifier as ic

    assert client.post("/api/models/image-classifier/retrain", headers=headers("planner")).status_code == 403
    job = client.post("/api/models/image-classifier/retrain", params={"wait": True, "per_class": 15}).json()
    assert job["status"] == "done", job
    res = job["result"]
    assert res["status"] == "staging" and res["metrics"]["cv_accuracy"] > 0.8
    assert client.post(f"/api/models/image-classifier/versions/{res['version']}/promote").status_code == 200
    overview = client.get("/api/models").json()
    assert overview["image-classifier"]["production"] == res["version"] and "bearing-fault-classifier" in overview

    rng = np.random.default_rng(42)
    img = ic.synth("corrosion", rng)
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    r = client.post("/api/troubleshoot", data={"asset_id": "PUMP-102", "description": "check pump casing"},
                    files={"image": ("casing.jpg", buf.getvalue(), "image/jpeg")}).json()
    assert r["modalities"]["image"]["classifier"]["label"] == "corrosion"
    assert any(e.startswith("image classifier") for e in r["modalities"]["image"]["engines"])

    up = client.post("/api/vision/dataset", data={"label": "oil_leak"}, files={"file": ("x.jpg", buf.getvalue(), "image/jpeg")},
                     headers=headers("ravi"))
    assert up.status_code == 200 and up.json()["counts"]["oil_leak"]["total"] == 16
    assert client.post("/api/vision/dataset", data={"label": "cat"}, files={"file": ("x.jpg", buf.getvalue(), "image/jpeg")}).status_code == 422
    assert isinstance(Image.open(io.BytesIO(buf.getvalue())), Image.Image)


def test_twin_what_if(client):
    base = client.post("/api/twin/PUMP-101/what-if", json={}).json()
    assert base["rate_multiplier"] == 1.0 and base["baseline"]["series"] == base["scenario"]["series"]
    hot = client.post("/api/twin/PUMP-101/what-if", json={"load_pct": 120, "ambient_delta_c": 15}).json()
    assert abs(hot["rate_multiplier"] - 1.2 ** 3 * 2) < 0.01
    assert hot["scenario"]["days_to_threshold"] < base["baseline"]["days_to_threshold"]
    pm = client.post("/api/twin/PUMP-101/what-if", json={"maintenance_now": True}).json()
    assert pm["scenario"]["health"] >= 95 and pm["scenario"]["days_to_threshold"] > base["baseline"]["days_to_threshold"]
    half = client.post("/api/twin/PUMP-101/what-if", json={"hours_per_day": 12}).json()
    assert abs(half["rate_multiplier"] - 0.5) < 0.01
    assert client.post("/api/twin/PUMP-101/what-if", json={"load_pct": 500}).status_code == 422
