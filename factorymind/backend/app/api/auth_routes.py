from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.auth import ROLES, create_token, current_user, hash_password, login_limiter, require, verify_password
from app.db.models import AuditLog, User, WorkOrder
from app.db.session import get_session

router = APIRouter(prefix="/api", tags=["auth & users"])

SHIFTS = {"A": (6, 14), "B": (14, 22), "C": (22, 6), "General": (9, 17.5)}


def on_shift(user: User, now: datetime | None = None) -> bool:
    from zoneinfo import ZoneInfo

    from app.config import settings

    now = now or datetime.now(ZoneInfo(settings.timezone))
    start, end = SHIFTS.get(user.shift, SHIFTS["General"])
    h = now.hour + now.minute / 60
    return (start <= h < end) if start < end else (h >= start or h < end)


def public_user(u: User) -> dict:
    return {k: getattr(u, k) for k in ("username", "full_name", "role", "email", "phone", "language", "skills", "shift", "active")}


class LoginBody(BaseModel):
    username: str
    password: str


@router.post("/auth/login", dependencies=[Depends(login_limiter)])
def login(body: LoginBody, session: Session = Depends(get_session)):
    user = session.get(User, body.username.strip().lower())
    if not user or not user.active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Invalid username or password")
    return {"access_token": create_token(user), "token_type": "bearer", "user": public_user(user)}


@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return public_user(user)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8)


@router.post("/auth/change-password")
def change_password(body: PasswordChange, user: User = Depends(current_user), session: Session = Depends(get_session)):
    db_user = session.get(User, user.username)
    if not db_user or not verify_password(body.current_password, db_user.password_hash):
        raise HTTPException(400, "Current password is wrong")
    db_user.password_hash = hash_password(body.new_password)
    session.add(db_user)
    session.commit()
    return {"ok": True}


class ProfileUpdate(BaseModel):
    language: str | None = None
    phone: str | None = None
    email: str | None = None


@router.patch("/auth/me")
def update_me(body: ProfileUpdate, user: User = Depends(current_user), session: Session = Depends(get_session)):
    db_user = session.get(User, user.username)
    if not db_user:
        raise HTTPException(404, "User not found")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(db_user, k, v)
    session.add(db_user)
    session.commit()
    session.refresh(db_user)
    return public_user(db_user)


# ------------------------------------------------------------------ team (technician roster)
@router.get("/team")
def team(session: Session = Depends(get_session), _: User = Depends(current_user)):
    out = []
    open_wos = session.exec(select(WorkOrder).where(WorkOrder.status.in_(["open", "approved", "permit_issued", "in_progress"]))).all()
    for u in session.exec(select(User).where(User.active == True)).all():  # noqa: E712
        mine = [w for w in open_wos if w.assigned_to == u.username]
        out.append({**public_user(u), "on_shift": on_shift(u), "open_work_orders": len(mine),
                    "workload_hours": round(sum(w.estimated_hours for w in mine), 1)})
    return sorted(out, key=lambda x: (ROLES.index(x["role"]) if x["role"] in ROLES else 0, x["username"]))


# ------------------------------------------------------------------ admin
class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[a-z0-9_.-]+$")
    full_name: str = ""
    role: str = "technician"
    password: str = Field(min_length=8)
    email: str = ""
    phone: str = ""
    language: str = "en"
    skills: str = ""
    shift: str = "General"


class UserUpdate(BaseModel):
    full_name: str | None = None
    role: str | None = None
    email: str | None = None
    phone: str | None = None
    language: str | None = None
    skills: str | None = None
    shift: str | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=8)


@router.get("/users", dependencies=[Depends(require("admin"))])
def list_users(session: Session = Depends(get_session)):
    return [public_user(u) for u in session.exec(select(User).order_by(User.username)).all()]


@router.post("/users", dependencies=[Depends(require("admin"))])
def create_user(body: UserCreate, session: Session = Depends(get_session)):
    if body.role not in ROLES:
        raise HTTPException(400, f"role must be one of {ROLES}")
    if session.get(User, body.username):
        raise HTTPException(409, "Username exists")
    data = body.model_dump()
    u = User(**{k: v for k, v in data.items() if k != "password"}, password_hash=hash_password(body.password))
    session.add(u)
    session.commit()
    session.refresh(u)
    return public_user(u)


@router.patch("/users/{username}", dependencies=[Depends(require("admin"))])
def update_user(username: str, body: UserUpdate, session: Session = Depends(get_session)):
    u = session.get(User, username)
    if not u:
        raise HTTPException(404, "User not found")
    data = body.model_dump(exclude_none=True)
    if "role" in data and data["role"] not in ROLES:
        raise HTTPException(400, f"role must be one of {ROLES}")
    if "password" in data:
        u.password_hash = hash_password(data.pop("password"))
    for k, v in data.items():
        setattr(u, k, v)
    session.add(u)
    session.commit()
    session.refresh(u)
    return public_user(u)


@router.get("/audit", dependencies=[Depends(require("admin"))])
def audit(limit: int = 200, username: str | None = None, session: Session = Depends(get_session)):
    q = select(AuditLog).order_by(AuditLog.ts.desc()).limit(min(limit, 1000))
    if username:
        q = q.where(AuditLog.username == username)
    return session.exec(q).all()


def prune_audit(session: Session, days: int = 180) -> None:
    cutoff = datetime.now(UTC) - timedelta(days=days)
    for row in session.exec(select(AuditLog).where(AuditLog.ts < cutoff)).all():
        session.delete(row)
    session.commit()
