"""Digital twin, knowledge graph (GraphRAG) and maintenance-cost optimisation endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlmodel import Session

from app.agents.monitoring import analyse
from app.auth import require
from app.costs.optimizer import optimise
from app.db.models import Asset, CostProfile
from app.db.session import get_session
from app.graph import Evidence, get_graph
from app.graph.builder import build_graph
from app.twin.service import machine_twin, plant_twin

router = APIRouter(prefix="/api", tags=["digital twin · knowledge graph · costs"])


# ------------------------------------------------------------------ digital twin
@router.get("/twin")
def plant(session: Session = Depends(get_session)):
    return plant_twin(session)


class WhatIf(BaseModel):
    load_pct: float = 100
    ambient_delta_c: float = 0
    hours_per_day: float = 24
    maintenance_now: bool = False
    horizon_days: int = 90


@router.post("/twin/{asset_id}/what-if")
def twin_what_if(asset_id: str, body: WhatIf, session: Session = Depends(get_session)):
    """Compare the current degradation path with an operating scenario (load, heat, duty, PM today)."""
    from app.twin.whatif import simulate

    asset = session.get(Asset, asset_id)
    if not asset:
        raise HTTPException(404, "Asset not found")
    if not (10 <= body.load_pct <= 150) or not (-20 <= body.ambient_delta_c <= 40) or not (0 <= body.hours_per_day <= 24):
        raise HTTPException(422, "load_pct 10-150, ambient_delta_c -20..40, hours_per_day 0-24")
    return simulate(session, asset, **body.model_dump())


@router.get("/twin/{asset_id}")
def machine(asset_id: str, session: Session = Depends(get_session)):
    asset = session.get(Asset, asset_id)
    if not asset:
        raise HTTPException(404, "Asset not found")
    return machine_twin(session, asset)


# ------------------------------------------------------------------ knowledge graph
@router.get("/graph/stats")
def graph_stats():
    return get_graph().g.stats()


@router.get("/graph")
def graph(asset_id: str | None = None, asset_type: str | None = None):
    return get_graph().subgraph(asset_id=asset_id, asset_type=asset_type)


@router.get("/graph/node/{node_id:path}")
def node(node_id: str):
    g = get_graph().g
    n = g.get(node_id)
    if not n:
        raise HTTPException(404, "Node not found")
    return {"id": n.id, "label": n.label, "name": n.name, "props": n.props,
            "out": [{"rel": e.rel, "id": m.id, "label": m.label, "name": m.name, "props": e.props} for e, m in g.out(n.id)],
            "in": [{"rel": e.rel, "id": m.id, "label": m.label, "name": m.name, "props": e.props} for e, m in g.in_(n.id)]}


@router.get("/graph/symptoms")
def symptoms(asset_type: str | None = None):
    g = get_graph()
    keys = g.symptoms_for_type(asset_type) if asset_type else None
    return [{"key": n.props["key"], "name": n.name} for n in g.g.by_label("Symptom") if keys is None or n.props["key"] in keys]


class GraphDiagnose(BaseModel):
    asset_id: str | None = None
    asset_type: str | None = None
    symptoms: list[str] = []
    text: str = ""
    use_sensors: bool = True


@router.post("/graph/diagnose", dependencies=[Depends(require("technician"))])
def graph_diagnose(body: GraphDiagnose, session: Session = Depends(get_session)):
    """Rank failure modes from symptoms (+ free text, + live sensor evidence) with explanation paths."""
    g = get_graph()
    asset = session.get(Asset, body.asset_id) if body.asset_id else None
    asset_type = asset.asset_type if asset else body.asset_type
    linked = g.link_entities(body.text, asset_type) if body.text else None
    if not asset_type and linked and linked.codes:
        asset_type = linked.codes[0]["asset_type"]
    if not asset_type:
        raise HTTPException(400, "Provide asset_id or asset_type (or an error code that identifies the equipment)")
    ev = [Evidence(s, 0.9, "user") for s in body.symptoms]
    if linked:
        ev += linked.symptoms
    if asset and body.use_sensors:
        ev += g.symptoms_from_findings(asset_type, analyse(session, asset)[0])
    return {"asset_type": asset_type, "evidence": [e.__dict__ for e in ev],
            "codes": linked.codes if linked else [], "ranked": g.rank_failure_modes(asset_type, ev, body.asset_id, top=8)}


class CypherQuery(BaseModel):
    query: str
    params: dict = {}


@router.post("/graph/cypher", dependencies=[Depends(require("planner"))])
def cypher(body: CypherQuery):
    """Read-only Cypher (only with GRAPH_BACKEND=neo4j)."""
    try:
        return get_graph().g.cypher(body.query, body.params)
    except NotImplementedError as e:
        raise HTTPException(400, str(e)) from e
    except PermissionError as e:
        raise HTTPException(403, str(e)) from e


@router.post("/graph/rebuild", dependencies=[Depends(require("admin"))])
def rebuild(session: Session = Depends(get_session)):
    return build_graph(get_graph().g, session)


@router.post("/graph/fmea", dependencies=[Depends(require("planner"))])
async def import_fmea(file: UploadFile = File(...)):
    """Import an FMEA worksheet (CSV) into the knowledge graph. See data/graph/fmea_sample.csv for the format."""
    from app.graph.fmea import FMEAError, save_and_apply

    raw = await file.read()
    if len(raw) > 2_000_000:
        raise HTTPException(413, "FMEA file too large (max 2 MB)")
    try:
        return save_and_apply(get_graph().g, raw.decode("utf-8", errors="replace"), file.filename or "fmea.csv")
    except FMEAError as e:
        raise HTTPException(422, str(e)) from e


@router.get("/graph/fmea")
def fmea_ranking(asset_type: str | None = None):
    """Failure modes ranked by RPN (only those with S/O/D ratings)."""
    g = get_graph().g
    rows = [{"id": n.id, "name": n.name, "asset_type": n.props.get("asset_type"), "rpn": n.props["rpn"],
             "s": n.props.get("s"), "o": n.props.get("o"), "d": n.props.get("d"), "severity": n.props.get("severity"),
             "provenance": n.props.get("provenance", "ontology")}
            for n in g.nodes.values() if n.label == "FailureMode" and n.props.get("rpn") is not None
            and (not asset_type or n.props.get("asset_type") == asset_type)]
    return sorted(rows, key=lambda r: -r["rpn"])


# ------------------------------------------------------------------ cost optimisation
@router.get("/costs/optimize")
def costs(horizon_days: int = 30, labour_hours: float = 40, session: Session = Depends(get_session)):
    return optimise(session, horizon_days=horizon_days, labour_hours=labour_hours)


class CostUpdate(BaseModel):
    downtime_cost_per_hour: float | None = None
    labour_rate_per_hour: float | None = None
    technicians_per_job: int | None = None
    planned_downtime_factor: float | None = None


@router.put("/costs/profile/{asset_id}", dependencies=[Depends(require("manager"))])
def update_cost_profile(asset_id: str, body: CostUpdate, session: Session = Depends(get_session)):
    if not session.get(Asset, asset_id):
        raise HTTPException(404, "Asset not found")
    cp = session.get(CostProfile, asset_id) or CostProfile(asset_id=asset_id)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(cp, k, v)
    session.add(cp)
    session.commit()
    session.refresh(cp)
    return cp
