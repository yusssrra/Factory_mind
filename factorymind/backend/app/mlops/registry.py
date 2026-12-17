"""Model registry: versioned artifacts with lifecycle staging -> production -> archived.

Promotion is a deliberate, human-approved step (POST /api/models/{name}/versions/{v}/promote).
Retraining only ever produces a *staging* candidate plus a gate report comparing it with production.
"""
from __future__ import annotations

import json
import threading

import joblib
from sqlmodel import Session, select

from app.config import settings
from app.db.models import ModelVersion, utcnow

_cache: dict[str, tuple[int, object]] = {}
_lock = threading.Lock()


def model_dir(name: str):
    d = settings.storage_dir / "models" / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def register(session: Session, name: str, kind: str, artifact: object, *, params: dict, metrics: dict,
             training_data: str, gate: dict | None = None, notes: str = "", status: str = "staging") -> ModelVersion:
    last = session.exec(select(ModelVersion).where(ModelVersion.name == name).order_by(ModelVersion.version.desc())).first()
    version = (last.version + 1) if last else 1
    path = model_dir(name) / f"v{version}.joblib"
    joblib.dump(artifact, path)
    mv = ModelVersion(name=name, version=version, kind=kind, status="staging", params=json.dumps(params),
                      metrics=json.dumps(metrics), gate=json.dumps(gate or {}), training_data=training_data,
                      artifact_path=str(path), notes=notes)
    session.add(mv)
    session.commit()
    session.refresh(mv)
    if status == "production":
        promote(session, name, version)
    return mv


def promote(session: Session, name: str, version: int) -> ModelVersion:
    target = session.exec(select(ModelVersion).where(ModelVersion.name == name, ModelVersion.version == version)).first()
    if not target:
        raise ValueError(f"{name} v{version} not found")
    for mv in session.exec(select(ModelVersion).where(ModelVersion.name == name, ModelVersion.status == "production")).all():
        mv.status = "archived"
        session.add(mv)
    target.status = "production"
    target.promoted_at = utcnow()
    session.add(target)
    session.commit()
    session.refresh(target)
    with _lock:
        _cache.pop(name, None)
    return target


def reject(session: Session, name: str, version: int) -> ModelVersion:
    mv = session.exec(select(ModelVersion).where(ModelVersion.name == name, ModelVersion.version == version)).first()
    if not mv or mv.status == "production":
        raise ValueError("Only non-production versions can be rejected")
    mv.status = "rejected"
    session.add(mv)
    session.commit()
    return mv


def rollback(session: Session, name: str) -> ModelVersion:
    """Re-promote the most recently promoted archived version."""
    prev = session.exec(
        select(ModelVersion).where(ModelVersion.name == name, ModelVersion.status == "archived", ModelVersion.promoted_at != None)  # noqa: E711
        .order_by(ModelVersion.promoted_at.desc())
    ).first()
    if not prev:
        raise ValueError(f"No previous production version of {name} to roll back to")
    return promote(session, name, prev.version)


def production(session: Session, name: str) -> ModelVersion | None:
    return session.exec(select(ModelVersion).where(ModelVersion.name == name, ModelVersion.status == "production")).first()


def load(mv: ModelVersion) -> object:
    return joblib.load(mv.artifact_path)


def load_production(session: Session, name: str) -> tuple[ModelVersion | None, object | None]:
    mv = production(session, name)
    if not mv:
        return None, None
    with _lock:
        hit = _cache.get(name)
        if hit and hit[0] == mv.version:
            return mv, hit[1]
    art = load(mv)
    with _lock:
        _cache[name] = (mv.version, art)
    return mv, art


def tag(mv: ModelVersion | None) -> str:
    return f"{mv.name}:v{mv.version}" if mv else ""
