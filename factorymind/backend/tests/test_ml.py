import numpy as np

from app.ml.anomaly import detect
from app.ml.health import estimate
from app.ml.simulator import generate


def _hist(asset_id, asset_type):
    return np.array([v for _, v in generate(asset_id, asset_type, days=14)])


def test_healthy_asset_has_no_critical_findings():
    h = _hist("PUMP-102", "centrifugal_pump")
    assert not [f for f in detect("centrifugal_pump", h) if f.severity == "critical"]
    health, rul = estimate("centrifugal_pump", h)
    assert health > 85


def test_bearing_wear_detected_with_rul():
    h = _hist("PUMP-101", "centrifugal_pump")  # injected bearing_wear scenario
    findings = detect("centrifugal_pump", h)
    assert findings and findings[0].signal == "vibration_mm_s" and findings[0].severity == "critical"
    health, rul = estimate("centrifugal_pump", h)
    assert health < 70 and rul is not None and rul < 7


def test_cooling_fouling_flags_temperature():
    h = _hist("COMP-301", "air_compressor")
    assert any(f.signal == "temperature_c" for f in detect("air_compressor", h))


def test_short_history_is_safe():
    assert detect("centrifugal_pump", np.zeros((5, 5))) == []
