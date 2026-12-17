"""Bearing-fault classifier trained on real CWRU data (scripts/validate_public_datasets.py).

Resolution order: the production version in the model registry (so retrained/promoted versions take over), then the
model shipped with the project at data/models/bearing_fault_classifier.joblib. If neither exists, callers fall back
to rule-based envelope analysis.
"""
from __future__ import annotations

import logging
from functools import lru_cache

import joblib
import numpy as np
from sqlmodel import Session

from app.config import settings
from app.ml.vibration_features import extract, segments

log = logging.getLogger(__name__)
NAME = "bearing-fault-classifier"
# alarm when P(any fault) >= this; chosen on CWRU held-out splits (see docs/VALIDATION.md) to keep false alarms low
ALARM_THRESHOLD = 0.7


@lru_cache(maxsize=1)
def _bundled():
    p = settings.data_dir / "models" / "bearing_fault_classifier.joblib"
    return joblib.load(p) if p.exists() else None


def load(session: Session | None = None) -> tuple[dict | None, str]:
    if session is not None:
        from app.mlops import registry

        try:
            mv, art = registry.load_production(session, NAME)
            if art is not None:
                return art, registry.tag(mv)
        except Exception as e:  # registry corrupt/missing artifact -> bundled model
            log.warning("bearing classifier registry load failed: %s", e)
    art = _bundled()
    return art, ("bundled (CWRU)" if art is not None else "")


def classify(x: np.ndarray, sr: int, rpm: float, bearing: str | None, session: Session | None = None) -> dict | None:
    """Classify a waveform in 1 s segments and vote. Returns None when no model is available or input too short."""
    art, tag = load(session)
    if art is None or not rpm or sr < 4000:
        return None
    segs = segments(np.asarray(x, float), sr, 1.0) or ([x] if len(x) >= sr // 2 else [])
    if not segs:
        return None
    X = np.vstack([extract(s, sr, rpm, bearing) for s in segs[:30]])
    proba = art["model"].predict_proba(X).mean(axis=0)
    classes = [str(c) for c in art["model"].classes_]
    p = dict(zip(classes, proba))
    p_fault = 1 - p.get("normal", 0.0)
    fault_cls = max((c for c in classes if c != "normal"), key=lambda c: p[c])
    fault = p_fault >= ALARM_THRESHOLD
    label = fault_cls if fault else "normal"
    return {"model": tag, "label": label, "fault": bool(fault), "p_fault": round(float(p_fault), 3),
            "likely_fault_type": fault_cls, "confidence": round(float(p_fault if fault else 1 - p_fault), 3),
            "probabilities": {c: round(float(v), 3) for c, v in p.items()}, "segments": len(segs[:30])}


SYMPTOMS = {  # classifier label -> (symptom keys) for the knowledge graph
    "inner_race": ["impulsive_noise", "noise_grinding", "high_vibration"],
    "outer_race": ["impulsive_noise", "noise_grinding", "high_vibration"],
    "ball": ["impulsive_noise", "noise_grinding"],
}
LABELS = {"normal": "no bearing defect", "inner_race": "inner-race defect", "outer_race": "outer-race defect",
          "ball": "rolling-element (ball) defect"}
