"""Background jobs and the periodic scheduler.

Jobs: long-running work (model retraining, re-indexing, public-dataset validation) runs in a worker thread pool;
the API returns a Job id immediately and the UI polls GET /api/jobs/{id}. Job state is in the database, so it
survives page reloads (for multi-process deployments swap the pool for Celery/RQ with Redis - same Job table).

Scheduler (in-process asyncio loop, started with the app when SCHEDULER_ENABLED=true):
  every MONITOR_INTERVAL_MIN  evaluate all assets (anomaly + RUL) -> alerts -> notifications
  every minute                escalate unacknowledged critical alerts
  hourly                      generate due preventive-maintenance work orders; reorder check
  daily                       drift report -> notify managers if retraining is recommended; prune audit log
"""
from __future__ import annotations

import asyncio
import json
import logging
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from sqlmodel import Session, select

from app.db.models import Job, SparePartStock, utcnow
from app.db.session import engine

log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="job")
JOB_KINDS: dict[str, callable] = {}


def job_kind(name: str):
    def deco(fn):
        JOB_KINDS[name] = fn
        return fn
    return deco


def submit(kind: str, params: dict, username: str = "", wait: bool = False) -> Job:
    if kind not in JOB_KINDS:
        raise ValueError(f"Unknown job kind {kind}")
    with Session(engine) as s:
        job = Job(kind=kind, params=json.dumps(params), created_by=username)
        s.add(job)
        s.commit()
        s.refresh(job)
        job_id = job.id
    fut = _pool.submit(_run, job_id)
    if wait:
        fut.result()
    with Session(engine) as s:
        return s.get(Job, job_id)


def _run(job_id: int) -> None:
    with Session(engine) as s:
        job = s.get(Job, job_id)
        job.status, job.started_at = "running", utcnow()
        s.add(job)
        s.commit()
        try:
            result = JOB_KINDS[job.kind](s, **json.loads(job.params or "{}"))
            job.result, job.status = json.dumps(result, default=str), "done"
        except Exception as e:
            log.exception("Job %s failed", job_id)
            job.status, job.error = "failed", f"{e}\n{traceback.format_exc()[-1500:]}"
        job.finished_at = utcnow()
        s.add(job)
        s.commit()


def as_dict(job: Job) -> dict:
    d = {k: getattr(job, k) for k in Job.model_fields}
    for k in ("params", "result"):
        d[k] = json.loads(d[k] or "{}")
    return d


# ------------------------------------------------------------------ job kinds
@job_kind("retrain")
def _retrain(session: Session, name: str) -> dict:
    from app.mlops import service

    return service.as_dict(service.retrain(session, name))


@job_kind("reindex")
def _reindex(session: Session) -> dict:
    from app.db.seed import ingest_knowledge_base
    from app.rag.pipeline import get_rag

    get_rag().store.clear()
    return {"chunks": ingest_knowledge_base()}


@job_kind("validate_public")
def _validate(session: Session, cwru: bool = True, cmapss: bool = True) -> dict:
    from scripts.validate_public_datasets import run

    return run(cwru=cwru, cmapss=cmapss)


@job_kind("train_image_classifier")
def _train_image(session: Session, synthetic_if_empty: bool = True, promote: bool = False, per_class: int = 60) -> dict:
    from app.ml import image_classifier as ic

    root = ic.dataset_dir()
    if synthetic_if_empty and not any(root.rglob("*.jp*g")) and not any(root.rglob("*.png")):
        ic.synth_dataset(root, per_class)  # demo only - replaced by real labelled photos as they are added
    return ic.train(session, root, promote=promote)


# ------------------------------------------------------------------ scheduler
class Scheduler:
    def __init__(self):
        self.task: asyncio.Task | None = None
        self.last_run: dict[str, str] = {}
        self.errors: dict[str, str] = {}

    def tasks(self):
        from app.config import settings

        return [("monitoring", settings.monitor_interval_min * 60, monitoring_tick), ("escalation", 60, escalation_tick),
                ("pm_generation", 3600, pm_tick), ("reorder_check", 3600, reorder_tick), ("drift_check", 86400, drift_tick)]

    async def loop(self):
        due: dict[str, float] = {}
        while True:
            now = asyncio.get_running_loop().time()
            for name, every, fn in self.tasks():
                if now >= due.get(name, 0):
                    due[name] = now + every
                    try:
                        await asyncio.to_thread(_with_session, fn)
                        self.last_run[name] = datetime.now(UTC).isoformat()
                        self.errors.pop(name, None)
                    except Exception as e:  # keep the loop alive
                        log.exception("Scheduled task %s failed", name)
                        self.errors[name] = str(e)[:300]
            await asyncio.sleep(5)

    def start(self):
        if not self.task:
            self.task = asyncio.get_running_loop().create_task(self.loop())

    async def stop(self):
        if self.task:
            self.task.cancel()
            try:
                await self.task
            except asyncio.CancelledError:
                pass
            self.task = None

    def status(self) -> dict:
        return {"running": self.task is not None and not self.task.done(), "last_run": self.last_run, "errors": self.errors,
                "tasks": [{"name": n, "every_seconds": e} for n, e, _ in self.tasks()]}


scheduler = Scheduler()


def _with_session(fn):
    with Session(engine) as s:
        return fn(s)


def monitoring_tick(s: Session):
    from app.agents.monitoring import evaluate_all

    return evaluate_all(s)


def escalation_tick(s: Session):
    from app.maintenance.notifications import escalate

    return escalate(s)


def pm_tick(s: Session):
    from app.maintenance.pm import generate_due

    return len(generate_due(s))


def reorder_tick(s: Session):
    from app.maintenance.inventory import check_reorder

    return sum(1 for p in s.exec(select(SparePartStock)).all() if check_reorder(s, p))


def drift_tick(s: Session):
    from app.api.auth_routes import prune_audit
    from app.maintenance.notifications import notify, users_with_role
    from app.mlops import service

    prune_audit(s)
    rep = service.monitoring(s)["drift"]
    if rep.get("retraining_recommended"):
        for u in users_with_role(s, "manager"):
            notify(s, u, "Model retraining recommended", rep["summary"], severity="warning", link="/models", channels=("inapp", "email"))
    return rep.get("retraining_recommended")
