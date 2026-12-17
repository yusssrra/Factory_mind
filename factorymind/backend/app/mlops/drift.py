"""Data-drift monitoring: current sensor distributions vs the production model's training reference.

PSI (population stability index) per asset x signal, with a KS test as a second opinion.
  PSI < 0.10 stable | 0.10-0.25 moderate | >= 0.25 significant
Drift on an asset that has an active fault alert is *explained* (the machine changed, not the data
distribution) and is not a retraining signal. Significant drift on many *healthy* assets at once (seasonal
ambient temperature, new product mix, re-calibrated sensors) is - the model is then recommended for retraining.
"""
from __future__ import annotations

import numpy as np
from scipy.stats import ks_2samp
from sqlmodel import Session, select

from app.agents.monitoring import load_history
from app.db.models import Asset
from app.ml.anomaly import SIGNAL_LABELS, SIGNALS
from app.mlops.anomaly_model import faulty_assets

FLEET_TRIGGER = 0.4  # share of healthy assets with significant drift on a signal that triggers a retrain recommendation


def psi(reference: np.ndarray, current: np.ndarray, bins: int = 5) -> float:
    """Quantile-binned PSI. 5 bins keeps the small-sample bias (~(bins-1)(1/n_ref + 1/n_cur)) well below 0.1."""
    edges = np.unique(np.quantile(reference, np.linspace(0, 1, bins + 1)))
    if len(edges) < 3:
        return 0.0
    edges[0], edges[-1] = -np.inf, np.inf
    ref = np.histogram(reference, edges)[0] / len(reference)
    cur = np.histogram(current, edges)[0] / len(current)
    ref, cur = np.clip(ref, 1e-4, None), np.clip(cur, 1e-4, None)
    return float(np.sum((cur - ref) * np.log(cur / ref)))


def level(p: float, ks_p: float = 0.0, effect: float = 1.0) -> str:
    """Statistically AND practically significant: PSI band, KS p-value and standardised mean shift."""
    if p >= 0.25 and ks_p < 0.01 and effect >= 0.5:
        return "significant"
    if p >= 0.1 and ks_p < 0.05 and effect >= 0.25:
        return "moderate"
    return "stable"


def report(session: Session, artifact: dict | None, window: int = 72) -> dict:
    if not artifact:
        return {"assets": [], "fleet": {}, "retraining_recommended": False, "summary": "No production anomaly model"}
    faulty = faulty_assets(session)
    assets_out = []
    fleet: dict[str, dict] = {s: {"healthy_assets": 0, "drifting": 0, "assets": []} for s in SIGNALS}
    for a in session.exec(select(Asset).order_by(Asset.id)).all():
        entry = artifact["per_asset"].get(a.id)
        if not entry:
            continue
        ref = np.asarray(entry["reference"])
        cur = load_history(session, a.id)[-window:]
        if len(cur) < 12:
            continue
        sigs = []
        for j, s in enumerate(SIGNALS):
            if np.std(ref[:, j]) == 0:
                continue
            p = psi(ref[:, j], cur[:, j])
            ks = ks_2samp(ref[:, j], cur[:, j])
            shift = float(np.mean(cur[:, j]) - np.mean(ref[:, j]))
            effect = abs(shift) / (float(np.std(ref[:, j])) or 1e-9)
            lv = level(p, float(ks.pvalue), effect)
            sigs.append({"signal": s, "label": SIGNAL_LABELS[s], "psi": round(p, 3), "ks_stat": round(float(ks.statistic), 3),
                         "ks_p": float(f"{ks.pvalue:.2e}"), "mean_shift": round(shift, 3), "effect_size": round(effect, 2), "level": lv})
            if a.id not in faulty:
                fleet[s]["healthy_assets"] += 1
                if lv == "significant":
                    fleet[s]["drifting"] += 1
                    fleet[s]["assets"].append(a.id)
        worst = max((x["psi"] for x in sigs), default=0)
        rank = {"stable": 0, "moderate": 1, "significant": 2}
        status = max((x["level"] for x in sigs), key=lambda v: rank[v], default="stable")
        assets_out.append({"asset_id": a.id, "has_active_fault": a.id in faulty, "max_psi": round(worst, 3),
                           "status": status, "explained_by_fault": a.id in faulty and status == "significant", "signals": sigs})

    triggers = []
    for s, f in fleet.items():
        f["share"] = round(f["drifting"] / f["healthy_assets"], 2) if f["healthy_assets"] else 0
        if f["healthy_assets"] and f["share"] >= FLEET_TRIGGER:
            triggers.append(f"{SIGNAL_LABELS[s]} drifted on {f['drifting']}/{f['healthy_assets']} healthy assets")
    explained = [x["asset_id"] for x in assets_out if x["explained_by_fault"]]
    summary = ("Fleet-wide data drift: " + "; ".join(triggers) + ". Retraining recommended.") if triggers else \
        "No fleet-wide drift." + (f" Drift on {', '.join(explained)} is explained by active faults (not a retraining signal)." if explained else "")
    return {"assets": assets_out, "fleet": fleet, "retraining_recommended": bool(triggers), "triggers": triggers,
            "summary": summary, "window_readings": window}
