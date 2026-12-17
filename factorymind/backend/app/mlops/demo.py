"""Demo scenario for model monitoring: a summer heat wave shifts every machine's temperature (and slightly its
current) - a real-world data drift that is *not* a machine fault. Shows: drift detection -> false alarms ->
retraining recommendation -> controlled retraining with fault-aware guard -> gated promotion."""
from __future__ import annotations

from datetime import timedelta

import numpy as np
from sqlmodel import Session, func, select

from app.agents.monitoring import evaluate_all, load_history
from app.db.models import Asset, SensorReading
from app.ml.anomaly import SIGNALS


def heat_wave(session: Session, hours: int = 96, temp_rise_c: float = 7.0, current_rise: float = 0.04, seed: int = 3) -> dict:
    rng = np.random.default_rng(seed)
    added = 0
    for a in session.exec(select(Asset)).all():
        hist = load_history(session, a.id)[-24:]
        last_ts = session.exec(select(func.max(SensorReading.ts)).where(SensorReading.asset_id == a.id)).one()
        if not len(hist) or last_ts is None:
            continue
        for h in range(1, hours + 1):
            row = hist[(h - 1) % 24].copy()  # keep the daily production cycle and any existing fault level
            row[:3] = row[:3] * rng.normal(1, 0.01, size=3)  # small jitter on vibration/temperature/current only
            row[1] += temp_rise_c
            row[2] *= 1 + current_rise
            session.add(SensorReading(asset_id=a.id, ts=last_ts + timedelta(hours=h),
                                      **{s: round(float(v), 3) for s, v in zip(SIGNALS, row)}))
            added += 1
    session.commit()
    evaluate_all(session)
    return {"readings_added": added, "temp_rise_c": temp_rise_c, "hours": hours}
