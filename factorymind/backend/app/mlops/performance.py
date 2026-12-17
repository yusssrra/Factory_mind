"""Live prediction-performance monitoring from ground truth that arrives through normal operations:

* Alert precision  - technicians mark alerts "confirmed" / "false alarm" (closing an AI work order confirms its alert).
* RUL error        - when a corrective work order is closed, every RUL prediction logged for that asset in the
                     preceding 30 days is scored against the actual time to intervention.
* Volume           - predictions logged per day per model version.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlmodel import Session, select

from app.db.models import Alert, PredictionLog, WorkOrder


def alert_precision(session: Session) -> dict:
    by: dict[str, dict] = defaultdict(lambda: {"confirmed": 0, "false_alarm": 0, "unlabelled": 0})
    for a in session.exec(select(Alert)).all():
        key = a.model_version or "unversioned"
        by[key][a.feedback or "unlabelled"] += 1
    out = {}
    for k, v in by.items():
        labelled = v["confirmed"] + v["false_alarm"]
        out[k] = {**v, "precision": round(v["confirmed"] / labelled, 3) if labelled else None}
    return out


def rul_live_error(session: Session) -> dict:
    errors: dict[str, list[float]] = defaultdict(list)
    closed = session.exec(select(WorkOrder).where(WorkOrder.status == "done", WorkOrder.source == "ai_agent")).all()
    for wo in closed:
        if not wo.closed_at:
            continue
        preds = session.exec(select(PredictionLog).where(
            PredictionLog.asset_id == wo.asset_id, PredictionLog.ts <= wo.closed_at,
            PredictionLog.ts >= wo.closed_at - timedelta(days=30), PredictionLog.rul_days != None)).all()  # noqa: E711
        for p in preds:
            actual = (wo.closed_at - p.ts).total_seconds() / 86400
            errors[p.rul_version].append(abs(p.rul_days - actual))
    return {k: {"n": len(v), "mae_days": round(sum(v) / len(v), 2)} for k, v in errors.items()}


def volume(session: Session, days: int = 14) -> dict:
    by: dict[str, int] = defaultdict(int)
    for p in session.exec(select(PredictionLog)).all():
        by[f"{p.anomaly_version or 'cold-start'} | {p.rul_version or 'heuristic'}"] += 1
    return dict(by)
