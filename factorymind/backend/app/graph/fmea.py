"""FMEA worksheet import -> knowledge graph.

Reliability teams already keep FMEA sheets (often in Excel). Importing them lets the graph reflect *this plant's*
failure modes instead of only the curated ontology.

CSV columns (header names are case-insensitive; extra columns are ignored):
  asset_type        required - ontology key (centrifugal_pump, induction_motor, air_compressor, cnc_spindle, conveyor)
  component         required - component key or name; created if it does not exist
  failure_mode      required - name of the failure mode
  effect            optional - effect of failure
  cause             optional - cause
  symptoms          optional - ';'-separated symptom keys or names, each optionally with ':weight' (default 0.6)
  severity          S, 1-10        occurrence  O, 1-10        detection   D, 1-10
  procedure         optional - procedure key (links RESOLVED_BY)
  repair_hours, breakdown_hours   optional numbers (used by the cost optimiser)

RPN = S x O x D is stored on the FailureMode node, together with a severity class (high >= 8, medium >= 5, low)
used by the rest of the system. A row matching an existing failure mode (same id or same name on the same asset
type) updates it instead of duplicating it. Every uploaded sheet is kept under storage/fmea/ and re-applied on graph
rebuild, so imports survive restarts and rebuilds.
"""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from app.config import settings
from app.graph.store import MemoryGraphStore

REQUIRED = ("asset_type", "component", "failure_mode")


class FMEAError(ValueError):
    pass


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:60]


def _num(v, lo=None, hi=None, field="value", row=0):
    if v is None or str(v).strip() == "":
        return None
    try:
        x = float(str(v).strip())
    except ValueError as e:
        raise FMEAError(f"row {row}: {field} '{v}' is not a number") from e
    if lo is not None and not (lo <= x <= hi):
        raise FMEAError(f"row {row}: {field} must be between {lo} and {hi} (got {v})")
    return x


def fmea_dir() -> Path:
    d = settings.storage_dir / "fmea"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _find_symptom(g: MemoryGraphStore, token: str) -> str | None:
    t = token.strip().lower()
    if g.get(f"symptom:{_slug(t)}"):
        return f"symptom:{_slug(t)}"
    for n in g.nodes.values():
        if n.label == "Symptom" and (t == str(n.props.get("name", "")).lower() or t in [a.lower() for a in n.props.get("aliases", [])]):
            return n.id
    return None


def _find_component(g: MemoryGraphStore, asset_type: str, token: str) -> str | None:
    t = token.strip().lower()
    if g.get(f"comp:{asset_type}.{_slug(t)}"):
        return f"comp:{asset_type}.{_slug(t)}"
    for _, c in g.out(f"type:{asset_type}", "HAS_COMPONENT"):
        if t == c.name.lower() or t in [a.lower() for a in c.props.get("aliases", [])]:
            return c.id
    return None


