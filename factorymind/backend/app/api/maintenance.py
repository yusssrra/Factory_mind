"""Preventive maintenance, inventory, notifications, reports, jobs and system status."""
from __future__ import annotations

import json
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlmodel import Session, select

from app.auth import current_user, require
from app.db.models import Job, Notification, PMPlan, PurchaseRequest, PushSubscription, SparePartStock, StockMovement, User
from app.db.session import get_session
from app.jobs import as_dict as job_dict
from app.jobs import scheduler
from app.maintenance import inventory, notifications, pm, reports

router = APIRouter(prefix="/api", tags=["maintenance management"])


# ------------------------------------------------------------------ preventive maintenance
@router.get("/pm/plans")
def plans(asset_id: str | None = None, session: Session = Depends(get_session)):
    q = select(PMPlan).order_by(PMPlan.next_due)
    if asset_id:
        q = q.where(PMPlan.asset_id == asset_id)
    return [{**p.model_dump(), "checklist": json.loads(p.checklist), "parts": json.loads(p.parts)} for p in session.exec(q).all()]


class PlanBody(BaseModel):
    asset_id: str
    title: str
    interval_days: int
    checklist: list[str] = []
    estimated_hours: float = 1
    parts: list[dict] = []
    required_skill: str = "mechanical"
    next_due: str | None = None
    active: bool = True


@router.post("/pm/plans", dependencies=[Depends(require("planner"))])
def create_plan(body: PlanBody, session: Session = Depends(get_session)):
    if body.interval_days < 1:
        raise HTTPException(400, "interval_days must be >= 1")
    p = PMPlan(**{**body.model_dump(), "checklist": json.dumps(body.checklist), "parts": json.dumps(body.parts),
                  "next_due": body.next_due or (date.today() + timedelta(days=body.interval_days)).isoformat()})
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


@router.patch("/pm/plans/{plan_id}", dependencies=[Depends(require("planner"))])
def update_plan(plan_id: int, body: dict, session: Session = Depends(get_session)):
    p = session.get(PMPlan, plan_id)
    if not p:
        raise HTTPException(404, "Plan not found")
    for k in ("title", "interval_days", "estimated_hours", "required_skill", "next_due", "active"):
        if k in body:
            setattr(p, k, body[k])
    for k in ("checklist", "parts"):
        if k in body:
            setattr(p, k, json.dumps(body[k]))
    session.add(p)
    session.commit()
    session.refresh(p)
    return p


@router.post("/pm/generate", dependencies=[Depends(require("planner"))])
def generate(lead_days: int | None = None, session: Session = Depends(get_session)):
    return [{"id": w.id, "asset_id": w.asset_id, "title": w.title, "due_date": w.due_date} for w in pm.generate_due(session, lead_days=lead_days)]


@router.get("/pm/calendar")
def pm_calendar(start: str | None = None, days: int = 42, session: Session = Depends(get_session)):
    s = date.fromisoformat(start) if start else date.today().replace(day=1)
    return pm.calendar(session, s, min(days, 120))


# ------------------------------------------------------------------ inventory
@router.get("/inventory/parts")
def parts(session: Session = Depends(get_session)):
    out = []
    for p in session.exec(select(SparePartStock).order_by(SparePartStock.part_no)).all():
        pr = inventory.open_request(session, p.part_no)
        out.append({**p.model_dump(), "below_reorder": p.stock <= p.reorder_point, "open_request": pr.id if pr else None})
    return out


class PartUpdate(BaseModel):
    stock: int | None = None
    reorder_point: int | None = None
    reorder_qty: int | None = None
    lead_time_days: int | None = None
    cost_inr: float | None = None
    location: str | None = None


@router.patch("/inventory/parts/{part_no}")
def update_part(part_no: str, body: PartUpdate, session: Session = Depends(get_session), user: User = Depends(require("planner"))):
    p = session.get(SparePartStock, part_no)
    if not p:
        raise HTTPException(404, "Part not found")
    data = body.model_dump(exclude_none=True)
    if "stock" in data and data["stock"] != p.stock:
        session.add(StockMovement(part_no=part_no, qty=data["stock"] - p.stock, reason="Stock count adjustment", username=user.username))
    for k, v in data.items():
        setattr(p, k, v)
    session.add(p)
    session.commit()
    session.refresh(p)
    inventory.sync_graph(p)
    inventory.check_reorder(session, p, user.username)
    return p


@router.get("/inventory/movements")
def movements(part_no: str | None = None, session: Session = Depends(get_session)):
    q = select(StockMovement).order_by(StockMovement.ts.desc()).limit(200)
    if part_no:
        q = q.where(StockMovement.part_no == part_no)
    return session.exec(q).all()


@router.get("/inventory/purchase-requests")
def purchase_requests(session: Session = Depends(get_session)):
    return session.exec(select(PurchaseRequest).order_by(PurchaseRequest.created_at.desc()).limit(200)).all()


class PRBody(BaseModel):
    part_no: str
    qty: int = 1
    reason: str = ""
    urgent: bool = False


