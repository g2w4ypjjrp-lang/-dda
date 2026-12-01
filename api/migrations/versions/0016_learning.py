"""Faz 2 öğrenme: takım/lig hafızası ve maç sonrası tahmin incelemesi.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-02
"""

from pathlib import Path

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

_SQL = Path(__file__).with_name("0016_learning.schema.sql")


def upgrade() -> None:
    raw = op.get_bind().connection.driver_connection
    assert raw is not None
    raw.execute(_SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    raise RuntimeError("Öğrenme kayıtları geri alınamaz; yedekten geri yükleyin")
