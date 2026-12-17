"""Technician assignment: skill match, on-shift now, current workload, language."""
from __future__ import annotations

from sqlmodel import Session, select

from app.db.models import User, WorkOrder

ACTIVE = ["open", "approved", "permit_issued", "in_progress"]


def suggest(session: Session, wo: WorkOrder, top: int = 3) -> list[dict]:
    from app.api.auth_routes import on_shift

    open_wos = session.exec(select(WorkOrder).where(WorkOrder.status.in_(ACTIVE))).all()
    out = []
    for u in session.exec(select(User).where(User.role == "technician", User.active == True)).all():  # noqa: E712
        skills = [s.strip() for s in (u.skills or "").split(",") if s.strip()]
        load = sum(w.estimated_hours for w in open_wos if w.assigned_to == u.username)
        score = (3 if wo.required_skill in skills else 0) + (2 if on_shift(u) else 0) - 0.25 * load
        reasons = [f"skill {wo.required_skill}" if wo.required_skill in skills else f"lacks {wo.required_skill}",
                   "on shift now" if on_shift(u) else f"shift {u.shift}", f"{load:g} h assigned"]
        out.append({"username": u.username, "full_name": u.full_name, "score": round(score, 2), "reasons": reasons,
                    "skills": skills, "shift": u.shift, "on_shift": on_shift(u), "workload_hours": load})
    return sorted(out, key=lambda x: -x["score"])[:top]
