"""timescaledb hypertable for sensor readings

Revision ID: 6004a01133a0
Revises: 9a2da4ccb90e
Create Date: 2026-12-17 19:10:36.954037

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel  # noqa: F401


# revision identifiers, used by Alembic.
revision: str = '6004a01133a0'
down_revision: Union[str, Sequence[str], None] = '9a2da4ccb90e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Turn sensor readings into a TimescaleDB hypertable when the extension is available (PostgreSQL only).
    Plain PostgreSQL and SQLite skip this; the (asset_id, ts) index from the initial migration still applies."""
    bind = op.get_bind()
    if bind.dialect.name != "postgresql":
        return
    if not bind.execute(sa.text("select 1 from pg_available_extensions where name = 'timescaledb'")).first():
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb")
    # every unique index of a hypertable must contain the time column
    op.execute("ALTER TABLE sensorreading DROP CONSTRAINT IF EXISTS sensorreading_pkey")
    op.execute("ALTER TABLE sensorreading ADD PRIMARY KEY (id, ts)")
    op.execute("SELECT create_hypertable('sensorreading', 'ts', migrate_data => true, if_not_exists => true)")
    op.execute("ALTER TABLE sensorreading SET (timescaledb.compress, timescaledb.compress_segmentby = 'asset_id')")
    op.execute("SELECT add_compression_policy('sensorreading', INTERVAL '30 days', if_not_exists => true)")


def downgrade() -> None:
    pass
