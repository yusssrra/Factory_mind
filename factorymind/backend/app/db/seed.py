"""Seed the demo plant: assets, maintenance history, 14 days of sensor data, knowledge-base index."""
from __future__ import annotations

import csv
import json
import logging

from sqlmodel import Session, SQLModel, delete, select

from app.config import settings
from app.db.models import Asset, CostProfile, Document, MaintenanceLog, SensorReading, User
from app.db.session import engine, init_db
from app.ml.anomaly import SIGNALS
from app.ml.simulator import generate

log = logging.getLogger(__name__)


def seed(reset: bool = False, days: int = 14, ingest: bool = True) -> dict:
    init_db()
    with Session(engine) as s:
        if reset:
            for table in reversed(SQLModel.metadata.sorted_tables):
                s.exec(delete(table))
            s.commit()
        _seed_users(s)
        if s.exec(select(Asset)).first():
            return {"status": "already seeded"}

        assets = json.loads((settings.data_dir / "assets.json").read_text())
        for a in assets:
            s.add(Asset(**a))
        s.commit()

        logs_path = settings.data_dir / "logs" / "maintenance_history.csv"
        n_logs = 0
        if logs_path.exists():
            with logs_path.open() as f:
                for row in csv.DictReader(f):
                    s.add(MaintenanceLog(
                        asset_id=row["asset_id"], date=row["date"], technician=row.get("technician", ""),
                        issue=row.get("issue", ""), root_cause=row.get("root_cause", ""),
                        action_taken=row.get("action_taken", ""),
                        downtime_hours=float(row.get("downtime_hours") or 0), parts_used=row.get("parts_used", ""),
                    ))
                    n_logs += 1

        n_readings = 0
        for a in assets:
            for ts, vals in generate(a["id"], a["asset_type"], days=days):
                s.add(SensorReading(asset_id=a["id"], ts=ts, **dict(zip(SIGNALS, vals))))
                n_readings += 1
        s.commit()

        from app.agents.monitoring import evaluate_all
        from app.mlops import service as mlops

        mlops.bootstrap(s)  # registers anomaly-detector v1 + rul-model v1 as production
        from app.graph.builder import load_ontology
        from app.maintenance import inventory, pm, reports

        inventory.seed_from_ontology(s, load_ontology())
        _seed_costs(s)
        pm.seed_plans(s)
        reports.seed_production(s)

    report = {"assets": len(assets), "maintenance_logs": n_logs, "sensor_readings": n_readings}
    report["graph"] = build_knowledge_graph()
    with Session(engine) as s:
        evaluate_all(s)  # raises alerts -> notifications (needs users + graph)
        mlops.refresh_baseline_metrics(s)
        report["pm_work_orders"] = len(pm.generate_due(s))

    if ingest:
        report["indexed_chunks"] = ingest_knowledge_base()
    return report


def build_knowledge_graph() -> dict:
    from app.graph import get_graph
    from app.graph.builder import build_graph

    with Session(engine) as s:
        return build_graph(get_graph().g, s)


def _seed_users(s: Session) -> None:
    from app.auth import hash_password

    path = settings.data_dir / "users.json"
    if not path.exists() or s.exec(select(User)).first():
        return
    for u in json.loads(path.read_text())["users"]:
        s.add(User(**{k: v for k, v in u.items() if k != "password"}, password_hash=hash_password(u["password"])))
    s.commit()


def _seed_costs(s: Session) -> None:
    path = settings.data_dir / "costs.json"
    if not path.exists():
        return
    cfg = json.loads(path.read_text())
    d = cfg["defaults"]
    for a in s.exec(select(Asset)).all():
        c = cfg["assets"].get(a.id, {})
        s.merge(CostProfile(asset_id=a.id, downtime_cost_per_hour=c.get("downtime_cost_per_hour", 10000),
                            labour_rate_per_hour=c.get("labour_rate_per_hour", d["labour_rate_per_hour"]),
                            technicians_per_job=c.get("technicians_per_job", d["technicians_per_job"]),
                            planned_downtime_factor=c.get("planned_downtime_factor", d["planned_downtime_factor"])))
    s.commit()


def ingest_knowledge_base() -> int:
    from app.rag.pipeline import get_rag

    rag = get_rag()
    result = rag.ingest_directory(settings.data_dir)
    with Session(engine) as s:
        for rel, n in result.items():
            if n < 0:
                continue
            name = rel.split("/")[-1]
            s.exec(delete(Document).where(Document.filename == name))
            doc_type = "sop" if "sops" in rel else "log" if "logs" in rel else "manual"
            s.add(Document(filename=name, doc_type=doc_type, num_chunks=n))
        s.commit()
    return len(rag.store.chunks)


if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO)
    print(seed(reset="--reset" in sys.argv))
