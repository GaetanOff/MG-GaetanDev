"""confirmation espacée des relevés suspects et retour à l'ancienne référence"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "vehicles", sa.Column("suspect_captured_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("vehicles", sa.Column("former_snapshot_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("vehicles", "former_snapshot_id")
    op.drop_column("vehicles", "suspect_captured_at")
