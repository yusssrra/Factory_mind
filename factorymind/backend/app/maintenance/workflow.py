"""Work-order lifecycle with digital permit-to-work.

    open --approve(planner)--> approved --issue_permit(planner)--> permit_issued --start(assignee)--> in_progress
         --complete(assignee: checklist done, parts used)--> done --verify(planner: permit closed)--> verified
    any open state --cancel(planner)--> cancelled

* Permit-to-work: every isolation point must be confirmed locked with a lock number before the permit is issued
  (LOTO per SOP-SAF-001). Work cannot start without a permit.
* Completion: all mandatory checklist items ticked; parts used are issued from stores (stock movement, reorder).
* Completion side effects: maintenance history, PM plan next-due date, alert ground truth, RAG + graph learning loop,
  CMMS status sync.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

from sqlmodel import Session, select

from app.auth import ROLES
from app.db.models import Alert, Asset, MaintenanceLog, PMPlan, SparePartStock, User, WorkOrder, utcnow
from app.maintenance import inventory

ISOLATION_POINTS = {
    "centrifugal_pump": ["Motor feeder breaker (MCC)", "Suction valve", "Discharge valve"],
    "induction_motor": ["Motor feeder breaker (MCC)", "Driven-equipment brake / coupling guard"],
    "air_compressor": ["Main isolator", "Air outlet valve (vented to 0 bar)", "Control power"],
    "cnc_spindle": ["Machine main isolator", "Pneumatic supply", "Spindle drive enable"],
    "conveyor": ["Drive isolator", "Pull-cord / emergency stop", "Gravity take-up blocked"],
}
DEFAULT_CHECKLIST = ["Permit and LOTO verified on site", "PPE worn as per SOP-SAF-001", "Work area cleaned, guards refitted",
                     "Test run done - readings recorded"]


class WorkflowError(ValueError):
    pass


def _level(user: User) -> int:
    return ROLES.index(user.role) if user.role in ROLES else 0


def _need(user: User, role: str) -> None:
    if _level(user) < ROLES.index(role):
        raise WorkflowError(f"Requires role '{role}' or higher")


def prepare_new(session: Session, wo: WorkOrder, creator: str = "") -> WorkOrder:
    """Fill defaults for a new work order (checklist, isolation points, skill)."""
    asset = session.get(Asset, wo.asset_id)
    if wo.checklist in ("", "[]"):
        steps = [s for s in (wo.steps or "").split("\n") if s.strip()][:8]
        wo.checklist = json.dumps([{"item": s, "done": False} for s in steps + DEFAULT_CHECKLIST])
    if wo.isolation_points in ("", "[]") and asset:
        wo.isolation_points = json.dumps([{"point": p, "locked": False, "lock_no": ""} for p in ISOLATION_POINTS.get(asset.asset_type, ["Main isolator"])])
    text = f"{wo.title} {wo.probable_cause}".lower()
    if any(k in text for k in ("winding", "insulation", "relay", "supply", "phase", "current", "electrical", "rotor bar")):
        wo.required_skill = "electrical"
    elif any(k in text for k in ("sensor", "transmitter", "calibration", "chiller alarm")):
        wo.required_skill = "instrumentation"
    wo.created_by = wo.created_by or creator
    if not wo.due_date:
        days = {"urgent": 0, "high": 2, "medium": 7, "low": 14}.get(wo.priority, 7)
        wo.due_date = (date.today() + timedelta(days=days)).isoformat()
    return wo


def approve(session: Session, wo: WorkOrder, user: User) -> WorkOrder:
    _need(user, "planner")
    if wo.status != "open":
        raise WorkflowError(f"Cannot approve a work order in status '{wo.status}'")
    wo.status, wo.approved_by, wo.approved_at = "approved", user.username, utcnow()
    _save(session, wo)
    # make sure parts are on their way
    asset = session.get(Asset, wo.asset_id)
    for p in _parts(wo.spare_parts):
        inventory.expedite_for_rul(session, p, asset.rul_days if asset else None, user.username)
    from app.integrations.cmms import export_work_order

    export_work_order(session, wo)
    return wo


def issue_permit(session: Session, wo: WorkOrder, user: User, isolation: list[dict]) -> WorkOrder:
    _need(user, "planner")
    if wo.status != "approved":
        raise WorkflowError("Permit can only be issued for an approved work order")
    required = {p["point"] for p in json.loads(wo.isolation_points or "[]")}
    given = {p["point"]: p for p in isolation}
    missing = [p for p in required if not (given.get(p, {}).get("locked") and str(given.get(p, {}).get("lock_no", "")).strip())]
    if missing:
        raise WorkflowError(f"LOTO incomplete - confirm lock and lock number for: {', '.join(sorted(missing))}")
    wo.isolation_points = json.dumps([given[p] for p in sorted(required)] + [p for p in isolation if p["point"] not in required])
    n = len(session.exec(select(WorkOrder).where(WorkOrder.permit_no != "")).all()) + 1
    wo.permit_no = f"PTW-{date.today():%Y%m%d}-{n:03d}"
    wo.status, wo.permit_issued_by, wo.permit_issued_at = "permit_issued", user.username, utcnow()
    _save(session, wo)
    asset = session.get(Asset, wo.asset_id)
    if asset:
        asset.status = "maintenance"
        session.add(asset)
        session.commit()
    return wo


def start(session: Session, wo: WorkOrder, user: User) -> WorkOrder:
    if wo.status != "permit_issued":
        raise WorkflowError("Work can start only after the permit-to-work is issued")
    if wo.assigned_to and wo.assigned_to != user.username and _level(user) < ROLES.index("planner"):
        raise WorkflowError(f"Assigned to {wo.assigned_to}")
    wo.assigned_to = wo.assigned_to or user.username
    wo.status, wo.started_at = "in_progress", utcnow()
    return _save(session, wo)


def update_checklist(session: Session, wo: WorkOrder, user: User, index: int, done: bool, note: str = "") -> WorkOrder:
    if wo.status not in ("permit_issued", "in_progress"):
        raise WorkflowError("Checklist can be updated only while work is permitted / in progress")
    items = json.loads(wo.checklist or "[]")
    if not 0 <= index < len(items):
        raise WorkflowError("Checklist item not found")
    items[index].update({"done": done, "note": note, "by": user.username, "at": utcnow().isoformat()})
    wo.checklist = json.dumps(items)
    return _save(session, wo)


def complete(session: Session, wo: WorkOrder, user: User, resolution_notes: str, parts_used: list[dict]) -> WorkOrder:
    if wo.status != "in_progress":
        raise WorkflowError("Only work in progress can be completed")
    if wo.assigned_to and wo.assigned_to != user.username and _level(user) < ROLES.index("planner"):
        raise WorkflowError(f"Assigned to {wo.assigned_to}")
    pending = [c["item"] for c in json.loads(wo.checklist or "[]") if not c.get("done")]
    if pending:
        raise WorkflowError(f"Checklist incomplete: {pending[0]}" + (f" (+{len(pending) - 1} more)" if len(pending) > 1 else ""))
    if not resolution_notes.strip():
        raise WorkflowError("Resolution notes are required")
    for p in parts_used:  # validate everything before issuing anything
        part = session.get(SparePartStock, p["part_no"])
        if not part:
            raise WorkflowError(f"Unknown part {p['part_no']}")
        if int(p["qty"]) > part.stock:
            raise WorkflowError(f"Only {part.stock} x {p['part_no']} in stock")
    for p in parts_used:
        inventory.issue(session, p["part_no"], int(p["qty"]), wo.id, user.username)
    wo.parts_used = json.dumps(parts_used)
    wo.resolution_notes = resolution_notes
    wo.status, wo.closed_at = "done", utcnow()
    _save(session, wo)
    _on_done(session, wo)
    return wo


def verify(session: Session, wo: WorkOrder, user: User) -> WorkOrder:
    _need(user, "planner")
    if wo.status != "done":
        raise WorkflowError("Only completed work can be verified")
    wo.status, wo.verified_by, wo.verified_at = "verified", user.username, utcnow()
    _save(session, wo)
    asset = session.get(Asset, wo.asset_id)
    if asset and asset.status == "maintenance":
        asset.status = "running"  # permit closed, machine handed back to operations
        session.add(asset)
        session.commit()
    return wo


def cancel(session: Session, wo: WorkOrder, user: User, reason: str) -> WorkOrder:
    _need(user, "planner")
    if wo.status in ("done", "verified", "cancelled"):
        raise WorkflowError("Work order already closed")
    wo.status, wo.resolution_notes = "cancelled", f"Cancelled by {user.username}: {reason}"
    return _save(session, wo)


# ------------------------------------------------------------------ helpers
def _parts(text: str) -> list[str]:
    import re

    return re.findall(r"\b[A-Z]{2,}-[A-Z0-9]{2,}(?:-[A-Z0-9]+)*\b", text or "")


def _save(session: Session, wo: WorkOrder) -> WorkOrder:
    session.add(wo)
    session.commit()
    session.refresh(wo)
    return wo


def _on_done(session: Session, wo: WorkOrder) -> None:
    hours = round((wo.closed_at - (wo.started_at or wo.created_at)).total_seconds() / 3600, 1)
    parts = ", ".join(f"{p['part_no']} x{p['qty']}" for p in json.loads(wo.parts_used or "[]")) or wo.spare_parts
    session.add(MaintenanceLog(asset_id=wo.asset_id, date=wo.closed_at.date().isoformat(), technician=wo.assigned_to,
                               issue=wo.title, root_cause=wo.probable_cause, action_taken=wo.resolution_notes,
                               downtime_hours=hours, parts_used=parts))
    if wo.pm_plan_id:
        plan = session.get(PMPlan, wo.pm_plan_id)
        if plan:
            plan.last_done = date.today().isoformat()
            plan.next_due = (date.today() + timedelta(days=plan.interval_days)).isoformat()
            session.add(plan)
    for a in session.exec(select(Alert).where(Alert.asset_id == wo.asset_id, Alert.acknowledged == False)).all():  # noqa: E712
        a.acknowledged, a.acknowledged_by, a.acknowledged_at = True, wo.assigned_to or "system", utcnow()
        if a.work_order_id == wo.id and not a.feedback:
            a.feedback = "confirmed"  # ground truth for alert-precision monitoring
        session.add(a)
    session.commit()
    asset = session.get(Asset, wo.asset_id)
    if wo.wo_type != "preventive":
        from app.api.operations import learn_from_work_order

        learn_from_work_order(wo, asset)
    from app.integrations.cmms import export_work_order

    export_work_order(session, wo)
