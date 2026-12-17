"""Alerts, AI diagnosis, dashboard, public health endpoint."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from app.agents.diagnostic_agent import diagnose_and_plan
from app.auth import current_user, require
from app.db.models import Alert, Asset, MaintenanceLog, User, WorkOrder, utcnow
from app.db.session import get_session
from app.llm import get_llm
from app.maintenance.workflow import prepare_new
from app.rag.chunker import chunk_document
from app.rag.loaders import RawDocument
from app.rag.pipeline import get_rag

router = APIRouter(prefix="/api", tags=["operations"])
public_router = APIRouter(prefix="/api", tags=["public"])
OPEN = ("open", "approved", "permit_issued", "in_progress")


# ----------------------------------------------------------------- alerts
@router.get("/alerts")
def list_alerts(open_only: bool = True, session: Session = Depends(get_session)):
    q = select(Alert).order_by(Alert.created_at.desc())
    if open_only:
        q = q.where(Alert.acknowledged == False)  # noqa: E712
    return session.exec(q.limit(100)).all()


@router.post("/alerts/{alert_id}/ack")
def ack(alert_id: int, session: Session = Depends(get_session), user: User = Depends(current_user)):
    a = session.get(Alert, alert_id)
    if not a:
        raise HTTPException(404, "Alert not found")
    a.acknowledged, a.acknowledged_by, a.acknowledged_at = True, user.username, utcnow()
    session.add(a)
    session.commit()
    session.refresh(a)
    return a


@router.post("/alerts/{alert_id}/diagnose")
def diagnose(alert_id: int, session: Session = Depends(get_session), user: User = Depends(require("technician"))):
    """Run the diagnostic agent: alert -> GraphRAG + manuals/SOPs/history -> LLM -> work order (status 'open',
    awaiting planner approval)."""
    try:
        wo, trace = diagnose_and_plan(session, alert_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    prepare_new(session, wo, user.username)
    session.add(wo)
    session.commit()
    session.refresh(wo)
    return {"work_order": wo, "trace": [asdict(t) for t in trace]}


def learn_from_work_order(wo: WorkOrder, asset: Asset | None) -> None:
    """Closed-loop learning: every completed job becomes retrievable knowledge (RAG) and a graph event."""
    text = (
        f"# Completed work order WO-{wo.id} on {wo.asset_id}\n"
        f"Issue: {wo.title}\nRoot cause: {wo.probable_cause}\n"
        f"Action taken: {wo.resolution_notes or wo.steps}\nParts used: {wo.parts_used if wo.parts_used != '[]' else wo.spare_parts}\n"
    )
    doc = RawDocument(text, f"WO-{wo.id}.md", {
        "doc_type": "log", "asset_id": wo.asset_id, "asset_type": asset.asset_type if asset else "",
        "title": f"Work history {wo.asset_id} (WO-{wo.id})",
    })
    rag = get_rag()
    chunks = chunk_document(doc)
    rag.store.add(chunks, rag.embedder.embed([c.embed_text for c in chunks]))
    if asset:
        import json

        from app.graph import get_graph
        from app.graph.builder import add_event

        g = get_graph().g
        parts = ",".join(p["part_no"] for p in json.loads(wo.parts_used or "[]")) or wo.spare_parts.replace(" (", ",(")
        add_event(g, f"wo-{wo.id}", asset, wo.closed_at.date().isoformat() if wo.closed_at else "", wo.title,
                  wo.probable_cause, wo.resolution_notes or wo.steps, parts, 0)
        g.flush()


# ----------------------------------------------------------------- dashboard
@router.get("/dashboard")
def dashboard(session: Session = Depends(get_session)):
    assets = session.exec(select(Asset)).all()
    wos = session.exec(select(WorkOrder)).all()
    logs = session.exec(select(MaintenanceLog)).all()
    alerts = session.exec(select(Alert).where(Alert.acknowledged == False)).all()  # noqa: E712
    downtime = [l.downtime_hours for l in logs if l.downtime_hours]
    rag = get_rag()
    return {
        "assets_total": len(assets),
        "assets_by_status": dict(Counter(a.status for a in assets)),
        "avg_health": round(sum(a.health_score for a in assets) / max(len(assets), 1), 1),
        "open_alerts": len(alerts),
        "critical_alerts": sum(a.severity == "critical" for a in alerts),
        "open_work_orders": sum(w.status in OPEN for w in wos),
        "awaiting_approval": sum(w.status == "open" for w in wos),
        "ai_work_orders": sum(w.source == "ai_agent" for w in wos),
        "mttr_hours": round(sum(downtime) / len(downtime), 1) if downtime else None,
        "total_downtime_hours": round(sum(downtime), 1),
        "at_risk": sorted(
            [{"id": a.id, "name": a.name, "health": a.health_score, "rul_days": a.rul_days, "status": a.status}
             for a in assets if a.rul_days is not None or a.status in ("warning", "critical")],
            key=lambda x: (x["rul_days"] if x["rul_days"] is not None else 1e9),
        ),
        "knowledge": rag.store.stats(),
    }


@public_router.get("/health")
def health():
    llm = get_llm()
    rag = get_rag()
    from app.graph import get_graph

    return {
        "status": "ok",
        "llm": {"provider": llm.primary.name, "model": llm.primary.model, "fallback": llm.fallback.name if llm.fallback else None,
                "reachable": llm.primary.health()},
        "embeddings": rag.embedder.signature,
        "indexed_chunks": len(rag.store.chunks),
        "graph_backend": get_graph().g.backend,
    }
