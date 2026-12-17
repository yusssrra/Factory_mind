"""Builds the maintenance knowledge graph.

Sources, in order:
  1. Curated ontology (data/graph/ontology.json) - asset types, components, failure modes, symptoms,
     sensor signals, error codes, procedures, SOPs, spare parts, document sections.
  2. Plant database - machines (assets) and maintenance events (work history + closed work orders),
     each event linked to the failure mode it most likely was and the parts it used.
  3. Optional LLM triple extraction from manual chunks (scripts/build_graph.py --llm-extract).

Schema
  (Machine)-[:INSTANCE_OF]->(AssetType)-[:HAS_COMPONENT]->(Component)-[:HAS_FAILURE_MODE]->(FailureMode)
  (FailureMode)-[:MANIFESTS_AS {weight}]->(Symptom)-[:DETECTED_BY {direction}]->(Signal)
  (Component)-[:INSTRUMENTED_BY]->(Signal)
  (ErrorCode)-[:INDICATES]->(Symptom),  (ErrorCode)-[:RAISED_BY]->(AssetType)
  (FailureMode)-[:RESOLVED_BY]->(Procedure)-[:REQUIRES_PART]->(SparePart)
  (Procedure)-[:FOLLOWS]->(SOP),  (Procedure|SOP)-[:DOCUMENTED_IN]->(Document)
  (MaintenanceEvent)-[:ON_MACHINE]->(Machine), -[:DIAGNOSED_AS]->(FailureMode), -[:USED_PART]->(SparePart)
"""
from __future__ import annotations

import json
import logging
import re

from sqlmodel import Session, select

from app.config import settings
from app.db.models import Asset, MaintenanceLog
from app.graph.store import MemoryGraphStore

log = logging.getLogger(__name__)


def load_ontology() -> dict:
    return json.loads((settings.data_dir / "graph" / "ontology.json").read_text())


def build_from_ontology(g: MemoryGraphStore, onto: dict) -> None:
    for sid, s in onto["signals"].items():
        g.upsert_node(f"signal:{sid}", "Signal", name=s["name"], unit=s["unit"], key=sid)
    for sid, s in onto["symptoms"].items():
        g.upsert_node(f"symptom:{sid}", "Symptom", name=s["name"], aliases=s.get("aliases", []), key=sid)
        if s.get("signal"):
            g.upsert_edge(f"symptom:{sid}", "DETECTED_BY", f"signal:{s['signal']}", direction=s.get("direction", "high"))
    for pid, p in onto["spare_parts"].items():
        g.upsert_node(f"part:{pid}", "SparePart", name=p["name"], part_no=pid, cost_inr=p["cost_inr"],
                      lead_time_days=p["lead_time_days"], stock=p["stock"])
    for sop_id, sop in onto["sops"].items():
        g.upsert_node(f"sop:{sop_id}", "SOP", name=f"{sop_id} {sop['name']}", code=sop_id)
        g.upsert_node(f"doc:{sop['source']}", "Document", name=sop["source"], source=sop["source"], section="")
        g.upsert_edge(f"sop:{sop_id}", "DOCUMENTED_IN", f"doc:{sop['source']}")

    for tid, t in onto["asset_types"].items():
        g.upsert_node(f"type:{tid}", "AssetType", name=t["name"], key=tid)
        for cid, c in t["components"].items():
            nid = f"comp:{tid}.{cid}"
            g.upsert_node(nid, "Component", name=c["name"], aliases=c.get("aliases", []), key=cid,
                          asset_type=tid, layout=c.get("layout", []), **({"bearing": c["bearing"]} if c.get("bearing") else {}))
            g.upsert_edge(f"type:{tid}", "HAS_COMPONENT", nid)
        for sig, cid in t.get("sensor_mounts", {}).items():
            g.upsert_edge(f"comp:{tid}.{cid}", "INSTRUMENTED_BY", f"signal:{sig}")
        for pid, p in t["procedures"].items():
            nid = f"proc:{pid}"
            g.upsert_node(nid, "Procedure", name=p["name"], key=pid, asset_type=tid)
            for sop in p.get("sops", []):
                g.upsert_edge(nid, "FOLLOWS", f"sop:{sop}")
            for part in p.get("parts", []):
                g.upsert_edge(nid, "REQUIRES_PART", f"part:{part}")
            if p.get("doc"):
                src, section = p["doc"]
                did = f"doc:{src}#{section}"
                g.upsert_node(did, "Document", name=f"{src} › {section}", source=src, section=section)
                g.upsert_edge(nid, "DOCUMENTED_IN", did)
        for fid, f in t["failure_modes"].items():
            nid = f"fm:{fid}"
            g.upsert_node(nid, "FailureMode", name=f["name"], key=fid, asset_type=tid, severity=f["severity"],
                          repair_hours=f["repair_hours"], breakdown_hours=f["breakdown_hours"],
                          collateral_factor=f["collateral_factor"], keywords=f.get("keywords", []))
            g.upsert_edge(f"comp:{tid}.{f['component']}", "HAS_FAILURE_MODE", nid)
            for sym, w in f["symptoms"].items():
                g.upsert_edge(nid, "MANIFESTS_AS", f"symptom:{sym}", weight=w)
            g.upsert_edge(nid, "RESOLVED_BY", f"proc:{f['procedure']}")

    for code, c in onto["error_codes"].items():
        nid = f"code:{code}"
        g.upsert_node(nid, "ErrorCode", name=f"{code} {c['text']}", code=code, text=c["text"])
        g.upsert_edge(nid, "RAISED_BY", f"type:{c['asset_type']}")
        for sym in c["symptoms"]:
            g.upsert_edge(nid, "INDICATES", f"symptom:{sym}")


