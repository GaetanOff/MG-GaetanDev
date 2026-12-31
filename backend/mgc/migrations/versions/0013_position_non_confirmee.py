"""kilométrage de la dernière position, et date rétablie si elle a été recopiée

Sans GPS à l'arrivée, le cache de MG recopie l'ancienne position. Elle prenait alors la date de
l'arrivée. L'état affiché retrouve la date de la première observation.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

_vehicles = sa.table(
    "vehicles",
    sa.column("id", sa.BigInteger),
    sa.column("state", JSONB),
    sa.column("position_odometer_km", sa.Double),
)
_snapshots = sa.table(
    "snapshots",
    sa.column("id", sa.BigInteger),
    sa.column("vehicle_id", sa.BigInteger),
    sa.column("source", sa.String),
    sa.column("captured_at", sa.DateTime(timezone=True)),
    sa.column("odometer_km", sa.Double),
    sa.column("data", JSONB),
    sa.column("discarded", sa.Boolean),
)


def upgrade() -> None:
    op.add_column("vehicles", sa.Column("position_odometer_km", sa.Double(), nullable=True))
    db = op.get_bind()
    for vehicle in db.execute(sa.select(_vehicles.c.id, _vehicles.c.state)).all():
        first = _first_observation(db, vehicle)
        if first is None:
            continue
        state = dict(vehicle.state)
        if first.data.get("position_at") is not None:
            state["position_at"] = {**state["latitude"], "v": first.data["position_at"]}
        db.execute(
            sa.update(_vehicles)
            .where(_vehicles.c.id == vehicle.id)
            .values(state=state, position_odometer_km=first.odometer_km)
        )


def downgrade() -> None:
    op.drop_column("vehicles", "position_odometer_km")


def _first_observation(db: sa.Connection, vehicle: Any) -> Any:
    """Premier relevé qui a donné la position affichée, ou sa dernière mesure directe."""
    here = tuple(vehicle.state.get(key, {}).get("v") for key in ("latitude", "longitude"))
    if None in here:
        return None
    first = None
    for row in db.execute(
        sa.select(_snapshots)
        .where(
            _snapshots.c.vehicle_id == vehicle.id,
            _snapshots.c.data["latitude"].is_not(None),
            ~_snapshots.c.discarded,
        )
        .order_by(_snapshots.c.captured_at.desc(), _snapshots.c.id.desc())
    ):
        if (row.data["latitude"], row.data["longitude"]) != here:
            break
        first = row
        if row.source == "live":
            break
    return first
