"""FactoryMind API entry point.

Run:  uvicorn app.main:app --reload --port 8000
Docs: http://localhost:8000/docs      Metrics: http://localhost:8000/metrics
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session

from app.api import assets, auth_routes, chat, insights, knowledge, maintenance, models, operations, troubleshoot, workorders
from app.auth import current_user, username_from_request
from app.config import settings
from app.db.models import AuditLog
from app.db.session import engine, init_db
from app.jobs import scheduler
from app.observability import metrics_endpoint, metrics_middleware, setup_logging

setup_logging()
log = logging.getLogger("factorymind")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    from sqlmodel import select

    from app.db.models import Asset

    with Session(engine) as s:
        empty = s.exec(select(Asset)).first() is None
    if empty:
        from app.db.seed import seed

        log.info("Empty database - seeding demo plant: %s", seed())
    if settings.scheduler_enabled:
        scheduler.start()
    yield
    await scheduler.stop()


app = FastAPI(
    title="FactoryMind API",
    description="AI co-pilot for industrial maintenance: RAG + GraphRAG over manuals/SOPs/work history, digital twin, "
    "multimodal troubleshooting, predictive monitoring, cost optimisation, model monitoring and a full maintenance workflow.",
    version="3.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.middleware("http")(metrics_middleware)


@app.middleware("http")
async def audit_middleware(request: Request, call_next):
    response = await call_next(request)
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path.startswith("/api/") \
            and request.url.path not in ("/api/auth/login",):
        try:
            with Session(engine) as s:
                s.add(AuditLog(username=username_from_request(request), method=request.method, path=request.url.path[:300],
                               status=response.status_code, ip=request.client.host if request.client else ""))
                s.commit()
        except Exception:  # auditing must never break a request
            log.exception("audit log write failed")
    return response


# public
app.include_router(auth_routes.router)  # login is public; other routes declare their own auth
app.include_router(operations.public_router)
app.include_router(troubleshoot.public_router)
# authenticated (every route needs a valid token; write routes additionally check roles)
protected = [Depends(current_user)]
for r in (chat.router, knowledge.router, operations.router, models.router, insights.router, troubleshoot.router,
          workorders.router, maintenance.router):
    app.include_router(r, dependencies=protected)
app.include_router(assets.router)  # sensor ingest accepts the gateway API key; reads below are guarded per route


@app.get("/metrics", include_in_schema=False)
def metrics():
    return metrics_endpoint()


@app.get("/")
def root():
    return {"name": "FactoryMind", "docs": "/docs", "health": "/api/health"}