@router.post("/inventory/purchase-requests")
def create_pr(body: PRBody, session: Session = Depends(get_session), user: User = Depends(require("planner"))):
    part = session.get(SparePartStock, body.part_no)
    if not part:
        raise HTTPException(404, "Part not found")
    pr = PurchaseRequest(**body.model_dump(), created_by=user.username,
                         expected_date=(date.today() + timedelta(days=part.lead_time_days)).isoformat())
    session.add(pr)
    session.commit()
    session.refresh(pr)
    return pr


@router.post("/inventory/purchase-requests/{pr_id}/order", dependencies=[Depends(require("manager"))])
def order_pr(pr_id: int, session: Session = Depends(get_session)):
    pr = session.get(PurchaseRequest, pr_id)
    if not pr or pr.status != "requested":
        raise HTTPException(409, "Only requested PRs can be ordered")
    pr.status = "ordered"
    session.add(pr)
    session.commit()
    session.refresh(pr)
    return pr


@router.post("/inventory/purchase-requests/{pr_id}/receive")
def receive_pr(pr_id: int, session: Session = Depends(get_session), user: User = Depends(require("planner"))):
    try:
        return inventory.receive(session, pr_id, user)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


# ------------------------------------------------------------------ notifications
@router.get("/notifications")
def my_notifications(unread_only: bool = False, session: Session = Depends(get_session), user: User = Depends(current_user)):
    q = select(Notification).where(Notification.recipient == user.username).order_by(Notification.ts.desc()).limit(100)
    if unread_only:
        q = q.where(Notification.read == False)  # noqa: E712
    return [{**n.model_dump(), "channels": json.loads(n.channels)} for n in session.exec(q).all()]


@router.post("/notifications/read-all")
def read_all(session: Session = Depends(get_session), user: User = Depends(current_user)):
    for n in session.exec(select(Notification).where(Notification.recipient == user.username, Notification.read == False)).all():  # noqa: E712
        n.read = True
        session.add(n)
    session.commit()
    return {"ok": True}


@router.post("/notifications/{nid}/read")
def read_one(nid: int, session: Session = Depends(get_session), user: User = Depends(current_user)):
    n = session.get(Notification, nid)
    if not n or n.recipient != user.username:
        raise HTTPException(404, "Notification not found")
    n.read = True
    session.add(n)
    session.commit()
    return {"ok": True}


@router.get("/notifications/channels")
def channels():
    return notifications.channel_status()


@router.get("/push/vapid-public-key")
def vapid_public():
    return {"key": notifications.vapid_keys()[1]}


class PushSub(BaseModel):
    endpoint: str
    keys: dict


@router.post("/push/subscribe")
def subscribe(body: PushSub, session: Session = Depends(get_session), user: User = Depends(current_user)):
    if not session.exec(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint)).first():
        session.add(PushSubscription(username=user.username, endpoint=body.endpoint, keys=json.dumps(body.keys)))
        session.commit()
    return {"ok": True}


@router.post("/notifications/test")
def test_notification(session: Session = Depends(get_session), user: User = Depends(current_user)):
    n = notifications.notify(session, session.get(User, user.username) or user, "Test notification",
                             "If you can read this, FactoryMind notifications reach you.",
                             channels=("inapp", "email", "sms", "whatsapp", "push", "webhook"))
    return {**n.model_dump(), "channels": json.loads(n.channels)}


# ------------------------------------------------------------------ reports
def _period(start: str | None, end: str | None) -> tuple[date, date]:
    e = date.fromisoformat(end) if end else date.today()
    s = date.fromisoformat(start) if start else e - timedelta(days=365 * 3)
    return s, e


@router.get("/reports/kpis")
def kpis(start: str | None = None, end: str | None = None, session: Session = Depends(get_session)):
    return reports.kpis(session, *_period(start, end))


@router.get("/reports/export")
def export(fmt: str = "xlsx", start: str | None = None, end: str | None = None, session: Session = Depends(get_session)):
    data = reports.kpis(session, *_period(start, end))
    name = f"factorymind-report-{data['end']}"
    if fmt == "csv":
        return Response(reports.to_csv(data), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename={name}.csv"})
    if fmt == "pdf":
        return Response(reports.to_pdf(data), media_type="application/pdf", headers={"Content-Disposition": f"attachment; filename={name}.pdf"})
    if fmt == "xlsx":
        return Response(reports.to_xlsx(data), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f"attachment; filename={name}.xlsx"})
    raise HTTPException(400, "fmt must be csv, xlsx or pdf")


# ------------------------------------------------------------------ jobs & system
@router.get("/jobs/{job_id}")
def get_job(job_id: int, session: Session = Depends(get_session)):
    j = session.get(Job, job_id)
    if not j:
        raise HTTPException(404, "Job not found")
    return job_dict(j)


@router.get("/jobs")
def list_jobs(session: Session = Depends(get_session)):
    return [job_dict(j) for j in session.exec(select(Job).order_by(Job.created_at.desc()).limit(50)).all()]


@router.get("/system/status", dependencies=[Depends(require("planner"))])
def system_status():
    from app.integrations.cmms import status as cmms_status

    return {"scheduler": scheduler.status(), "notifications": notifications.channel_status(), "cmms": cmms_status()}
