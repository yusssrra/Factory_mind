"""Condition-monitoring loop: sensor history -> findings -> health/RUL -> alerts (+ prediction log).

Uses the *production* versions of the anomaly detector and the RUL model from the model registry;
falls back to cold-start baselines / heuristic RUL when no model is registered yet.
"""
from __future__ import annotations

import numpy as np
from sqlmodel import Session, select

from app.db.models import Alert, Asset, PredictionLog, SensorReading
from app.ml.anomaly import SIGNALS, Finding, detect


def load_history(session: Session, asset_id: str, limit: int = 24 * 30) -> np.ndarray:
    rows = session.exec(
        select(SensorReading).where(SensorReading.asset_id == asset_id).order_by(SensorReading.ts.desc()).limit(limit)
    ).all()
    rows = list(reversed(rows))
    return np.array([[getattr(r, s) for s in SIGNALS] for r in rows], dtype=float) if rows else np.zeros((0, len(SIGNALS)))


def production_models(session: Session):
    from app.mlops import registry

    a_mv, a_art = registry.load_production(session, "anomaly-detector")
    r_mv, r_art = registry.load_production(session, "rul-model")
    return a_mv, a_art, r_mv, r_art


def analyse(session: Session, asset: Asset, hist: np.ndarray | None = None):
    """Pure analysis (no writes): findings, health, RUL and the model versions used."""
    from app.mlops import registry, rul_model

    hist = load_history(session, asset.id) if hist is None else hist
    a_mv, a_art, r_mv, r_art = production_models(session)
    entry = (a_art or {}).get("per_asset", {}).get(asset.id)
    findings = detect(asset.asset_type, hist, model=entry)
    base = entry["median"] if entry else None
    if len(hist):
        health, rul = rul_model.predict(r_art or rul_model.heuristic_artifact(), asset.asset_type, hist, base=base)
    else:
        health, rul = 100.0, None
    return findings, health, rul, registry.tag(a_mv), registry.tag(r_mv), entry


def evaluate_asset(session: Session, asset: Asset, notify: bool = True) -> list[Finding]:
    findings, health, rul, a_tag, r_tag, _ = analyse(session, asset)
    asset.health_score, asset.rul_days = health, rul

    if asset.status not in ("down", "maintenance"):
        if any(f.severity == "critical" for f in findings) or (rul is not None and rul < 3):
            asset.status = "critical"
        elif any(f.severity == "warning" for f in findings) or (rul is not None and rul < 14):
            asset.status = "warning"
        else:
            asset.status = "running"
    session.add(asset)

    open_signals = {
        a.signal
        for a in session.exec(select(Alert).where(Alert.asset_id == asset.id, Alert.acknowledged == False)).all()  # noqa: E712
    }
    new_alerts = []
    for f in findings:
        if f.severity == "info" or f.signal in open_signals:
            continue
        a = Alert(asset_id=asset.id, severity=f.severity, signal=f.signal, message=f.message,
                  anomaly_score=f.score, model_version=a_tag, method=f.method)
        session.add(a)
        new_alerts.append(a)
    session.add(PredictionLog(asset_id=asset.id, anomaly_version=a_tag, rul_version=r_tag, health=health, rul_days=rul,
                              max_anomaly_score=max((f.score for f in findings), default=0.0), n_findings=len(findings)))
    session.commit()
    session.refresh(asset)
    if notify:
        from app.maintenance.notifications import on_alert

        for a in new_alerts:
            session.refresh(a)
            on_alert(session, a)
    return findings


def evaluate_all(session: Session, notify: bool = True) -> dict[str, int]:
    out = {}
    for asset in session.exec(select(Asset)).all():
        out[asset.id] = len(evaluate_asset(session, asset, notify))
    return out
