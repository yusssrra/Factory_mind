"""Diagnostic agent: turns an alert into a grounded, cited corrective work order.

Pipeline (each step is a tool the agent uses):
  1. read_asset_state   - asset master data + latest vs baseline sensor readings
  2. build_queries      - symptom-oriented retrieval queries from the alert findings
  3. retrieve           - OEM troubleshooting + plant SOPs (scoped to asset type)
  4. recall_history     - past work orders on this asset / asset type (what fixed it last time)
  5. plan               - LLM drafts a structured work order (JSON) citing passages
  6. fallback           - if no generative LLM is configured, a rule-based planner builds the
                          work order from the retrieved troubleshooting steps
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

import numpy as np
from sqlmodel import Session, select

from app.agents.monitoring import analyse, load_history
from app.db.models import Alert, Asset, WorkOrder
from app.graph import get_graph
from app.llm import Message
from app.ml.anomaly import SIGNAL_LABELS, SIGNALS
from app.rag.pipeline import RAGService, get_rag
from app.rag.prompts import WORK_ORDER_SYSTEM, WORK_ORDER_USER
from app.rag.retriever import Hit

SYMPTOM_TERMS = {
    "vibration_mm_s": "high vibration",
    "temperature_c": "bearing overheating high temperature",
    "current_a": "high motor current overload",
    "pressure_bar": "low discharge pressure",
    "rpm": "speed variation",
    "multivariate": "abnormal operation",
}


@dataclass
class AgentTrace:
    step: str
    detail: str


def _readings_summary(hist: np.ndarray) -> tuple[str, str]:
    if not len(hist):
        return "n/a", "n/a"
    recent = hist[-6:].mean(axis=0)
    base = np.median(hist[:72], axis=0)
    fmt = lambda arr: ", ".join(f"{SIGNAL_LABELS[s]}={v:.2f}" for s, v in zip(SIGNALS, arr) if v)  # noqa: E731
    return fmt(recent), fmt(base)


def _priority(asset: Asset, alert: Alert) -> str:
    if alert.severity == "critical":
        return "urgent" if asset.criticality == "high" else "high"
    if alert.severity == "warning":
        return "high" if asset.criticality == "high" else "medium"
    return "low"


def _extract_steps(hits: list[Hit]) -> list[str]:
    return _steps_from_texts([h.chunk.text for h in hits])


def _steps_from_texts(texts: list[str], limit: int = 8) -> list[str]:
    steps: list[str] = []
    for text in texts:
        for line in text.splitlines():
            m = re.match(r"^\s*(?:\d+[.)]|[-*])\s+(.{12,400})$", line)
            if m and m.group(1).strip() not in steps:
                steps.append(m.group(1).strip())
        if len(steps) >= limit:
            break
    return steps[:limit]


PART_NO = re.compile(r"(?<![-\w])(?!SOP-|ISO|NLGI|PUMP-|MOTOR-|COMP-|CNC-|CONV-|WO-)[A-Z]{2,}-[A-Z0-9]{2,}(?:-[A-Z0-9]+)*\b")
SIGNAL_WORDS = {"vibration_mm_s": "vibration", "temperature_c": "temperature|overheat|hot",
                "current_a": "current|overload|trip", "pressure_bar": "pressure|flow"}


def _rule_based_plan(asset: Asset, alert: Alert, hits: list[Hit], safety_texts: list[str], ranked: list[dict] | None = None) -> dict:
    """Deterministic planner used when no generative LLM is configured (fully offline demo)."""
    trouble = [h for h in hits if h.chunk.metadata.get("doc_type") in ("manual", "log")]
    pattern = SIGNAL_WORDS.get(alert.signal, "")
    if pattern:  # put the troubleshooting section that matches the alerting signal first
        trouble.sort(key=lambda h: 0 if re.search(pattern, h.chunk.section, re.I) else 1)

    cause = ""
    for h in trouble:
        m = re.search(r"(?:Probable causes?|Possible causes?|Root cause):?\s*(.+)", h.chunk.text, re.I)
        if m:
            cause = m.group(1).strip()[:300]
            break
    steps = _extract_steps([h for h in trouble if h.chunk.metadata.get("doc_type") == "manual"]) or [
        "Inspect the equipment against the OEM troubleshooting table",
        "Record findings and readings in the work order",
    ]
    safety_steps = _steps_from_texts(safety_texts, limit=10)
    safety = "\n".join(safety_steps) or "Apply Lockout-Tagout (LOTO) per SOP-SAF-001 and verify zero energy before work."
    parts = sorted({p for h in trouble for p in PART_NO.findall(h.chunk.text)})
    top = (ranked or [None])[0]
    if top:  # knowledge graph gives a specific, explainable root-cause hypothesis and its parts
        ev = ", ".join(m["name"].lower() for m in top["matched"])
        cause = f"{top['name']} on {top['component']} (graph likelihood {top['likelihood']:.0%}; evidence: {ev})"
        if top["history"]:
            cause += f". Same failure mode recorded on this machine on {', '.join(top['history'])}."
        proc = top.get("procedure") or {}
        if proc.get("parts"):
            parts = [p["part_no"] + ("" if p["stock"] else f" (not in stock, {p['lead_time_days']} d lead time)") for p in proc["parts"]]
        if proc.get("name"):
            steps = [proc["name"]] + [s for s in steps if s != proc["name"]]
    label = {"vibration_mm_s": "high vibration", "temperature_c": "high temperature", "current_a": "high motor current",
             "pressure_bar": "abnormal pressure", "multivariate": "abnormal operation"}.get(alert.signal, alert.signal)
    return {
        "title": f"Diagnose {label} on {asset.name}"[:80],
        "probable_cause": cause or alert.message,
        "priority": _priority(asset, alert),
        "steps": steps,
        "safety_notes": safety,
        "spare_parts": parts[:6],
        "estimated_hours": float(top["repair_hours"]) if top else (2.0 if alert.severity == "warning" else 4.0),
        "citations": list(range(1, min(len(hits), 3) + 1)),
    }


def diagnose_and_plan(session: Session, alert_id: int, rag: RAGService | None = None) -> tuple[WorkOrder, list[AgentTrace]]:
    rag = rag or get_rag()
    trace: list[AgentTrace] = []
    alert = session.get(Alert, alert_id)
    if not alert:
        raise ValueError(f"Alert {alert_id} not found")
    asset = session.get(Asset, alert.asset_id)
    if not asset:
        raise ValueError(f"Asset {alert.asset_id} not found")

    # 1. asset state
    hist = load_history(session, asset.id)
    readings, baseline = _readings_summary(hist)
    trace.append(AgentTrace("read_asset_state", f"{asset.id} health={asset.health_score} rul={asset.rul_days} | {readings}"))

    # 2. queries — include co-occurring open alerts so the agent reasons about the combination
    co = session.exec(select(Alert).where(Alert.asset_id == asset.id, Alert.acknowledged == False)).all()  # noqa: E712
    symptoms = " and ".join(dict.fromkeys(SYMPTOM_TERMS.get(a.signal, a.signal) for a in co)) or SYMPTOM_TERMS.get(alert.signal, "")
    equip = asset.asset_type.replace("_", " ")
    query = f"{equip} {symptoms} causes troubleshooting corrective action"
    trace.append(AgentTrace("build_queries", query))

    # 3-4. retrieval
    hits = rag.retrieve(query, asset_type=asset.asset_type, k=5, doc_types=["manual", "log"])
    safety_hits = rag.retrieve(f"lockout tagout procedure isolate verify zero energy {equip}", k=3, doc_types=["sop"])
    history_hits = [h for h in hits if h.chunk.metadata.get("doc_type") == "log"]
    trace.append(AgentTrace("retrieve", f"{len(hits)} passages ({len(history_hits)} past work orders) + {len(safety_hits)} SOP passages"))
    all_hits = hits + [h for h in safety_hits if h.chunk.id not in {x.chunk.id for x in hits}]

    # 4b. GraphRAG: sensor findings -> symptoms -> ranked failure modes (with machine history, parts, SOPs)
    graph = get_graph()
    evidence = graph.symptoms_from_findings(asset.asset_type, analyse(session, asset, hist)[0])
    ranked = graph.rank_failure_modes(asset.asset_type, evidence, asset_id=asset.id)
    graph_block = graph.context_block(ranked, asset.id)
    if ranked:
        from app.rag.chunker import Chunk

        all_hits.append(Hit(Chunk("graph", graph_block, "knowledge-graph", "GraphRAG reasoning",
                                  {"title": "Maintenance knowledge graph", "doc_type": "graph"}), 1.0, 1.0, 1.0))
        trace.append(AgentTrace("graph_reasoning", "; ".join(f"{r['name']} {r['likelihood']:.0%}" for r in ranked[:3])))

    # 5. LLM planning
    plan = None
    if rag.llm.is_generative:
        ctx = RAGService._format_context(all_hits)
        msgs = [
            Message("system", WORK_ORDER_SYSTEM),
            Message("user", WORK_ORDER_USER.format(
                asset_name=asset.name, asset_id=asset.id, asset_type=asset.asset_type, criticality=asset.criticality,
                location=asset.location, severity=alert.severity, alert_message=alert.message,
                readings=readings, baseline=baseline, context=ctx)),
        ]
        try:
            plan = rag.llm.chat_json(msgs)
            trace.append(AgentTrace("plan", f"LLM ({rag.llm.primary.name}) drafted work order" if plan else "LLM output unusable"))
        except Exception as e:  # network etc.
            trace.append(AgentTrace("plan", f"LLM failed: {e}"))

    # 6. fallback
    if not plan:
        # use the whole matched SOP procedure, in document order, not just the top-ranked fragment
        sop = next((h.chunk.source for h in safety_hits if _extract_steps([h])), None)
        safety_texts = [c.text for c in rag.store.chunks if c.source == sop and "procedure" in c.section.lower()] if sop else []
        plan = _rule_based_plan(asset, alert, hits, safety_texts, ranked)
        trace.append(AgentTrace("fallback", "Rule-based planner used retrieved troubleshooting steps"))

    cited = []
    for n in plan.get("citations", []) or []:
        try:
            h = all_hits[int(n) - 1]
            cited.append({"n": int(n), "source": h.chunk.source, "section": h.chunk.section, "title": h.chunk.metadata.get("title", "")})
        except (ValueError, IndexError):
            continue

    steps = plan.get("steps") or []
    parts = plan.get("spare_parts") or []
    wo = WorkOrder(
        asset_id=asset.id,
        title=str(plan.get("title", "Corrective maintenance"))[:120],
        description=f"Auto-generated from alert #{alert.id}: {alert.message}",
        probable_cause=str(plan.get("probable_cause", "")),
        steps="\n".join(map(str, steps)) if isinstance(steps, list) else str(steps),
        safety_notes=str(plan.get("safety_notes", "")),
        spare_parts=", ".join(map(str, parts)) if isinstance(parts, list) else str(parts),
        priority=plan.get("priority") if plan.get("priority") in ("low", "medium", "high", "urgent") else _priority(asset, alert),
        estimated_hours=float(plan.get("estimated_hours") or 0),
        source="ai_agent",
        citations=json.dumps(cited),
    )
    session.add(wo)
    session.commit()
    session.refresh(wo)
    alert.work_order_id = wo.id
    session.add(alert)
    session.commit()
    trace.append(AgentTrace("create_work_order", f"WO-{wo.id} priority={wo.priority}"))
    return wo, trace
