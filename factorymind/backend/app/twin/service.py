"""Digital twin: a live virtual representation of every machine.

Machine twin = structure (components from the knowledge graph, with schematic layout and sensor mounts)
             + state (latest readings vs baseline and limits, per-component health)
             + behaviour (health history, degradation forecast, predicted failure date from the production RUL model)
Plant twin   = all machine twins on the plant floor plan, with a forecast slider (health at +N days).

Component health is derived through the graph: each component's failure modes manifest as symptoms, symptoms
are detected by signals, so a component's risk is the weighted deviation of the signals that observe its
failure modes. Components none of whose failure modes are sensor-observable are reported as "not instrumented".
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import numpy as np
from sqlmodel import Session, func, select

from app.agents.monitoring import analyse, load_history
from app.config import settings
from app.db.models import Alert, Asset, SensorReading, WorkOrder
from app.graph import get_graph
from app.ml.anomaly import LIMITS, SIGNAL_LABELS, SIGNALS
from app.ml.health import FAILURE_THRESHOLD, health_series, signal_deviation

FORECAST_DAYS = 30


def _forecast(daily: list[float]) -> tuple[list[float], list[float], float | None]:
    """Linear trend on the last 7 daily health values -> 30-day forecast, uncertainty band, threshold-crossing day."""
    y = np.array(daily[-7:])
    if len(y) < 3:
        flat = [daily[-1] if daily else 100.0] * (FORECAST_DAYS + 1)
        return flat, [0.0] * (FORECAST_DAYS + 1), None
    x = np.arange(len(y))
    slope, icpt = np.polyfit(x, y, 1)
    slope = min(slope, 0.0)  # health does not self-heal without maintenance
    resid = float(np.std(y - (slope * x + icpt))) if len(y) > 2 else 1.0
    start = float(y[-1])
    fc = [float(np.clip(start + slope * d, 0, 100)) for d in range(FORECAST_DAYS + 1)]
    band = [round(max(1.0, resid) * float(np.sqrt(1 + d / 3)), 1) for d in range(FORECAST_DAYS + 1)]
    cross = (start - FAILURE_THRESHOLD) / -slope if slope < -1e-6 and start > FAILURE_THRESHOLD else (0.0 if start <= FAILURE_THRESHOLD else None)
    return [round(v, 1) for v in fc], band, (round(cross, 1) if cross is not None else None)


def _daily_health(asset_type: str, hist: np.ndarray, base) -> list[float]:
    if len(hist) < 24:
        return [100.0]
    hs = health_series(asset_type, hist, base=base)
    n = len(hs) // 24
    return [round(float(np.mean(hs[len(hs) - (n - i) * 24: len(hs) - (n - i - 1) * 24])), 1) for i in range(n)]


def component_health(asset_type: str, asset_health: float, ranked_all: list[dict]) -> list[dict]:
    """Apportion the machine's health loss to components by the graph likelihood of their failure modes
    (sensor evidence -> symptoms -> failure modes -> component). The most suspect component carries the
    machine's health; the others are scaled by their relative likelihood."""
    g = get_graph().g
    share: dict[str, float] = {}
    top: dict[str, tuple[float, str]] = {}
    for r in ranked_all:
        share[r["component_id"]] = share.get(r["component_id"], 0) + r["likelihood"]
        if r["likelihood"] > top.get(r["component_id"], (0, ""))[0]:
            top[r["component_id"]] = (r["likelihood"], r["name"])
    max_share = max(share.values(), default=0) or 1
    loss = max(0.0, 100 - asset_health)
    out = []
    for _, comp in g.out(f"type:{asset_type}", "HAS_COMPONENT"):
        observable = any(g.out(sym.id, "DETECTED_BY") for _, fm in g.out(comp.id, "HAS_FAILURE_MODE") for _, sym in g.out(fm.id, "MANIFESTS_AS"))
        rel = share.get(comp.id, 0) / max_share
        health = round(100 - loss * rel, 1) if observable else None
        t = top.get(comp.id)
        out.append({"id": comp.id, "key": comp.props["key"], "name": comp.name, "layout": comp.props.get("layout", []),
                    "health": health, "instrumented": observable, "likelihood_share": round(share.get(comp.id, 0), 3),
                    "sensors": [n.props["key"] for _, n in g.out(comp.id, "INSTRUMENTED_BY")],
                    "top_risk": t[1] if t and t[0] >= 0.05 else None})
    return out


