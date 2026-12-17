"""Work orders: lifecycle with approvals and digital permit-to-work, checklists, photo attachments, assignment."""
from __future__ import annotations

import json
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlmodel import Session, select

from app.auth import current_user, require
from app.config import settings
from app.db.models import Asset, User, WOAttachment, WorkOrder
from app.db.session import get_session
from app.maintenance import assignment, workflow

router = APIRouter(prefix="/api/work-orders", tags=["work orders"])
MAX_ATTACHMENT = 15 * 1024 * 1024


def _get(session: Session, wo_id: int) -> WorkOrder:
    wo = session.get(WorkOrder, wo_id)
    if not wo:
        raise HTTPException(404, "Work order not found")
    return wo


def _out(session: Session, wo: WorkOrder) -> dict:
    d = {k: getattr(wo, k) for k in WorkOrder.model_fields}
    for k in ("checklist", "parts_used", "isolation_points", "citations"):
        try:
            d[k] = json.loads(d[k] or "[]")
        except ValueError:
            d[k] = []
    d["attachments"] = [{"id": a.id, "filename": a.filename, "caption": a.caption, "uploaded_by": a.uploaded_by,
                         "uploaded_at": a.uploaded_at, "content_type": a.content_type}
                        for a in session.exec(select(WOAttachment).where(WOAttachment.wo_id == wo.id)).all()]
    return d


def _run(session: Session, fn, *args):
    try:
        return fn(session, *args)
    except workflow.WorkflowError as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@router.get("")
def list_work_orders(status: str | None = None, mine: bool = False, asset_id: str | None = None,
                     session: Session = Depends(get_session), user: User = Depends(current_user)):
    q = select(WorkOrder).order_by(WorkOrder.created_at.desc())
    if status:
        q = q.where(WorkOrder.status.in_(status.split(",")))
    if mine:
        q = q.where(WorkOrder.assigned_to == user.username)
    if asset_id:
        q = q.where(WorkOrder.asset_id == asset_id)
    return [_out(session, w) for w in session.exec(q.limit(300)).all()]


@router.get("/{wo_id}")
def get_work_order(wo_id: int, session: Session = Depends(get_session)):
    return _out(session, _get(session, wo_id))


class WorkOrderCreate(BaseModel):
    asset_id: str
    title: str
    description: str = ""
    steps: str = ""
    priority: str = "medium"
    wo_type: str = "corrective"
    assigned_to: str = ""
    estimated_hours: float = 1.0
    spare_parts: str = ""
    due_date: str | None = None


@router.post("")
def create(body: WorkOrderCreate, session: Session = Depends(get_session), user: User = Depends(require("technician"))):
    if not session.get(Asset, body.asset_id):
        raise HTTPException(404, "Asset not found")
    if body.priority not in ("low", "medium", "high", "urgent"):
        raise HTTPException(400, "Invalid priority")
    wo = workflow.prepare_new(session, WorkOrder(**body.model_dump(), source="manual"), user.username)
    session.add(wo)
    session.commit()
    session.refresh(wo)
    return _out(session, wo)


class WorkOrderUpdate(BaseModel):
    assigned_to: str | None = None
    priority: str | None = None
    due_date: str | None = None
    title: str | None = None
    steps: str | None = None
    estimated_hours: float | None = None


@router.patch("/{wo_id}")
def update(wo_id: int, body: WorkOrderUpdate, session: Session = Depends(get_session), user: User = Depends(require("planner"))):
    wo = _get(session, wo_id)
    data = body.model_dump(exclude_none=True)
    if "assigned_to" in data and data["assigned_to"]:
        tech = session.get(User, data["assigned_to"])
        if not tech or not tech.active:
            raise HTTPException(400, "Unknown technician")
    if data.get("priority") and data["priority"] not in ("low", "medium", "high", "urgent"):
        raise HTTPException(400, "Invalid priority")
    for k, v in data.items():
        setattr(wo, k, v)
    session.add(wo)
    session.commit()
    session.refresh(wo)
    if data.get("assigned_to"):
        from app.maintenance.notifications import notify

        tech = session.get(User, data["assigned_to"])
        notify(session, tech, f"WO-{wo.id} assigned to you", f"{wo.asset_id}: {wo.title} (due {wo.due_date})",
               link=f"/work-orders?open={wo.id}", channels=("inapp", "push", "whatsapp"))
    return _out(session, wo)


