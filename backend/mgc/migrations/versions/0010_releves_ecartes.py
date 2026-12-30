"""relevés écartés, et réparation des trajets faussés par d'anciens relevés faux

Avant la version 0009, un relevé faux relu trois fois devenait la référence. Le retour au vrai
kilométrage ne créait pas de trajet : les kilomètres parcourus entre-temps manquent.
"""

from __future__ import annotations

from datetime import datetime
from itertools import pairwise
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

_instant = sa.DateTime(timezone=True)
_snapshots = sa.table(
    "snapshots",
    sa.column("id", sa.BigInteger),
    sa.column("vehicle_id", sa.BigInteger),
    sa.column("captured_at", _instant),
    sa.column("last_seen_at", _instant),
    sa.column("odometer_km", sa.Double),
    sa.column("fuel_pct", sa.Integer),
    sa.column("journey_id", sa.BigInteger),
    sa.column("data", JSONB),
    sa.column("discarded", sa.Boolean),
)
_trips = sa.table(
    "trips",
    sa.column("id", sa.BigInteger),
    sa.column("vehicle_id", sa.BigInteger),
    sa.column("journey_id", sa.BigInteger),
    sa.column("started_at", _instant),
    sa.column("ended_at", _instant),
    sa.column("start_odometer_km", sa.Double),
    sa.column("end_odometer_km", sa.Double),
    sa.column("fuel_start_pct", sa.Integer),
    sa.column("fuel_end_pct", sa.Integer),
    sa.column("refuelled", sa.Boolean),
    sa.column("is_open", sa.Boolean),
    sa.column("end_latitude", sa.Double),
    sa.column("end_longitude", sa.Double),
)
_events = sa.table(
    "events",
    sa.column("vehicle_id", sa.BigInteger),
    sa.column("type", sa.String),
    sa.column("occurred_at", _instant),
)


def upgrade() -> None:
    op.add_column(
        "snapshots", sa.Column("discarded", sa.Boolean(), nullable=False, server_default="false")
    )
    db = op.get_bind()
    for vehicle_id in db.scalars(sa.text("SELECT id FROM vehicles")).all():
        _repair(db, vehicle_id)


def downgrade() -> None:
    op.drop_column("snapshots", "discarded")


def _repair(db: sa.Connection, vehicle_id: int) -> None:
    rows = db.execute(
        sa.select(_snapshots)
        .where(_snapshots.c.vehicle_id == vehicle_id)
        .order_by(_snapshots.c.captured_at, _snapshots.c.id)
    ).all()
    starts = db.scalars(
        sa.select(_events.c.occurred_at)
        .where(_events.c.vehicle_id == vehicle_id, _events.c.type == "vehicle_start")
        .order_by(_events.c.occurred_at)
    ).all()

    credible: list[Any] = []
    suspects: list[int] = []
    # Relevés justes qui suivent un relevé faux : le trajet qui y mène n'a pas été créé.
    returns: set[int] = set()
    false: list[int] = []
    for row in rows:
        if credible and not _follows(credible[-1], row):
            suspects.append(row.id)
            continue
        if suspects:
            # Le compteur est revenu à la suite du dernier relevé juste : l'écart était faux.
            false += suspects
            suspects = []
            returns.add(row.id)
        credible.append(row)
    if false:
        db.execute(sa.update(_snapshots).where(_snapshots.c.id.in_(false)).values(discarded=True))

    for before, after in pairwise(credible):
        if after.odometer_km - before.odometer_km < 0.1:
            continue
        running = before.data.get("engine_running") is True
        started = next(
            (s for s in starts if before.captured_at <= s < after.captured_at),
            before.captured_at if running else min(before.last_seen_at, after.captured_at),
        )
        if after.id in returns:
            _add_trip(db, before, after, started)
        elif running:
            # Le relevé capté au départ se répète : sa dernière lecture passait pour le départ.
            db.execute(
                sa.update(_trips)
                .where(
                    _trips.c.vehicle_id == vehicle_id,
                    _trips.c.start_odometer_km == before.odometer_km,
                    _trips.c.started_at > started,
                    _trips.c.started_at <= after.captured_at,
                )
                .values(started_at=started)
            )


def _follows(before: Any, after: Any) -> bool:
    hours = (after.captured_at - before.captured_at).total_seconds() / 3600
    return bool(0 <= after.odometer_km - before.odometer_km <= 20 + hours * 200)


def _add_trip(db: sa.Connection, before: Any, after: Any, started_at: datetime) -> None:
    known = sa.select(_trips.c.id).where(
        _trips.c.vehicle_id == after.vehicle_id,
        _trips.c.started_at < after.captured_at,
        _trips.c.ended_at > before.captured_at,
    )
    if db.scalar(known.limit(1)) is not None:
        return
    fuel = (before.fuel_pct, after.fuel_pct)
    db.execute(
        sa.insert(_trips).values(
            vehicle_id=after.vehicle_id,
            journey_id=after.journey_id,
            started_at=started_at,
            ended_at=after.captured_at,
            start_odometer_km=before.odometer_km,
            end_odometer_km=after.odometer_km,
            fuel_start_pct=fuel[0],
            fuel_end_pct=fuel[1],
            refuelled=None not in fuel and fuel[1] - fuel[0] >= 5,
            is_open=False,
            end_latitude=after.data.get("latitude"),
            end_longitude=after.data.get("longitude"),
        )
    )