def machine_twin(session: Session, asset: Asset) -> dict:
    hist = load_history(session, asset.id)
    findings, health, rul, a_tag, r_tag, entry = analyse(session, asset, hist)
    base = np.asarray(entry["median"]) if entry else (np.median(hist[:72], axis=0) if len(hist) else np.zeros(len(SIGNALS)))
    last6 = hist[-6:] if len(hist) else np.zeros((1, len(SIGNALS)))
    now = last6.mean(axis=0)
    dev_now = signal_deviation(asset.asset_type, last6, base).mean(axis=0) if len(hist) else np.zeros(len(SIGNALS))
    limits = LIMITS.get(asset.asset_type, {})
    finding_by_sig = {f.signal: f for f in findings}

    signals = []
    for j, s in enumerate(SIGNALS):
        if base[j] == 0 and now[j] == 0:
            continue
        f = finding_by_sig.get(s)
        signals.append({"signal": s, "label": SIGNAL_LABELS[s], "value": round(float(hist[-1, j]), 2) if len(hist) else None,
                        "avg_6h": round(float(now[j]), 2), "baseline": round(float(base[j]), 2), "limits": limits.get(s),
                        "deviation": round(float(dev_now[j]), 2), "status": f.severity if f else "ok",
                        "message": f.message if f else ""})

    daily = _daily_health(asset.asset_type, hist, base)
    fc, band, trend_fail = _forecast(daily)
    latest = session.exec(select(func.max(SensorReading.ts)).where(SensorReading.asset_id == asset.id)).one()
    graph = get_graph()
    ranked = graph.rank_failure_modes(asset.asset_type, graph.symptoms_from_findings(asset.asset_type, findings), asset.id, top=50)
    return {
        "asset": asset.model_dump(),
        "as_of": latest.isoformat() if latest else None,
        "models": {"anomaly": a_tag, "rul": r_tag},
        "health": health, "rul_days": rul,
        "predicted_failure_date": (latest + timedelta(days=rul)).date().isoformat() if latest and rul is not None else None,
        "signals": signals,
        "components": component_health(asset.asset_type, health, ranked),
        "degradation": {"history": daily, "forecast": fc, "band": band, "trend_crosses_threshold_in_days": trend_fail,
                        "failure_threshold": FAILURE_THRESHOLD},
        "likely_failure_modes": [{"name": r["name"], "component": r["component"], "likelihood": r["likelihood"]} for r in ranked[:3]],
        "open_alerts": len(session.exec(select(Alert).where(Alert.asset_id == asset.id, Alert.acknowledged == False)).all()),  # noqa: E712
        "open_work_orders": len(session.exec(select(WorkOrder).where(WorkOrder.asset_id == asset.id, WorkOrder.status.in_(["open", "in_progress"]))).all()),
    }


def plant_twin(session: Session) -> dict:
    layout = json.loads((settings.data_dir / "plant_layout.json").read_text())
    machines = []
    for a in session.exec(select(Asset).order_by(Asset.id)).all():
        hist = load_history(session, a.id)
        _, health, rul, _, _, entry = analyse(session, a, hist)
        base = np.asarray(entry["median"]) if entry else None
        daily = _daily_health(a.asset_type, hist, base)
        fc, _, _ = _forecast(daily)
        if rul is not None:  # align the forecast with the production RUL model where it predicts a failure
            fc = [round(max(0.0, health - (health - FAILURE_THRESHOLD) * d / max(rul, 0.1)), 1) for d in range(FORECAST_DAYS + 1)]
        pos = layout["assets"].get(a.id, {"x": 50, "y": 50})
        machines.append({"id": a.id, "name": a.name, "asset_type": a.asset_type, "status": a.status, "criticality": a.criticality,
                         "health": health, "rul_days": rul, "forecast": fc, "x": pos["x"], "y": pos["y"],
                         "open_alerts": len(session.exec(select(Alert).where(Alert.asset_id == a.id, Alert.acknowledged == False)).all())})  # noqa: E712
    return {"layout": {k: layout[k] for k in ("width", "height", "zones")}, "machines": machines,
            "generated_at": datetime.now(UTC).isoformat(), "forecast_days": FORECAST_DAYS}
