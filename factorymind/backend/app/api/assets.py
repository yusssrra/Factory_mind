from __future__ import annotations

import json
from datetime import timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlmodel import Session, func, select

from app.agents.monitoring import evaluate_all, evaluate_asset
from app.auth import current_user, gateway_or, require
from app.db.models import Alert, Asset, MaintenanceLog, SensorReading, WaveformCapture, WorkOrder, utcnow
from app.db.session import get_session
from app.ml.anomaly import LIMITS
from app.schemas import SensorIn

router = APIRouter(prefix="/api", tags=["assets & telemetry"])


@router.get("/assets", dependencies=[Depends(current_user)])
def list_assets(session: Session = Depends(get_session)):
    return session.exec(select(Asset).order_by(Asset.id)).all()


@router.get("/assets/{asset_id}", dependencies=[Depends(current_user)])
def get_asset(asset_id: str, session: Session = Depends(get_session)):
    asset = session.get(Asset, asset_id)
    if not asset:
        raise HTTPException(404, "Asset not found")
    return {
        "asset": asset,
        "limits": LIMITS.get(asset.asset_type, {}),
        "alerts": session.exec(select(Alert).where(Alert.asset_id == asset_id).order_by(Alert.created_at.desc()).limit(20)).all(),
        "work_orders": session.exec(select(WorkOrder).where(WorkOrder.asset_id == asset_id).order_by(WorkOrder.created_at.desc()).limit(20)).all(),
        "history": session.exec(select(MaintenanceLog).where(MaintenanceLog.asset_id == asset_id).order_by(MaintenanceLog.date.desc())).all(),
    }


@router.get("/assets/{asset_id}/telemetry", dependencies=[Depends(current_user)])
def telemetry(asset_id: str, hours: int = 168, session: Session = Depends(get_session)):
    latest = session.exec(select(func.max(SensorReading.ts)).where(SensorReading.asset_id == asset_id)).one()
    if latest is None:
        return []
    since = latest - timedelta(hours=hours)
    rows = session.exec(
        select(SensorReading).where(SensorReading.asset_id == asset_id, SensorReading.ts >= since).order_by(SensorReading.ts)
    ).all()
    return rows


@router.post("/assets/{asset_id}/evaluate", dependencies=[Depends(require("planner"))])
def evaluate(asset_id: str, session: Session = Depends(get_session)):
    asset = session.get(Asset, asset_id)
    if not asset:
        raise HTTPException(404, "Asset not found")
    findings = evaluate_asset(session, asset)
    return {"asset": asset, "findings": [f.__dict__ for f in findings]}


@router.post("/sensors/ingest", dependencies=[Depends(gateway_or("planner"))])
def ingest_readings(readings: list[SensorIn], evaluate_after: bool = True, session: Session = Depends(get_session)):
    """Gateway endpoint: an OPC-UA/MQTT bridge (see scripts/simulate_stream.py) posts batches here."""
    ids = set()
    for r in readings:
        if not session.get(Asset, r.asset_id):
            raise HTTPException(404, f"Unknown asset {r.asset_id}")
        data = r.model_dump()
        data["ts"] = data["ts"] or utcnow()
        session.add(SensorReading(**data))
        ids.add(r.asset_id)
    session.commit()
    if evaluate_after:
        for aid in ids:
            evaluate_asset(session, session.get(Asset, aid))
    return {"ingested": len(readings), "assets": sorted(ids)}


@router.post("/sensors/{asset_id}/waveform", dependencies=[Depends(gateway_or("technician"))])
async def ingest_waveform(asset_id: str, request: Request, file: UploadFile = File(...), sample_rate: int | None = Form(None),
                          rpm: float | None = Form(None), location: str = Form("DE"), session: Session = Depends(get_session)):
    """Vibration capture (WAV, or CSV with one sample per line + sample_rate). Runs order-normalised envelope analysis
    and the CWRU-trained bearing classifier; stores the capture and its spectra; raises an alert on a defect."""
    from app.auth import username_from_request
    from app.ml.waveform import analyse_capture, load_waveform

    asset = session.get(Asset, asset_id)
    if not asset:
        raise HTTPException(404, "Asset not found")
    raw = await file.read()
    if len(raw) > 25_000_000:
        raise HTTPException(413, "Capture too large (max 25 MB)")
    try:
        x, sr = load_waveform(raw, file.filename or "", sample_rate)
        if rpm is None:  # latest running speed from telemetry
            last = session.exec(select(SensorReading).where(SensorReading.asset_id == asset_id)
                                .order_by(SensorReading.ts.desc())).first()
            rpm = float(last.rpm) if last and last.rpm else None
        return analyse_capture(session, asset, x, sr, rpm, location.upper(), user=username_from_request(request) or "gateway")
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/sensors/{asset_id}/waveforms", dependencies=[Depends(current_user)])
def list_waveforms(asset_id: str, limit: int = 20, session: Session = Depends(get_session)):
    rows = session.exec(select(WaveformCapture).where(WaveformCapture.asset_id == asset_id)
                        .order_by(WaveformCapture.ts.desc()).limit(limit)).all()
    return [{"id": r.id, "ts": r.ts, "location": r.location, "rpm": r.rpm, "sample_rate": r.sample_rate,
             "findings": json.loads(r.findings), "uploaded_by": r.uploaded_by} for r in rows]


@router.get("/waveforms/{capture_id}", dependencies=[Depends(current_user)])
def get_waveform(capture_id: int, session: Session = Depends(get_session)):
    r = session.get(WaveformCapture, capture_id)
    if not r:
        raise HTTPException(404, "Capture not found")
    return {"id": r.id, "asset_id": r.asset_id, "ts": r.ts, "location": r.location, "rpm": r.rpm,
            "sample_rate": r.sample_rate, "features": json.loads(r.features), "findings": json.loads(r.findings),
            "spectrum": json.loads(r.spectrum), "uploaded_by": r.uploaded_by}


@router.post("/monitoring/run", dependencies=[Depends(require("planner"))])
def run_monitoring(session: Session = Depends(get_session)):
    return evaluate_all(session)
