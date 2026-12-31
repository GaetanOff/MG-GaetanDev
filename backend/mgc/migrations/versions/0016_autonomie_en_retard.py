"""kilométrage auquel l'autonomie affichée a été donnée pour la première fois

À l'arrivée, le cache de MG donne parfois encore l'autonomie du départ.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

_vehicles = sa.table(
    "vehicles",
    sa.column("id", sa.BigInteger),
    sa.column("state", JSONB),
    sa.column("range_odometer_km", sa.Double),
)
_snapshots = sa.table(
    "snapshots",
    sa.column("id", sa.BigInteger),
    sa.column("vehicle_id", sa.BigInteger),
    sa.column("source", sa.String),
    sa.column("captured_at", sa.DateTime(timezone=True)),
    sa.column("odometer_km", sa.Double),
    sa.column("fuel_range_km", sa.Double),
    sa.column("discarded", sa.Boolean),
)


def upgrade() -> None:
    op.add_column("vehicles", sa.Column("range_odometer_km", sa.Double(), nullable=True))
    db = op.get_bind()
    for vehicle in db.execute(sa.select(_vehicles.c.id, _vehicles.c.state)).all():
        shown = vehicle.state.get("fuel_range_km", {}).get("v")
        if shown is not None:
            db.execute(
                sa.update(_vehicles)
                .where(_vehicles.c.id == vehicle.id)
                .values(range_odometer_km=_given_at(db, vehicle.id, shown))
            )


def downgrade() -> None:
    op.drop_column("vehicles", "range_odometer_km")


def _given_at(db: sa.Connection, vehicle_id: int, shown: float) -> float | None:
    """Compteur du premier relevé à donner cette autonomie, ou de sa dernière lecture directe."""
    odometer: float | None = None
    for row in db.execute(
        sa.select(_snapshots)
        .where(
            _snapshots.c.vehicle_id == vehicle_id,
            _snapshots.c.fuel_range_km.is_not(None),
            ~_snapshots.c.discarded,
        )
        .order_by(_snapshots.c.captured_at.desc(), _snapshots.c.id.desc())
    ):
        if row.fuel_range_km != shown:
            break
        odometer = row.odometer_km
        if row.source == "live":
            break
    return odometer
