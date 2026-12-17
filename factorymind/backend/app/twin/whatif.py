"""What-if simulation on a machine twin.

Starts from the twin's current health and the production RUL model's remaining life, which together give today's
degradation rate (health points per day). Operating changes then scale that rate with standard engineering rules:

  load     rolling-bearing life L10 ~ (C/P)^3, so wear rate ~ (load / reference load)^3
  heat     grease and insulation life roughly halve for every 15 °C rise (Arrhenius-type rule of thumb),
           so rate ~ 2^(dT/15)
  duty     rate ~ running hours per day / 24 (degradation happens while running)
  PM now   preventive maintenance today restores health to the post-maintenance level

These are first-order rules for comparing scenarios on a planning horizon. They are not a physics model of the
specific machine, and the output says so.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlmodel import Session

from app.db.models import Asset
from app.ml.health import FAILURE_THRESHOLD
from app.twin.service import machine_twin

POST_PM_HEALTH = 95.0
HORIZON_DAYS = 90
NOMINAL_RATE = 0.15  # health points/day when the model sees no degradation (healthy machine, slow wear-in)


def factors(load_pct: float, ambient_delta_c: float, hours_per_day: float) -> dict:
    load = max(load_pct, 10) / 100
    return {"load": round(load ** 3, 3), "temperature": round(2 ** (ambient_delta_c / 15), 3),
            "duty": round(max(0.0, min(hours_per_day, 24)) / 24, 3)}


def _series(start: float, rate: float, days: int) -> list[float]:
    return [round(max(0.0, start - rate * d), 1) for d in range(days + 1)]


def _days_to_threshold(start: float, rate: float) -> float | None:
    if start <= FAILURE_THRESHOLD:
        return 0.0
    return round((start - FAILURE_THRESHOLD) / rate, 1) if rate > 0 else None


def simulate(session: Session, asset: Asset, load_pct: float = 100, ambient_delta_c: float = 0,
             hours_per_day: float = 24, maintenance_now: bool = False, horizon_days: int = HORIZON_DAYS) -> dict:
    twin = machine_twin(session, asset)
    health, rul = float(twin["health"]), twin["rul_days"]
    if rul and rul > 0 and health > FAILURE_THRESHOLD:
        base_rate = (health - FAILURE_THRESHOLD) / rul
    else:
        base_rate = NOMINAL_RATE
    f = factors(load_pct, ambient_delta_c, hours_per_day)
    scen_rate = base_rate * f["load"] * f["temperature"] * f["duty"]
    if maintenance_now:  # restored condition wears at the nominal rate, scaled by the same operating factors
        start = max(health, POST_PM_HEALTH)
        scen_rate = min(scen_rate, NOMINAL_RATE * f["load"] * f["temperature"] * f["duty"])
    else:
        start = health
    horizon = max(7, min(int(horizon_days), 365))
    base_days, scen_days = _days_to_threshold(health, base_rate), _days_to_threshold(start, scen_rate)
    today = date.today()
    return {
        "asset_id": asset.id, "inputs": {"load_pct": load_pct, "ambient_delta_c": ambient_delta_c,
                                         "hours_per_day": hours_per_day, "maintenance_now": maintenance_now},
        "factors": f, "rate_multiplier": round(scen_rate / base_rate, 3) if base_rate else None,
        "failure_threshold": FAILURE_THRESHOLD, "horizon_days": horizon,
        "baseline": {"health": health, "rate_per_day": round(base_rate, 3), "days_to_threshold": base_days,
                     "date": (today + timedelta(days=base_days)).isoformat() if base_days is not None else None,
                     "series": _series(health, base_rate, horizon)},
        "scenario": {"health": start, "rate_per_day": round(scen_rate, 3), "days_to_threshold": scen_days,
                     "date": (today + timedelta(days=scen_days)).isoformat() if scen_days is not None else None,
                     "series": _series(start, scen_rate, horizon)},
        "rul_model": twin["models"]["rul"],
        "assumptions": "First-order scaling (load^3, 2^(dT/15), duty fraction) applied to the current degradation rate. "
                       "Use for comparing scenarios, not as a guaranteed failure date.",
    }
