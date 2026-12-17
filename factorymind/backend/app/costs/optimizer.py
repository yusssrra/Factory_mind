"""Maintenance cost optimisation (v2): preventive maintenance now vs expected breakdown cost, scheduled into planned
shutdown windows, with an optimal labour-constrained selection.

For each asset over a planning horizon H:
  Failure risk      - lognormal time-to-failure centred on the production RUL model (sigma 0.5); assets without a trend
                      get a health-adjusted background hazard (MTBF ~2 years).
  Failure modes     - the top 3 GraphRAG failure modes weighted by likelihood (not just the most likely one): expected
                      breakdown cost = sum(likelihood_i x breakdown_cost_i).
  Breakdown cost_i  = parts_i x collateral_i + overtime labour + full downtime (repair + emergency parts wait <= 2 d).
  Preventive cost   = parts + labour (+ 0.5 h inspection per other plausible mode) + production loss:
                      0 inside a planned shutdown window, planned_downtime_factor x downtime/h outside one.
  Residual risk     = P(fail before missing parts arrive) x expected breakdown cost.
  Net benefit       = P(fail <= H) x expected breakdown - preventive - residual risk.
Scheduling: each job goes into the latest planned window before its deadline (0.7 x RUL, or H) that is long enough;
otherwise a dedicated planned stop is needed. Selection: urgent jobs are forced; the rest are chosen by 0/1 knapsack
on technician-hours to maximise total net benefit (optimal, not greedy).
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlmodel import Session, select

from app.agents.monitoring import analyse
from app.config import settings
from app.db.models import Asset, CostProfile
from app.graph import get_graph

SIGMA = 0.5
BASE_MTBF_DAYS = 730
OVERTIME = 1.5
EMERGENCY_WAIT_CAP_DAYS = 2
INSPECT_HOURS = 0.5
ROUTINE = {"name": "Routine preventive maintenance", "component": "-", "repair_hours": 2, "breakdown_hours": 8, "collateral_factor": 1.5,
           "parts": [{"part_no": "consumables", "name": "Lubricants & consumables", "cost_inr": 2000, "stock": 1, "lead_time_days": 0}],
           "procedure": "Routine preventive maintenance", "likelihood": 1.0}


def _phi(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def p_fail(days: float, rul: float | None, health: float) -> float:
    if days <= 0:
        return 0.0
    if rul is not None:
        return _phi((math.log(days) - math.log(max(rul, 0.05))) / SIGMA)
    lam = (1 / BASE_MTBF_DAYS) * math.exp(4 * (1 - health / 100))
    return 1 - math.exp(-lam * days)


def profile(session: Session, asset_id: str) -> CostProfile:
    return session.get(CostProfile, asset_id) or CostProfile(asset_id=asset_id)


def shutdown_windows(horizon_days: int, now: datetime | None = None) -> list[dict]:
    cfg = json.loads((settings.data_dir / "costs.json").read_text()).get("shutdown_windows", {})
    tz = ZoneInfo(settings.timezone)
    now = now or datetime.now(tz)
    out = []
    for d in range(horizon_days + 1):
        day = (now + timedelta(days=d)).date()
        for w in cfg.get("weekly", []):
            if day.weekday() == w["weekday"]:
                out.append((day, w))
        for w in cfg.get("monthly", []):
            if day.day == w["day"]:
                out.append((day, w))
    res = []
    for day, w in out:
        hh, mm = map(int, w["start"].split(":"))
        start = datetime(day.year, day.month, day.day, hh, mm, tzinfo=tz)
        if start > now:
            res.append({"start": start.isoformat(), "date": day.isoformat(), "hours": w["hours"], "label": w["label"],
                        "days_from_now": round((start - now).total_seconds() / 86400, 2)})
    return sorted(res, key=lambda x: x["start"])


def _modes(session: Session, asset: Asset, findings) -> list[dict]:
    g = get_graph()
    ranked = g.rank_failure_modes(asset.asset_type, g.symptoms_from_findings(asset.asset_type, findings), asset.id, top=3)
    if not ranked:
        return [ROUTINE]
    tot = sum(r["likelihood"] for r in ranked) or 1
    return [{"name": r["name"], "component": r["component"], "repair_hours": r["repair_hours"] or 2,
             "breakdown_hours": r["breakdown_hours"] or 8, "collateral_factor": r["collateral_factor"] or 1.5,
             "parts": (r.get("procedure") or {}).get("parts") or [], "procedure": (r.get("procedure") or {}).get("name"),
             "likelihood": r["likelihood"] / tot} for r in ranked]


def evaluate_asset(session: Session, asset: Asset, horizon_days: int, windows: list[dict] | None = None) -> dict:
    cp = profile(session, asset.id)
    findings, health, rul, *_ = analyse(session, asset)
    modes = _modes(session, asset, findings)
    top = modes[0]
    crew = cp.technicians_per_job * cp.labour_rate_per_hour

    def breakdown_of(m: dict) -> dict:
        lead = max((p["lead_time_days"] for p in m["parts"] if not p["stock"]), default=0)
        return {"parts": sum(p["cost_inr"] for p in m["parts"]) * m["collateral_factor"],
                "labour": m["breakdown_hours"] * crew * OVERTIME,
                "downtime": (m["breakdown_hours"] + min(lead, EMERGENCY_WAIT_CAP_DAYS) * 24) * cp.downtime_cost_per_hour}

    per_mode = [{"name": m["name"], "likelihood": round(m["likelihood"], 3), "cost": round(sum(breakdown_of(m).values()))} for m in modes]
    bd_parts = {k: sum(m["likelihood"] * breakdown_of(m)[k] for m in modes) for k in ("parts", "labour", "downtime")}
    breakdown_total = sum(bd_parts.values())

    job_hours = top["repair_hours"] + INSPECT_HOURS * (len(modes) - 1 if top is not ROUTINE else 0)
    parts_cost = sum(p["cost_inr"] for p in top["parts"])
    missing = [p for p in top["parts"] if not p["stock"]]
    lead = max((p["lead_time_days"] for p in missing), default=0)

    deadline = (rul * 0.7) if rul is not None else horizon_days
    earliest = lead  # cannot do the job before the parts arrive
    window = None
    for w in reversed(windows or []):  # latest suitable window before the deadline maximises useful life
        if earliest <= w["days_from_now"] <= deadline and w["hours"] >= job_hours:
            window = w
            break
    prod_loss = 0.0 if window else job_hours * cp.downtime_cost_per_hour * cp.planned_downtime_factor
    preventive = {"parts": parts_cost, "labour": job_hours * crew, "production_loss": prod_loss}
    preventive_total = sum(preventive.values())
    residual = p_fail(lead, rul, health) * breakdown_total if lead else 0.0

    pf_h = p_fail(horizon_days, rul, health)
    expected_bd = pf_h * breakdown_total
    net = expected_bd - preventive_total - residual
    labour_hours = job_hours * cp.technicians_per_job
    urgent = (rul is not None and rul <= 3) or p_fail(7, rul, health) >= 0.5

    if urgent:
        action = "Urgent: maintain in the next shift" + (" (planned stop outside shutdown window)" if not window else f" - use {window['label']} {window['date']}")
    elif net > 0:
        action = f"Do in {window['label']} on {window['date']}" if window else f"Schedule a planned stop within {max(1, int(deadline))} days"
    elif health < 85 or rul is not None:
        action = "Monitor (condition-based); re-evaluate weekly"
    else:
        action = "No extra action - keep routine PM plan"

    part_actions = []
    for p in missing:
        msg = f"Order {p['part_no']} ({p['name']}) now - lead time {p['lead_time_days']} d"
        if rul is not None and p["lead_time_days"] >= rul:
            msg += f", longer than predicted RUL ({rul} d): expedite"
        part_actions.append(msg)

    return {
        "asset_id": asset.id, "name": asset.name, "criticality": asset.criticality, "status": asset.status,
        "health": health, "rul_days": rul, "failure_mode": top["name"], "component": top["component"],
        "procedure": top["procedure"], "likelihood": round(top["likelihood"], 3) if top is not ROUTINE else None,
        "failure_modes_considered": per_mode,
        "p_fail_horizon": round(pf_h, 3), "p_fail_7d": round(p_fail(7, rul, health), 3),
        "preventive_cost": round(preventive_total), "preventive_breakdown": {k: round(v) for k, v in preventive.items()},
        "residual_risk_cost": round(residual),
        "breakdown_cost": round(breakdown_total), "breakdown_breakdown": {k: round(v) for k, v in bd_parts.items()},
        "expected_breakdown_cost": round(expected_bd), "net_benefit": round(net),
        "roi": round(net / preventive_total, 2) if preventive_total else None,
        "labour_hours": round(labour_hours, 1), "job_hours": job_hours, "urgent": urgent, "action": action,
        "window": window, "deadline_days": round(deadline, 1), "part_actions": part_actions,
        "downtime_cost_per_hour": cp.downtime_cost_per_hour,
    }


def knapsack(items: list[dict], capacity: float, step: float = 0.5) -> set[int]:
    """0/1 knapsack on labour hours maximising net benefit. Returns indices chosen."""
    cap = int(capacity / step + 1e-9)
    w = [max(1, int(math.ceil(it["labour_hours"] / step))) for it in items]
    v = [it["net_benefit"] for it in items]
    best = [[0.0] * (cap + 1) for _ in range(len(items) + 1)]
    for i in range(1, len(items) + 1):
        for c in range(cap + 1):
            best[i][c] = best[i - 1][c]
            if w[i - 1] <= c and best[i - 1][c - w[i - 1]] + v[i - 1] > best[i][c]:
                best[i][c] = best[i - 1][c - w[i - 1]] + v[i - 1]
    chosen, c = set(), cap
    for i in range(len(items), 0, -1):
        if best[i][c] != best[i - 1][c]:
            chosen.add(i - 1)
            c -= w[i - 1]
    return chosen


def optimise(session: Session, horizon_days: int = 30, labour_hours: float = 40) -> dict:
    windows = shutdown_windows(horizon_days)
    items = [evaluate_asset(session, a, horizon_days, windows) for a in session.exec(select(Asset)).all()]
    urgent = [i for i in items if i["urgent"]]
    used = sum(i["labour_hours"] for i in urgent)
    candidates = [i for i in items if not i["urgent"] and i["net_benefit"] > 0]
    chosen = knapsack(candidates, max(0.0, labour_hours - used))
    for i in urgent:
        i["scheduled"] = True
    for k, i in enumerate(candidates):
        i["scheduled"] = k in chosen
        if not i["scheduled"]:
            i["deferred_reason"] = "labour budget exhausted"
        else:
            used += i["labour_hours"]
    for i in items:
        if "scheduled" not in i:
            i["scheduled"] = False
            i["deferred_reason"] = "not cost-justified yet"
    items.sort(key=lambda x: (not x["urgent"], not x["scheduled"], -x["net_benefit"]))
    for rank, i in enumerate(items, 1):
        i["priority_rank"] = rank
    sched = [i for i in items if i["scheduled"]]
    do_nothing = sum(i["expected_breakdown_cost"] for i in items)
    plan_cost = sum(i["preventive_cost"] + i["residual_risk_cost"] for i in sched) + \
        sum(i["expected_breakdown_cost"] for i in items if not i["scheduled"])
    return {
        "horizon_days": horizon_days, "labour_budget_hours": labour_hours, "labour_hours_used": round(used, 1),
        "over_budget": used > labour_hours, "currency": "INR", "items": items, "shutdown_windows": windows,
        "summary": {
            "expected_cost_do_nothing": round(do_nothing),
            "expected_cost_with_plan": round(plan_cost),
            "expected_savings": round(do_nothing - plan_cost),
            "jobs_scheduled": len(sched),
            "jobs_in_shutdown_windows": len([i for i in sched if i["window"]]),
            "parts_to_order": [a for i in items for a in i["part_actions"]],
        },
        "assumptions": {"ttf_distribution": f"lognormal around predicted RUL, sigma={SIGMA}", "failure_modes": "top-3 GraphRAG, likelihood-weighted",
                        "selection": "urgent forced + 0/1 knapsack on technician-hours", "background_mtbf_days": BASE_MTBF_DAYS,
                        "overtime_factor": OVERTIME, "emergency_parts_wait_cap_days": EMERGENCY_WAIT_CAP_DAYS},
    }
