"""Anomaly-detector model: one healthy-baseline profile (robust stats + IsolationForest + reference sample)
per asset, versioned as a single artifact.

Fault-aware retraining guard: assets that currently have open warning/critical alerts keep their previous
baseline ("frozen"), so a developing fault is never learned as the new normal.
"""
from __future__ import annotations

import numpy as np
from sqlmodel import Session, select

from app.agents.monitoring import load_history
from app.db.models import Alert, Asset, utcnow
from app.ml.anomaly import detect, fit_baseline


def faulty_assets(session: Session) -> set[str]:
    """Assets with evidence of a genuine fault: an open alert from a hard limit or confirmed by a technician
    (and not marked false alarm), or a degradation trend with < 30 days predicted RUL.
    Statistical-drift alerts alone don't count - they are exactly what data drift produces."""
    out = set()
    for a in session.exec(select(Alert).where(Alert.acknowledged == False)).all():  # noqa: E712
        if a.feedback != "false_alarm" and (a.method == "limit" or a.feedback == "confirmed"):
            out.add(a.asset_id)
    for asset in session.exec(select(Asset)).all():
        if asset.rul_days is not None and asset.rul_days < 30:
            out.add(asset.id)
    return out


def train(session: Session, previous: dict | None = None, window_hours: int = 96, initial: bool = False) -> tuple[dict, dict]:
    """initial=True: first 7 days per asset (commissioning baseline). Retrain: most recent `window_hours`."""
    if initial:
        window_hours = 168
    per_asset, frozen, trained = {}, [], []
    faulty = set() if initial else faulty_assets(session)
    for a in session.exec(select(Asset)).all():
        hist = load_history(session, a.id)
        if len(hist) < 30:
            continue
        if not initial and a.id in faulty and previous and a.id in previous["per_asset"]:
            per_asset[a.id] = previous["per_asset"][a.id]
            frozen.append(a.id)
            continue
        window = hist[:window_hours] if initial else hist[-window_hours:]
        per_asset[a.id] = fit_baseline(window)
        trained.append(a.id)
    art = {"per_asset": per_asset, "trained_at": utcnow().isoformat(), "window_hours": window_hours}
    info = {"trained_assets": trained, "frozen_assets": frozen,
            "window": f"{'first' if initial else 'last'} {window_hours} h of readings per asset"}
    return art, info


def evaluate(session: Session, artifact: dict, assets: list[str] | None = None) -> dict:
    """False-alarm rate on recent healthy windows and detection rate on the same windows with an injected
    bearing-type fault (vibration +150% of baseline, temperature +12 °C)."""
    faulty = faulty_assets(session)
    candidates = assets or [a for a in artifact["per_asset"] if a not in faulty]
    windows = alarms = detected = 0
    for aid in candidates:
        entry = artifact["per_asset"].get(aid)
        asset = session.get(Asset, aid)
        if not entry or not asset:
            continue
        hist = load_history(session, aid)[-48:]
        med = np.asarray(entry["median"])
        for end in range(6, len(hist) + 1, 6):
            w = hist[:end]
            windows += 1
            if any(f.severity in ("warning", "critical") for f in detect(asset.asset_type, w, model=entry)):
                alarms += 1
            inj = w.copy()
            inj[-6:, 0] += 1.5 * med[0]
            inj[-6:, 1] += 12
            if any(f.severity in ("warning", "critical") for f in detect(asset.asset_type, inj, model=entry)):
                detected += 1
    return {
        "eval_windows": windows,
        "false_alarm_rate": round(alarms / windows, 3) if windows else None,
        "detection_rate": round(detected / windows, 3) if windows else None,
        "eval_assets": candidates,
    }


def gate(candidate: dict, production: dict | None) -> dict:
    if not production or production.get("false_alarm_rate") is None:
        return {"passed": True, "reason": "no production model to compare against"}
    fa_ok = candidate["false_alarm_rate"] <= production["false_alarm_rate"] + 0.02
    det_ok = candidate["detection_rate"] >= production["detection_rate"] - 0.05
    reasons = []
    reasons.append(f"false alarms {production['false_alarm_rate']:.0%} → {candidate['false_alarm_rate']:.0%}" + ("" if fa_ok else " (worse)"))
    reasons.append(f"fault detection {production['detection_rate']:.0%} → {candidate['detection_rate']:.0%}" + ("" if det_ok else " (worse)"))
    return {"passed": fa_ok and det_ok, "reason": "; ".join(reasons), "production": production, "candidate": candidate}
