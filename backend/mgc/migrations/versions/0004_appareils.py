"""appareils connectés et leurs abonnements"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_sessions",
        sa.Column("device", sa.String(length=40), nullable=False, server_default=""),
    )
    op.add_column("push_subscriptions", sa.Column("session_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_push_subscriptions_session_id_user_sessions",
        "push_subscriptions",
        "user_sessions",
        ["session_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_push_subscriptions_session_id_user_sessions", "push_subscriptions", type_="foreignkey"
    )
    op.drop_column("push_subscriptions", "session_id")
    op.drop_column("user_sessions", "device")