@router.get("/{wo_id}/suggest-assignee")
def suggest(wo_id: int, session: Session = Depends(get_session)):
    return assignment.suggest(session, _get(session, wo_id))


# ------------------------------------------------------------------ lifecycle
@router.post("/{wo_id}/approve")
def approve(wo_id: int, session: Session = Depends(get_session), user: User = Depends(require("planner"))):
    return _out(session, _run(session, workflow.approve, _get(session, wo_id), user))


class PermitBody(BaseModel):
    isolation_points: list[dict]  # [{point, locked, lock_no}]


@router.post("/{wo_id}/permit")
def permit(wo_id: int, body: PermitBody, session: Session = Depends(get_session), user: User = Depends(require("planner"))):
    return _out(session, _run(session, workflow.issue_permit, _get(session, wo_id), user, body.isolation_points))


@router.post("/{wo_id}/start")
def start(wo_id: int, session: Session = Depends(get_session), user: User = Depends(require("technician"))):
    return _out(session, _run(session, workflow.start, _get(session, wo_id), user))


class ChecklistBody(BaseModel):
    index: int
    done: bool = True
    note: str = ""


@router.post("/{wo_id}/checklist")
def checklist(wo_id: int, body: ChecklistBody, session: Session = Depends(get_session), user: User = Depends(require("technician"))):
    return _out(session, _run(session, workflow.update_checklist, _get(session, wo_id), user, body.index, body.done, body.note))


class CompleteBody(BaseModel):
    resolution_notes: str
    parts_used: list[dict] = []  # [{part_no, qty}]


@router.post("/{wo_id}/complete")
def complete(wo_id: int, body: CompleteBody, session: Session = Depends(get_session), user: User = Depends(require("technician"))):
    return _out(session, _run(session, workflow.complete, _get(session, wo_id), user, body.resolution_notes, body.parts_used))


@router.post("/{wo_id}/verify")
def verify(wo_id: int, session: Session = Depends(get_session), user: User = Depends(require("planner"))):
    return _out(session, _run(session, workflow.verify, _get(session, wo_id), user))


class CancelBody(BaseModel):
    reason: str = ""


@router.post("/{wo_id}/cancel")
def cancel(wo_id: int, body: CancelBody, session: Session = Depends(get_session), user: User = Depends(require("planner"))):
    return _out(session, _run(session, workflow.cancel, _get(session, wo_id), user, body.reason))


# ------------------------------------------------------------------ attachments (photos of the job, before/after)
@router.post("/{wo_id}/attachments")
async def attach(wo_id: int, file: UploadFile = File(...), caption: str = Form(""),
                 session: Session = Depends(get_session), user: User = Depends(require("technician"))):
    _get(session, wo_id)
    data = await file.read()
    if len(data) > MAX_ATTACHMENT:
        raise HTTPException(413, "File too large (15 MB max)")
    ctype = file.content_type or "application/octet-stream"
    if not (ctype.startswith("image/") or ctype in ("application/pdf", "video/mp4")):
        raise HTTPException(400, "Only images, PDF or MP4")
    d = settings.storage_dir / "attachments" / str(wo_id)
    d.mkdir(parents=True, exist_ok=True)
    safe = Path(file.filename or "file").name
    path = d / f"{uuid.uuid4().hex[:8]}_{safe}"
    path.write_bytes(data)
    a = WOAttachment(wo_id=wo_id, filename=safe, path=str(path), content_type=ctype, uploaded_by=user.username, caption=caption)
    session.add(a)
    session.commit()
    session.refresh(a)
    return {"id": a.id, "filename": a.filename, "caption": a.caption}


@router.get("/{wo_id}/attachments/{att_id}")
def download(wo_id: int, att_id: int, session: Session = Depends(get_session)):
    a = session.get(WOAttachment, att_id)
    if not a or a.wo_id != wo_id:
        raise HTTPException(404, "Attachment not found")
    return FileResponse(a.path, media_type=a.content_type, filename=a.filename)
