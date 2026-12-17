"""Orchestration for model lifecycle: bootstrap v1, retrain -> staging candidate with gate report, monitoring."""
from __future__ import annotations

import json

from sqlmodel import Session, select

from app.db.models import ModelVersion
from app.mlops import anomaly_model, drift, performance, registry, rul_model

MODELS = {
    "anomaly-detector": "Per-asset healthy baseline: ISO limits + robust drift + IsolationForest",
    "rul-model": "Remaining useful life (days) from degradation features",
}
# trained by their own jobs (not service.retrain): see POST /api/models/{name}/retrain
EXTRA_MODELS = {
    "bearing-fault-classifier": "Bearing defect class from vibration waveforms (random forest, order-normalised envelope "
                                "features; trained on real CWRU data - see docs/VALIDATION.md). Without a registry "
                                "version the copy shipped in data/models/ is used.",
    "image-classifier": "Equipment photo condition: normal / corrosion / oil leak / thermal hotspot (colour-texture "
                        "features + random forest). Train on your labelled photos (POST /api/vision/dataset).",
}


def bootstrap(session: Session) -> None:
    """Register v1 of each model as production (called once when the demo plant is seeded)."""
    if not registry.production(session, "anomaly-detector"):
        art, info = anomaly_model.train(session, initial=True)
        metrics = anomaly_model.evaluate(session, art)
        registry.register(session, "anomaly-detector", "baseline-iforest", art, params={"window_hours": 168, "contamination": 0.02},
                          metrics=metrics, training_data=info["window"], status="production",
                          notes=f"Initial baseline for {len(info['trained_assets'])} assets")
    if not registry.production(session, "rul-model"):
        art = rul_model.heuristic_artifact()
        registry.register(session, "rul-model", "heuristic", art, params={"failure_threshold": art["failure_threshold"]},
                          metrics=rul_model.backtest(art), training_data="none (rule-based)", status="production",
                          notes="Linear health-trend extrapolation")


def refresh_baseline_metrics(session: Session) -> None:
    """Re-score the production anomaly model once alerts exist (so faulty assets are excluded from false-alarm stats)."""
    mv, art = registry.load_production(session, "anomaly-detector")
    if mv and art:
        mv.metrics = json.dumps(anomaly_model.evaluate(session, art))
        session.add(mv)
        session.commit()


def retrain(session: Session, name: str) -> ModelVersion:
    prod_mv, prod_art = registry.load_production(session, name)
    if name == "anomaly-detector":
        art, info = anomaly_model.train(session, previous=prod_art)
        cand = anomaly_model.evaluate(session, art)
        prod = anomaly_model.evaluate(session, prod_art, assets=cand["eval_assets"]) if prod_art else None
        g = anomaly_model.gate(cand, prod)
        note = f"Retrained {len(info['trained_assets'])} assets; frozen (active faults): {', '.join(info['frozen_assets']) or 'none'}"
        return registry.register(session, name, "baseline-iforest", art, params={"window_hours": art["window_hours"]},
                                 metrics=cand, gate=g, training_data=info["window"], notes=note)
    if name == "rul-model":
        art, info = rul_model.train_gbr()
        cand = rul_model.backtest(art)
        prod = json.loads(prod_mv.metrics) if prod_mv else None
        if prod and prod.get("mae_days_critical_window") is not None:
            crit_ok = cand["mae_days_critical_window"] <= prod["mae_days_critical_window"] * 1.05
            all_ok = cand["mae_days"] <= prod["mae_days"] * 1.10
            g = {"passed": crit_ok and all_ok,
                 "reason": f"critical-window MAE {prod['mae_days_critical_window']} → {cand['mae_days_critical_window']} d; "
                           f"overall MAE {prod['mae_days']} → {cand['mae_days']} d", "production": prod, "candidate": cand}
        else:
            g = {"passed": True, "reason": "no production model to compare against"}
        return registry.register(session, name, "gbr", art, params={"n_estimators": 250, "max_depth": 3, **info},
                                 metrics=cand, gate=g, training_data=f"{info['train_rows']} samples from simulated run-to-failure fleet")
    raise ValueError(f"Unknown model {name}")


def as_dict(mv: ModelVersion) -> dict:
    d = {k: getattr(mv, k) for k in ModelVersion.model_fields if k != "artifact_path"}  # attribute access reloads expired rows
    for k in ("params", "metrics", "gate"):
        d[k] = json.loads(d[k] or "{}")
    return d


def overview(session: Session) -> dict:
    out = {}
    for name, desc in {**MODELS, **EXTRA_MODELS}.items():
        versions = session.exec(select(ModelVersion).where(ModelVersion.name == name).order_by(ModelVersion.version.desc())).all()
        out[name] = {"description": desc, "versions": [as_dict(v) for v in versions],
                     "production": next((v.version for v in versions if v.status == "production"), None)}
    return out


def monitoring(session: Session) -> dict:
    _, anomaly_art = registry.load_production(session, "anomaly-detector")
    return {
        "drift": drift.report(session, anomaly_art),
        "alert_precision": performance.alert_precision(session),
        "rul_live_error": performance.rul_live_error(session),
        "prediction_volume": performance.volume(session),
    }
