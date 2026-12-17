"""GraphRAG reasoning over the maintenance knowledge graph.

  link_entities()        text -> symptoms, components, parts, error codes mentioned (entity linking)
  symptoms_from_findings sensor anomaly findings -> symptoms (via Symptom-[:DETECTED_BY]->Signal)
  rank_failure_modes()   evidence (symptom -> confidence, with source) -> ranked failure modes with
                         explanation paths, machine history, procedure, parts (stock / lead time), SOPs
  context_block()        compact, citable text of the graph facts for the LLM prompt
  doc_refs()             manual sections linked to the candidate procedures (graph-guided retrieval)
  subgraph()             nodes/edges for visualisation
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache

from app.config import settings
from app.graph.store import MemoryGraphStore, Neo4jGraphStore

log = logging.getLogger(__name__)

SEVERITY_CONF = {"critical": 1.0, "warning": 0.75, "info": 0.4}
CODE_RE = re.compile(r"\b([A-Z]{1,3}-\d{2,4}[A-Z]?|MPR-\d{2}[A-Z]?|[A-Z]{3}-TRIP)\b", re.I)


@dataclass
class Evidence:
    symptom: str  # symptom key, e.g. "high_vibration"
    confidence: float
    source: str  # sensor | text | error_code | audio | image
    detail: str = ""


@dataclass
class LinkedEntities:
    symptoms: list[Evidence] = field(default_factory=list)
    components: list[str] = field(default_factory=list)
    parts: list[str] = field(default_factory=list)
    codes: list[dict] = field(default_factory=list)


def _part_status(x: dict) -> str:
    if x["stock"]:
        return f"{x['part_no']} (in stock)"
    return f"{x['part_no']} (NOT in stock, lead time {x['lead_time_days']} d)"


def _phrase_in(alias: str, text: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(alias.lower())}(?![a-z0-9])", text) is not None


class GraphService:
    def __init__(self, store: MemoryGraphStore):
        self.g = store

    # ------------------------------------------------------------------ entity linking
    def link_entities(self, text: str, asset_type: str | None = None) -> LinkedEntities:
        out = LinkedEntities()
        low = text.lower()
        for s in self.g.by_label("Symptom"):
            hits = [a for a in s.props.get("aliases", []) if _phrase_in(a, low)]
            if hits:
                longest = max(hits, key=len)
                conf = 0.6 if len(longest) <= 5 else 0.75  # short generic words ("noise") count less
                out.symptoms.append(Evidence(s.props["key"], conf, "text", f'"{longest}"'))
        for c in self.g.by_label("Component"):
            if asset_type and c.props.get("asset_type") != asset_type:
                continue
            if any(_phrase_in(a, low) for a in c.props.get("aliases", [])):
                out.components.append(c.id)
        for p in self.g.by_label("SparePart"):
            if p.props["part_no"].lower() in low:
                out.parts.append(p.id)
        seen_codes: set[str] = set()
        for m in CODE_RE.finditer(text):
            code = self.g.get(f"code:{m.group(1).upper()}")
            if not code or code.id in seen_codes:
                continue
            seen_codes.add(code.id)
            raised_by = [n.props["key"] for _, n in self.g.out(code.id, "RAISED_BY")]
            if asset_type and asset_type not in raised_by:
                continue
            out.codes.append({"code": code.props["code"], "text": code.props["text"], "asset_type": raised_by[0] if raised_by else ""})
            for _, sym in self.g.out(code.id, "INDICATES"):
                out.symptoms.append(Evidence(sym.props["key"], 0.95, "error_code", f"{code.props['code']}: {code.props['text']}"))
        return out

    # ------------------------------------------------------------------ sensors -> symptoms
    def symptoms_for_type(self, asset_type: str) -> set[str]:
        keys = set()
        for _, comp in self.g.out(f"type:{asset_type}", "HAS_COMPONENT"):
            for _, fm in self.g.out(comp.id, "HAS_FAILURE_MODE"):
                keys |= {s.props["key"] for _, s in self.g.out(fm.id, "MANIFESTS_AS")}
        return keys

    def symptoms_from_findings(self, asset_type: str, findings) -> list[Evidence]:
        relevant = self.symptoms_for_type(asset_type)
        out = []
        for f in findings:
            if f.signal not in {"vibration_mm_s", "temperature_c", "current_a", "pressure_bar", "rpm"}:
                continue
            direction = "high" if f.value is None or f.baseline is None or f.value >= f.baseline else "low"
            for e, sym in self.g.in_(f"signal:{f.signal}", "DETECTED_BY"):
                if sym.props["key"] in relevant and e.props.get("direction", "high") == direction:
                    out.append(Evidence(sym.props["key"], SEVERITY_CONF.get(f.severity, 0.5), "sensor", f.message))
        return out

    @staticmethod
    def merge(evidence: list[Evidence]) -> dict[str, list[Evidence]]:
        by: dict[str, list[Evidence]] = {}
        for e in evidence:
            by.setdefault(e.symptom, []).append(e)
        return by

    # ------------------------------------------------------------------ ranking
    def machine_events(self, asset_id: str) -> list[dict]:
        evs = []
        for _, ev in self.g.in_(f"machine:{asset_id}", "ON_MACHINE"):
            fm = next((n for _, n in self.g.out(ev.id, "DIAGNOSED_AS")), None)
            evs.append({"id": ev.id, "date": ev.props.get("date", ""), "issue": ev.props.get("issue", ""),
                        "root_cause": ev.props.get("root_cause", ""), "failure_mode": fm.id if fm else None,
                        "failure_mode_name": fm.name if fm else None, "downtime_hours": ev.props.get("downtime_hours", 0)})
        return sorted(evs, key=lambda e: e["date"], reverse=True)

    def procedure_info(self, fm_id: str) -> dict | None:
        proc = next((n for _, n in self.g.out(fm_id, "RESOLVED_BY")), None)
        if not proc:
            return None
        parts = [{"part_no": p.props["part_no"], "name": p.name, "cost_inr": p.props["cost_inr"],
                  "lead_time_days": p.props["lead_time_days"], "stock": p.props["stock"]}
                 for _, p in self.g.out(proc.id, "REQUIRES_PART")]
        sops = [s.props["code"] for _, s in self.g.out(proc.id, "FOLLOWS")]
        docs = [{"source": d.props["source"], "section": d.props.get("section", "")} for _, d in self.g.out(proc.id, "DOCUMENTED_IN")]
        return {"id": proc.id, "name": proc.name, "parts": parts, "sops": sops, "docs": docs}

    def failure_modes_for_type(self, asset_type: str):
        for _, comp in self.g.out(f"type:{asset_type}", "HAS_COMPONENT"):
            for _, fm in self.g.out(comp.id, "HAS_FAILURE_MODE"):
                yield comp, fm

    def rank_failure_modes(self, asset_type: str, evidence: list[Evidence], asset_id: str | None = None, top: int = 5) -> list[dict]:
        ev = self.merge(evidence)
        history = self.machine_events(asset_id) if asset_id else []
        hist_count: dict[str, list[str]] = {}
        for h in history:
            if h["failure_mode"]:
                hist_count.setdefault(h["failure_mode"], []).append(h["date"])

        results = []
        for comp, fm in self.failure_modes_for_type(asset_type):
            sym_edges = [(e.props.get("weight", 0.5), s) for e, s in self.g.out(fm.id, "MANIFESTS_AS")]
            total_w = sum(w for w, _ in sym_edges) or 1
            matched, missing, support, covered_w = [], [], 0.0, 0.0
            for w, s in sym_edges:
                key = s.props["key"]
                if key in ev:
                    conf = max(e.confidence for e in ev[key])
                    support += w * conf
                    covered_w += w
                    matched.append({"symptom": key, "name": s.name, "weight": w, "confidence": round(conf, 2),
                                    "sources": sorted({e.source for e in ev[key]}), "detail": ev[key][0].detail})
                else:
                    missing.append({"symptom": key, "name": s.name, "weight": w})
            if not matched:
                continue
            past = hist_count.get(fm.id, [])
            rpn = fm.props.get("rpn")
            # small prior from the plant's FMEA (RPN 1-1000): breaks ties towards the risks the plant rated highest
            score = support * (0.5 + 0.5 * covered_w / total_w) + 0.08 * min(len(past), 3) + (0.1 * rpn / 1000 if rpn else 0)
            path = [f"{asset_id or asset_type} → {comp.name} → {fm.name}"] + [
                f"{fm.name} —manifests as→ {m['name']} (w={m['weight']}, observed via {', '.join(m['sources'])})" for m in matched]
            if rpn:
                path.append(f"{fm.name}: FMEA RPN {rpn} (S{fm.props.get('s')}×O{fm.props.get('o')}×D{fm.props.get('d')})")
            if past:
                path.append(f"{fm.name} ←diagnosed as— {len(past)} past event(s) on this machine ({', '.join(past[:3])})")
            results.append({
                "id": fm.id, "name": fm.name, "component": comp.name, "component_id": comp.id,
                "severity": fm.props.get("severity"), "rpn": rpn, "score": round(score, 3), "matched": matched,
                "missing": sorted(missing, key=lambda m: -m["weight"])[:3], "history": past,
                "repair_hours": fm.props.get("repair_hours"), "breakdown_hours": fm.props.get("breakdown_hours"),
                "collateral_factor": fm.props.get("collateral_factor", 1.0),
                "procedure": self.procedure_info(fm.id), "paths": path,
            })
        results.sort(key=lambda r: r["score"], reverse=True)
        total = sum(r["score"] for r in results) or 1
        for r in results:
            r["likelihood"] = round(r["score"] / total, 3)
        return results[:top]

    # ------------------------------------------------------------------ prompt context
    def context_block(self, ranked: list[dict], asset_label: str, codes: list[dict] | None = None) -> str:
        if not ranked and not codes:
            return ""
        lines = [f"Knowledge-graph reasoning for {asset_label} (relative likelihood from observed symptoms, component structure and this machine's history):"]
        for c in codes or []:
            lines.append(f"- Error code {c['code']}: {c['text']}")
        for r in ranked[:3]:
            ev = ", ".join(f"{m['name']} [{'/'.join(m['sources'])}]" for m in r["matched"])
            line = f"- {r['name']} on {r['component']}: likelihood {r['likelihood']:.0%}; evidence: {ev}"
            if r["history"]:
                line += f"; occurred before on this machine ({', '.join(r['history'][:2])})"
            if r["missing"]:
                line += f"; to confirm, check: {', '.join(m['name'] for m in r['missing'][:2])}"
            lines.append(line)
            p = r["procedure"]
            if p:
                parts = "; ".join(_part_status(x) for x in p["parts"])
                lines.append(f"  Fix: {p['name']}" + (f" per {', '.join(p['sops'])}" if p["sops"] else "") + (f"; parts: {parts}" if parts else ""))
        return "\n".join(lines)

    def doc_refs(self, ranked: list[dict], top: int = 3) -> list[tuple[str, str]]:
        refs = []
        for r in ranked[:top]:
            for d in (r.get("procedure") or {}).get("docs", []):
                if (d["source"], d["section"]) not in refs:
                    refs.append((d["source"], d["section"]))
        return refs

    # ------------------------------------------------------------------ visualisation
    def subgraph(self, asset_id: str | None = None, asset_type: str | None = None) -> dict:
        keep: set[str] = set()
        if asset_id:
            m = self.g.get(f"machine:{asset_id}")
            if not m:
                return {"nodes": [], "edges": []}
            keep.add(m.id)
            asset_type = next((n.props["key"] for _, n in self.g.out(m.id, "INSTANCE_OF")), asset_type)
            keep |= {e.id for _, e in self.g.in_(m.id, "ON_MACHINE")}
        if asset_type:
            t = f"type:{asset_type}"
            keep.add(t)
            for _, comp in self.g.out(t, "HAS_COMPONENT"):
                keep.add(comp.id)
                keep |= {s.id for _, s in self.g.out(comp.id, "INSTRUMENTED_BY")}
                for _, fm in self.g.out(comp.id, "HAS_FAILURE_MODE"):
                    keep.add(fm.id)
                    keep |= {s.id for _, s in self.g.out(fm.id, "MANIFESTS_AS")}
                    for _, p in self.g.out(fm.id, "RESOLVED_BY"):
                        keep.add(p.id)
                        keep |= {x.id for _, x in self.g.out(p.id, "REQUIRES_PART")}
                        keep |= {x.id for _, x in self.g.out(p.id, "FOLLOWS")}
            keep |= {c.id for _, c in self.g.in_(t, "RAISED_BY")}
            for ev in [n for n in list(keep) if n.startswith("event:")]:
                keep |= {x.id for _, x in self.g.out(ev, "USED_PART")}
        else:
            keep = {n.id for n in self.g.nodes.values() if n.label not in ("Document",)}
        nodes = [{"id": n.id, "label": n.label, "name": n.name, "props": {k: v for k, v in n.props.items() if k not in ("aliases", "keywords", "layout")}}
                 for n in self.g.nodes.values() if n.id in keep]
        edges = [{"source": e.src, "target": e.dst, "rel": e.rel, "props": e.props}
                 for e in self.g.edges() if e.src in keep and e.dst in keep]
        return {"nodes": nodes, "edges": edges}


@lru_cache(maxsize=1)
def get_graph() -> GraphService:
    path = settings.storage_dir / "graph.json"
    if settings.graph_backend == "neo4j":
        try:
            store: MemoryGraphStore = Neo4jGraphStore(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password)
            log.info("Knowledge graph: Neo4j at %s (%d nodes)", settings.neo4j_uri, len(store.nodes))
            return GraphService(store)
        except Exception as e:  # keep the app usable if Neo4j is down
            log.error("Neo4j unavailable (%s) - falling back to in-memory graph", e)
    return GraphService(MemoryGraphStore(path))
