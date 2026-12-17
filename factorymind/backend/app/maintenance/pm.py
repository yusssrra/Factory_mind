"""Time-based preventive maintenance: plans per asset and automatic work-order generation when due."""
from __future__ import annotations

import json
import zlib
from datetime import date, timedelta

from sqlmodel import Session, select

from app.config import settings
from app.db.models import Asset, PMPlan, WorkOrder
from app.maintenance.workflow import prepare_new


def seed_plans(session: Session) -> int:
    if session.exec(select(PMPlan)).first():
        return 0
    cfg = json.loads((settings.data_dir / "pm_plans.json").read_text())["plans"]
    n = 0
    for a in session.exec(select(Asset)).all():
        for p in cfg.get(a.asset_type, []):
            # stagger last-done dates so the calendar has a realistic spread of due dates
            offset = (zlib.crc32((a.id + p["title"]).encode()) % max(p["interval_days"], 1)) if p["interval_days"] > 1 else 0
            last = date.today() - timedelta(days=offset)
            session.add(PMPlan(asset_id=a.id, title=p["title"], interval_days=p["interval_days"], last_done=last.isoformat(),
                               next_due=(last + timedelta(days=p["interval_days"])).isoformat(),
                               checklist=json.dumps(p["checklist"]), estimated_hours=p["estimated_hours"],
                               parts=json.dumps(p.get("parts", [])), required_skill=p.get("skill", "mechanical"), source=p.get("source", "")))
            n += 1
    session.commit()
    return n


def generate_due(session: Session, today: date | None = None, lead_days: int | None = None) -> list[WorkOrder]:
    """Create a preventive work order for every active plan due within the lead time that has no open WO yet."""
    today = today or date.today()
    horizon = today + timedelta(days=settings.pm_lead_days if lead_days is None else lead_days)
    created = []
    for plan in session.exec(select(PMPlan).where(PMPlan.active == True)).all():  # noqa: E712
        if not plan.next_due or date.fromisoformat(plan.next_due) > horizon:
            continue
        exists = session.exec(select(WorkOrder).where(WorkOrder.pm_plan_id == plan.id,
                                                      WorkOrder.status.notin_(["done", "verified", "cancelled"]))).first()
        if exists:
            continue
        parts = json.loads(plan.parts or "[]")
        wo = WorkOrder(asset_id=plan.asset_id, title=f"PM: {plan.title}", description=f"Preventive maintenance plan #{plan.id} ({plan.source})",
                       steps="\n".join(json.loads(plan.checklist)), spare_parts=", ".join(p["part_no"] for p in parts),
                       priority="medium", source="pm_plan", wo_type="preventive", estimated_hours=plan.estimated_hours,
                       required_skill=plan.required_skill, due_date=plan.next_due, pm_plan_id=plan.id, created_by="scheduler",
                       safety_notes="Isolate per SOP-SAF-001 before any hands-on work.")
        prepare_new(session, wo, "scheduler")
        session.add(wo)
        session.commit()
        session.refresh(wo)
        created.append(wo)
    return created


def calendar(session: Session, start: date, days: int = 42) -> list[dict]:
    """Projected PM occurrences in a window (for the calendar view)."""
    end = start + timedelta(days=days)
    out = []
    for plan in session.exec(select(PMPlan).where(PMPlan.active == True)).all():  # noqa: E712
        if not plan.next_due:
            continue
        d = date.fromisoformat(plan.next_due)
        while d < start:
            d += timedelta(days=plan.interval_days)
        while d < end:
            out.append({"date": d.isoformat(), "plan_id": plan.id, "asset_id": plan.asset_id, "title": plan.title,
                        "overdue": d < date.today(), "estimated_hours": plan.estimated_hours})
            if plan.interval_days < 1:
                break
            d += timedelta(days=plan.interval_days)
    return sorted(out, key=lambda x: x["date"])
