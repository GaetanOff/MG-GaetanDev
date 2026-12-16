"""kilométrage suspect"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("vehicles", sa.Column("suspect_odometer_km", sa.Float(), nullable=True))
    op.add_column(
        "vehicles", sa.Column("suspect_readings", sa.Integer(), nullable=False, server_default="0")
    )


def downgrade() -> None:
    op.drop_column("vehicles", "suspect_readings")
    op.drop_column("vehicles", "suspect_odometer_km")