def _classify_event(g: MemoryGraphStore, asset_type: str, text: str) -> str | None:
    """Link a free-text work record to the most likely failure mode by keyword evidence."""
    text = text.lower()
    best, best_score = None, 0
    for fm in g.by_label("FailureMode"):
        if fm.props.get("asset_type") != asset_type:
            continue
        score = sum(len(k) for k in fm.props.get("keywords", []) if k in text)
        if score > best_score:
            best, best_score = fm.id, score
    return best


def add_machine(g: MemoryGraphStore, a: Asset) -> None:
    g.upsert_node(f"machine:{a.id}", "Machine", name=f"{a.id} {a.name}", asset_id=a.id, location=a.location,
                  criticality=a.criticality, manufacturer=a.manufacturer, model=a.model)
    if g.get(f"type:{a.asset_type}"):
        g.upsert_edge(f"machine:{a.id}", "INSTANCE_OF", f"type:{a.asset_type}")


def add_event(g: MemoryGraphStore, event_id: str, asset: Asset, date: str, issue: str, root_cause: str,
              action: str, parts: str, downtime_hours: float) -> str | None:
    nid = f"event:{event_id}"
    g.upsert_node(nid, "MaintenanceEvent", name=f"{asset.id} {date}: {issue[:60]}", date=date, issue=issue,
                  root_cause=root_cause, action=action, downtime_hours=downtime_hours)
    g.upsert_edge(nid, "ON_MACHINE", f"machine:{asset.id}")
    fm = _classify_event(g, asset.asset_type, f"{issue} {root_cause} {action}")
    if fm:
        g.upsert_edge(nid, "DIAGNOSED_AS", fm)
    for part in re.split(r"[;,]\s*", parts or ""):
        part = part.strip()
        if part and g.get(f"part:{part}"):
            g.upsert_edge(nid, "USED_PART", f"part:{part}")
    return fm


def build_from_db(g: MemoryGraphStore, session: Session) -> None:
    assets = {a.id: a for a in session.exec(select(Asset)).all()}
    for a in assets.values():
        add_machine(g, a)
    for lg in session.exec(select(MaintenanceLog)).all():
        a = assets.get(lg.asset_id)
        if a:
            add_event(g, f"log-{lg.id}", a, lg.date, lg.issue, lg.root_cause, lg.action_taken, lg.parts_used, lg.downtime_hours)


def build_graph(g: MemoryGraphStore, session: Session) -> dict:
    g.clear()
    build_from_ontology(g, load_ontology())
    build_from_db(g, session)
    from app.graph.fmea import reapply_all

    reapply_all(g)  # FMEA sheets uploaded by reliability engineers
    g.flush()
    return g.stats()


# ---------------------------------------------------------------------------- LLM extraction
EXTRACT_PROMPT = """Extract maintenance knowledge from the manual passage as JSON triples.
Allowed relations (head type -> tail type):
  HAS_FAILURE_MODE (Component -> FailureMode), MANIFESTS_AS (FailureMode -> Symptom),
  RESOLVED_BY (FailureMode -> Procedure), REQUIRES_PART (Procedure -> SparePart)
Return {{"triples": [{{"head": str, "head_type": str, "relation": str, "tail": str, "tail_type": str}}]}}.
Use short lowercase names. Only facts stated in the passage. Equipment type: {asset_type}

Passage:
{text}"""

ALLOWED = {
    "HAS_FAILURE_MODE": ("Component", "FailureMode"),
    "MANIFESTS_AS": ("FailureMode", "Symptom"),
    "RESOLVED_BY": ("FailureMode", "Procedure"),
    "REQUIRES_PART": ("Procedure", "SparePart"),
}
_PREFIX = {"Component": "comp", "FailureMode": "fm", "Symptom": "symptom", "Procedure": "proc", "SparePart": "part"}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:60]


def apply_triples(g: MemoryGraphStore, triples: list[dict], asset_type: str, provenance: str) -> int:
    """Validate LLM triples against the schema and merge them. Returns number of edges added."""
    added = 0
    for t in triples:
        rel = str(t.get("relation", "")).upper()
        if rel not in ALLOWED or (t.get("head_type"), t.get("tail_type")) != ALLOWED[rel]:
            continue
        head, tail = _slug(str(t.get("head", ""))), _slug(str(t.get("tail", "")))
        if not head or not tail:
            continue
        ids = []
        for name, typ, raw in ((head, t["head_type"], t["head"]), (tail, t["tail_type"], t["tail"])):
            nid = f"{_PREFIX[typ]}:{name}" if typ in ("Symptom", "SparePart") else f"{_PREFIX[typ]}:{asset_type}.{name}" if typ == "Component" else f"{_PREFIX[typ]}:x_{name}"
            existing = g.get(nid)
            if not existing:
                g.upsert_node(nid, typ, name=str(raw), asset_type=asset_type, extracted=True, provenance=provenance, aliases=[str(raw).lower()])
                if typ == "Component" and g.get(f"type:{asset_type}"):
                    g.upsert_edge(f"type:{asset_type}", "HAS_COMPONENT", nid)
            ids.append(nid)
        g.upsert_edge(ids[0], rel, ids[1], extracted=True, provenance=provenance, weight=0.6)
        added += 1
    return added


def extract_with_llm(g: MemoryGraphStore, llm, chunks) -> int:
    from app.llm import Message

    total = 0
    for c in chunks:
        at = c.metadata.get("asset_type")
        if not at or at == "general" or c.metadata.get("doc_type") != "manual":
            continue
        data = llm.chat_json([Message("user", EXTRACT_PROMPT.format(asset_type=at, text=c.text))])
        if data and isinstance(data.get("triples"), list):
            total += apply_triples(g, data["triples"], at, f"{c.source} › {c.section}")
    g.flush()
    return total