def parse(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    if not reader.fieldnames:
        raise FMEAError("empty file")
    rows = []
    for r in reader:
        rows.append({(k or "").strip().lower().replace(" ", "_"): (v or "").strip() for k, v in r.items()})
    missing = [c for c in REQUIRED if rows and c not in rows[0]]
    if missing:
        raise FMEAError(f"missing column(s): {', '.join(missing)}")
    return rows


def apply(g: MemoryGraphStore, text: str, source: str = "fmea") -> dict:
    rows = parse(text)
    created, updated, warnings = 0, 0, []
    rpns = []
    for i, r in enumerate(rows, start=2):  # row numbers as seen in a spreadsheet (header = row 1)
        if not any(r.values()):
            continue
        at = r["asset_type"]
        if not g.get(f"type:{at}"):
            raise FMEAError(f"row {i}: unknown asset_type '{at}'")
        if not r["component"] or not r["failure_mode"]:
            raise FMEAError(f"row {i}: component and failure_mode are required")
        s = _num(r.get("severity") or r.get("s"), 1, 10, "severity", i)
        o = _num(r.get("occurrence") or r.get("o"), 1, 10, "occurrence", i)
        d = _num(r.get("detection") or r.get("d"), 1, 10, "detection", i)
        rpn = int(s * o * d) if None not in (s, o, d) else None

        comp_id = _find_component(g, at, r["component"])
        if not comp_id:
            comp_id = f"comp:{at}.{_slug(r['component'])}"
            g.upsert_node(comp_id, "Component", name=r["component"], key=_slug(r["component"]), asset_type=at,
                          aliases=[r["component"].lower()], provenance=source)
            g.upsert_edge(f"type:{at}", "HAS_COMPONENT", comp_id)
            warnings.append(f"row {i}: new component '{r['component']}' added to {at}")

        # match an existing failure mode by id or by name on the same asset type
        fm_id = f"fm:{_slug(r['failure_mode'])}"
        existing = g.get(fm_id)
        if not existing:
            for n in g.nodes.values():
                if n.label == "FailureMode" and n.props.get("asset_type") == at and n.name.lower() == r["failure_mode"].lower():
                    fm_id, existing = n.id, n
                    break
        if existing is None:
            fm_id = f"fm:{at}.{_slug(r['failure_mode'])}"
            existing = g.get(fm_id)
        props = {"name": r["failure_mode"], "asset_type": at, "provenance": source}
        if existing is None:
            props.update(key=fm_id.split(":", 1)[1], severity="medium", repair_hours=4, breakdown_hours=10,
                         collateral_factor=1.3, keywords=[r["failure_mode"].lower()])
        if rpn is not None:
            props.update(rpn=rpn, s=int(s), o=int(o), d=int(d),
                         severity="high" if s >= 8 else "medium" if s >= 5 else "low")
        for k in ("effect", "cause"):
            if r.get(k):
                props[k] = r[k]
        for k in ("repair_hours", "breakdown_hours"):
            v = _num(r.get(k), field=k, row=i)
            if v is not None:
                props[k] = v
        g.upsert_node(fm_id, "FailureMode", **props)
        g.upsert_edge(comp_id, "HAS_FAILURE_MODE", fm_id)
        created += existing is None
        updated += existing is not None

        for tok in filter(None, (t.strip() for t in r.get("symptoms", "").split(";"))):
            name, _, w = tok.partition(":")
            sid = _find_symptom(g, name)
            if not sid:
                warnings.append(f"row {i}: unknown symptom '{name}' skipped")
                continue
            g.upsert_edge(fm_id, "MANIFESTS_AS", sid, weight=_num(w, 0, 1, "symptom weight", i) or 0.6, provenance=source)
        if r.get("procedure"):
            if g.get(f"proc:{r['procedure']}"):
                g.upsert_edge(fm_id, "RESOLVED_BY", f"proc:{r['procedure']}")
            else:
                warnings.append(f"row {i}: unknown procedure '{r['procedure']}' skipped")
        if rpn is not None:
            rpns.append({"failure_mode": r["failure_mode"], "asset_type": at, "rpn": rpn})
    return {"created": created, "updated": updated, "warnings": warnings,
            "top_rpn": sorted(rpns, key=lambda x: -x["rpn"])[:10]}


def save_and_apply(g: MemoryGraphStore, text: str, filename: str) -> dict:
    result = apply(g, text, source=f"fmea:{filename}")  # validate before keeping the file
    dest = fmea_dir() / (re.sub(r"[^A-Za-z0-9_.-]", "_", Path(filename).name) or "fmea.csv")
    dest.write_text(text)
    g.flush()
    result["stored_as"] = dest.name
    return result


def reapply_all(g: MemoryGraphStore) -> int:
    n = 0
    for p in sorted(fmea_dir().glob("*.csv")):
        try:
            apply(g, p.read_text(), source=f"fmea:{p.name}")
            n += 1
        except FMEAError:
            pass
    return n
