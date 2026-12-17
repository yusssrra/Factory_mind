"""Authentication & authorisation.

* Passwords: PBKDF2-HMAC-SHA256 (200k iterations, per-user salt) - stdlib only.
* Tokens: JWT (HS256). Secret from JWT_SECRET or generated once and stored in storage/jwt_secret.
* Roles (hierarchical): technician < planner < manager < admin.
      technician - ask the assistant, troubleshoot, execute assigned work orders, label alerts
      planner    - create/approve work orders, issue permits, manage PM plans, inventory, documents
      manager    - model lifecycle, cost assumptions, purchase approval, reports
      admin      - users, integrations, graph rebuild, audit log
* Machine-to-machine: the IIoT gateway authenticates with the X-API-Key header (GATEWAY_API_KEY).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session

from app.config import settings
from app.db.models import User
from app.db.session import get_session

ROLES = ["technician", "planner", "manager", "admin"]
_bearer = HTTPBearer(auto_error=False)


# ------------------------------------------------------------------ passwords
def hash_password(password: str, iterations: int = 200_000) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters, salt_b64, hash_b64 = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


# ------------------------------------------------------------------ tokens
def _secret() -> str:
    if settings.jwt_secret:
        return settings.jwt_secret
    path = settings.storage_dir / "jwt_secret"
    if not path.exists():
        path.write_text(secrets.token_urlsafe(48))
        os.chmod(path, 0o600)
    return path.read_text().strip()


def create_token(user: User) -> str:
    now = datetime.now(UTC)
    payload = {"sub": user.username, "role": user.role, "iat": now, "exp": now + timedelta(hours=settings.token_hours)}
    return jwt.encode(payload, _secret(), algorithm="HS256")


def decode_token(token: str) -> dict | None:
    try:
        return jwt.decode(token, _secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


DEV_USER = User(username="dev", full_name="Auth disabled", role="admin")


def _token_from(request: Request, cred: HTTPAuthorizationCredentials | None) -> str | None:
    if cred and cred.scheme.lower() == "bearer":
        return cred.credentials
    # EventSource / <a download> cannot set headers
    return request.query_params.get("token")


def current_user(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
                 session: Session = Depends(get_session)) -> User:
    if not settings.auth_enabled:
        request.state.username = DEV_USER.username
        return DEV_USER
    token = _token_from(request, cred)
    claims = decode_token(token) if token else None
    if not claims:
        raise HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    user = session.get(User, claims["sub"])
    if not user or not user.active:
        raise HTTPException(401, "User inactive or removed")
    request.state.username = user.username
    return user


def require(role: str):
    min_level = ROLES.index(role)

    def dep(user: User = Depends(current_user)) -> User:
        if ROLES.index(user.role if user.role in ROLES else "technician") < min_level:
            raise HTTPException(403, f"Requires role '{role}' or higher")
        return user

    return dep


def gateway_or(role: str):
    """Accept the gateway API key (X-API-Key) or a logged-in user with `role`."""
    role_dep = require(role)

    def dep(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
            session: Session = Depends(get_session)) -> str:
        key = request.headers.get("x-api-key")
        if key and settings.gateway_api_key and hmac.compare_digest(key, settings.gateway_api_key):
            request.state.username = "gateway"
            return "gateway"
        return role_dep(current_user(request, cred, session)).username

    return dep


def username_from_request(request: Request) -> str:
    """Best-effort identity for the audit log (no DB access)."""
    if getattr(request.state, "username", None):
        return request.state.username
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        claims = decode_token(auth[7:])
        if claims:
            return claims.get("sub", "")
    return "gateway" if request.headers.get("x-api-key") else ""


# ------------------------------------------------------------------ rate limiting
class RateLimiter:
    """Sliding-window limiter per client IP (in-process; use a gateway/Redis limiter when scaled out)."""

    def __init__(self, max_calls: int, per_seconds: int):
        self.max, self.per = max_calls, per_seconds
        self.calls: dict[str, deque] = defaultdict(deque)

    def __call__(self, request: Request) -> None:
        if not settings.rate_limit_enabled:
            return
        ip = request.client.host if request.client else "?"
        q, now = self.calls[ip], time.monotonic()
        while q and now - q[0] > self.per:
            q.popleft()
        if len(q) >= self.max:
            raise HTTPException(429, "Too many requests - slow down", headers={"Retry-After": str(self.per)})
        q.append(now)


login_limiter = RateLimiter(10, 60)
chat_limiter = RateLimiter(40, 60)
