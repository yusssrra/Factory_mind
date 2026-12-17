"""Continuous model monitoring & controlled retraining."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlmodel import Session, select

from app.agents.monitoring import analyse, evaluate_all
from app.auth import current_user, require
from app.db.models import Alert, Asset, User
from app.db.session import get_session
from app.mlops import demo, registry, service

router = APIRouter(prefix="/api", tags=["model monitoring (MLOps)"])


@router.get("/models")
def list_models(session: Session = Depends(get_session)):
    return service.overview(session)


@router.get("/models/monitoring")
def monitoring(session: Session = Depends(get_session)):
    """Data drift (PSI/KS per asset x signal), alert precision from technician feedback, live RUL error."""
    return service.monitoring(session)


@router.post("/models/{name}/retrain")
def retrain(name: str, wait: bool = False, per_class: int = 60, user: User = Depends(require("manager"))):
    """Train a *staging* candidate in the background and compare it with production. Never promotes automatically.
    Returns a job; poll GET /api/jobs/{id}. (wait=true blocks until done - used by scripts and tests.)"""
    from app.jobs import as_dict, submit

    if name == "image-classifier":
        return as_dict(submit("train_image_classifier", {"per_class": max(10, min(per_class, 200))}, user.username, wait=wait))
    if name == "bearing-fault-classifier":  # downloads/caches CWRU (needs GitHub access once)
        return as_dict(submit("validate_public", {"cwru": True, "cmapss": False}, user.username, wait=wait))
    if name not in service.MODELS:
        raise HTTPException(404, f"Unknown model {name}")
    return as_dict(submit("retrain", {"name": name}, user.username, wait=wait))


# ------------------------------------------------------------------ labelled photos for the image classifier
@router.post("/vision/dataset", dependencies=[Depends(require("technician"))])
async def add_labelled_image(label: str = Form(...), file: UploadFile = File(...)):
    import uuid

    from app.ml import image_classifier as ic

    if label not in ic.CLASSES:
        raise HTTPException(422, f"label must be one of {ic.CLASSES}")
    raw = await file.read()
    if len(raw) > 15_000_000:
        raise HTTPException(413, "Image too large (max 15 MB)")
    try:
        import io

        from PIL import Image

        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception as e:
        raise HTTPException(422, "Not a readable image") from e
    dest = ic.dataset_dir() / label
    dest.mkdir(parents=True, exist_ok=True)
    img.thumbnail((640, 640))
    name = f"{uuid.uuid4().hex[:12]}.jpg"
    img.save(dest / name, quality=90)
    return {"label": label, "file": name, "counts": dataset_counts()}


@router.get("/vision/dataset")
def dataset_counts():
    from app.ml import image_classifier as ic

    root = ic.dataset_dir()
    return {c: {"total": len(list((root / c).glob("*.jp*g"))) + len(list((root / c).glob("*.png"))),
                "synthetic": len(list((root / c).glob("synthetic_*")))} for c in ic.CLASSES}


@router.post("/models/{name}/versions/{version}/promote", dependencies=[Depends(require("manager"))])
def promote(name: str, version: int, force: bool = False, session: Session = Depends(get_session)):
    import json

    mv = next((v for v in service.overview(session).get(name, {}).get("versions", []) if v["version"] == version), None)
    if not mv:
        raise HTTPException(404, "Version not found")
    if mv["status"] not in ("staging", "archived"):
        raise HTTPException(409, f"v{version} is {mv['status']} - only staging or archived versions can be promoted")
    if not mv["gate"].get("passed", True) and not force:
        raise HTTPException(409, f"Quality gate failed: {mv['gate'].get('reason')}. Pass force=true to override.")
    promoted = registry.promote(session, name, version)
    evaluate_all(session)
    cleared = _auto_clear(session) if name == "anomaly-detector" else []
    return {"promoted": service.as_dict(promoted), "auto_cleared_alerts": cleared, "gate": json.loads(promoted.gate or "{}")}


@router.post("/models/{name}/versions/{version}/reject", dependencies=[Depends(require("manager"))])
def reject(name: str, version: int, session: Session = Depends(get_session)):
    try:
        return service.as_dict(registry.reject(session, name, version))  # as_dict reads attributes (reloads)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/models/{name}/rollback", dependencies=[Depends(require("manager"))])
def rollback(name: str, session: Session = Depends(get_session)):
    try:
        mv = registry.rollback(session, name)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    evaluate_all(session)
    return service.as_dict(mv)


def _auto_clear(session: Session) -> list[int]:
    """After a new anomaly model goes live, close statistical alerts it no longer reproduces."""
    cleared = []
    for asset in session.exec(select(Asset)).all():
        current = {f.signal for f in analyse(session, asset)[0] if f.severity != "info"}
        for a in session.exec(select(Alert).where(Alert.asset_id == asset.id, Alert.acknowledged == False)).all():  # noqa: E712
            if a.method in ("drift", "multivariate") and a.signal not in current and a.work_order_id is None:
                a.acknowledged = True
                a.feedback = a.feedback or "false_alarm"
                session.add(a)
                cleared.append(a.id)
    session.commit()
    return cleared


class Feedback(BaseModel):
    label: Literal["confirmed", "false_alarm"]


@router.post("/alerts/{alert_id}/feedback", dependencies=[Depends(current_user)])
def alert_feedback(alert_id: int, body: Feedback, session: Session = Depends(get_session)):
    a = session.get(Alert, alert_id)
    if not a:
        raise HTTPException(404, "Alert not found")
    a.feedback = body.label
    if body.label == "false_alarm":
        a.acknowledged = True
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


@router.post("/models/demo/heat-wave", dependencies=[Depends(require("manager"))])
def heat_wave(hours: int = 96, temp_rise_c: float = 7.0, session: Session = Depends(get_session)):
    """Demo: inject a fleet-wide seasonal temperature shift (data drift that is not a fault)."""
    return demo.heat_wave(session, hours=hours, temp_rise_c=temp_rise_c)
