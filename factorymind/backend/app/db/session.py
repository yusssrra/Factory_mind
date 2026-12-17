from __future__ import annotations

from collections.abc import Iterator

from sqlmodel import Session, SQLModel, create_engine

from app.config import settings

_sqlite = settings.sqlite_url.startswith("sqlite")
engine = create_engine(settings.sqlite_url, connect_args={"check_same_thread": False} if _sqlite else {},
                       pool_pre_ping=not _sqlite, **({} if _sqlite else {"pool_size": 10, "max_overflow": 20}))


def init_db() -> None:
    """Bring the schema to the latest Alembic revision.
    * fresh database            -> alembic upgrade head
    * pre-Alembic database      -> create missing tables, then stamp head
    * no migrations directory   -> create_all (e.g. stripped-down deployments)"""
    from sqlalchemy import inspect

    from app.config import BACKEND_DIR
    from app.db import models  # noqa: F401  (register tables)

    script_dir = BACKEND_DIR / "migrations"
    if not script_dir.exists():
        SQLModel.metadata.create_all(engine)
        return
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(script_dir))
    cfg.attributes["skip_logging"] = True
    tables = set(inspect(engine).get_table_names())
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        if tables and "alembic_version" not in tables:
            SQLModel.metadata.create_all(conn)
            command.stamp(cfg, "head")
        else:
            command.upgrade(cfg, "head")


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
