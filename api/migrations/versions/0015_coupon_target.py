"""Kupon profili: "target" (hedef oran modu).

Hedef oran modunda kupon, model adil oranı kullanıcının hedefine (ör. 20 kat) yakın olacak
şekilde kurulur. Kayıt yine değiştirilemez; yalnızca profil listesine yeni değer eklenir.

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-28
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE coupons DROP CONSTRAINT IF EXISTS coupons_profile_check")
    op.execute(
        "ALTER TABLE coupons ADD CONSTRAINT coupons_profile_check"
        " CHECK (profile IN ('low', 'balanced', 'high', 'manual', 'target'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE coupons DROP CONSTRAINT IF EXISTS coupons_profile_check")
    op.execute(
        "ALTER TABLE coupons ADD CONSTRAINT coupons_profile_check"
        " CHECK (profile IN ('low', 'balanced', 'high', 'manual'))"
    )
