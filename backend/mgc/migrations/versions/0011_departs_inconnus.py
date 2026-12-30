"""départs inconnus, et réparation des trajets regroupés, des départs et des fausses alertes

MG répète le relevé du départ pendant la route. Avant cette version, la voiture passait alors pour
garée et ouverte, un redémarrage signalé ne séparait pas deux trajets, et l'heure de la dernière
lecture passait pour celle du départ.

Le retour en arrière retire seulement la colonne : les trajets restent coupés, et les démarrages en
double et les fausses alertes ne reviennent pas.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

_TOLERANCE = timedelta(seconds=5)
_MAX_AVERAGE_KMH = 150
_REFUEL_STEP_PCT = 5

_instant = sa.DateTime(timezone=True)
_snapshots = sa.table(
    "snapshots",
    sa.column("id", sa.BigInteger),
    sa.column("vehicle_id", sa.BigInteger),
    sa.column("captured_at", _instant),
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
    sa.column("start_unknown", sa.Boolean),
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
    sa.column("id", sa.BigInteger),
    sa.column("vehicle_id", sa.BigInteger),
    sa.column("type", sa.String),
    sa.column("occurred_at", _instant),
)


def upgrade() -> None:
    op.add_column(
        "trips", sa.Column("start_unknown", sa.Boolean(), nullable=False, server_default="false")
    )
    db = op.get_bind()
    for vehicle_id in db.scalars(sa.text("SELECT id FROM vehicles")).all():
        _repair(db, vehicle_id)


def downgrade() -> None:
    op.drop_column("trips", "start_unknown")


def _repair(db: sa.Connection, vehicle_id: int) -> None:
    starts, repeated = _remove_repeated_starts(db, vehicle_id)
    readings = db.execute(
        sa.select(_snapshots)
        .where(_snapshots.c.vehicle_id == vehicle_id, ~_snapshots.c.discarded)
        .order_by(_snapshots.c.captured_at, _snapshots.c.id)
    ).all()
    split = sum(_split(db, trip, readings, starts) for trip in _all_trips(db, vehicle_id))
    redated, unknown = _correct_departures(db, vehicle_id, readings, starts)
    alerts = _remove_false_alerts(db, vehicle_id)
    print(
        f"Historique réparé : {repeated} démarrages en double et {alerts} fausses alertes"
        f" supprimés, {split} trajets coupés, {redated} départs corrigés, {unknown} inconnus."
    )


def _remove_repeated_starts(db: sa.Connection, vehicle_id: int) -> tuple[list[datetime], int]:
    """Garde le premier message de chaque démarrage. Renvoie leurs dates et le nombre retiré."""
    starts: list[datetime] = []
    repeated: list[int] = []
    for row in db.execute(
        sa.select(_events.c.id, _events.c.occurred_at)
        .where(_events.c.vehicle_id == vehicle_id, _events.c.type == "vehicle_start")
        .order_by(_events.c.occurred_at, _events.c.id)
    ):
        if starts and row.occurred_at - starts[-1] <= _TOLERANCE:
            repeated.append(row.id)
        else:
            starts.append(row.occurred_at)
    if repeated:
        db.execute(sa.delete(_events).where(_events.c.id.in_(repeated)))
    return starts, len(repeated)


def _all_trips(db: sa.Connection, vehicle_id: int) -> Sequence[Any]:
    return db.execute(
        sa.select(_trips)
        .where(_trips.c.vehicle_id == vehicle_id)
        .order_by(_trips.c.ended_at, _trips.c.id)
    ).all()


def _moving(trip: Any, readings: Sequence[Any]) -> list[Any]:
    """Relevés du trajet où le compteur a déjà avancé."""
    return [
        row
        for row in readings
        if trip.started_at <= row.captured_at <= trip.ended_at
        and trip.start_odometer_km < row.odometer_km <= trip.end_odometer_km
    ]


def _split(
    db: sa.Connection, trip: Any, readings: Sequence[Any], starts: Sequence[datetime]
) -> bool:
    """Coupe un trajet à chaque arrêt dont un redémarrage signalé donne le kilométrage."""
    moving = _moving(trip, readings)
    stops = {
        row.odometer_km
        for row in moving
        if row.odometer_km < trip.end_odometer_km
        and any(abs(row.captured_at - start) <= _TOLERANCE for start in starts)
    }
    if not stops:
        return False

    fuel, started_at = trip.fuel_start_pct, trip.started_at
    parts: list[dict[str, Any]] = []
    for from_km, to_km in pairwise([trip.start_odometer_km, *sorted(stops), trip.end_odometer_km]):
        rows = [row for row in moving if from_km < row.odometer_km <= to_km]
        # Le premier relevé à ce kilométrage est l'arrivée. Les suivants montrent l'arrêt.
        arrival = next((row for row in rows if row.odometer_km == to_km), rows[-1])
        parts.append(
            {
                "journey_id": rows[0].journey_id if parts else trip.journey_id,
                "started_at": started_at,
                "ended_at": arrival.captured_at,
                "start_odometer_km": from_km,
                "end_odometer_km": to_km,
                "fuel_start_pct": fuel,
                "fuel_end_pct": arrival.fuel_pct,
                "refuelled": _refuelled(fuel, rows[: rows.index(arrival) + 1]),
                "end_latitude": arrival.data.get("latitude"),
                "end_longitude": arrival.data.get("longitude"),
            }
        )
        fuel = next((row.fuel_pct for row in reversed(rows) if row.fuel_pct is not None), fuel)
        # Dernier démarrage de l'arrêt : la voiture n'a pas bougé depuis.
        started_at = max(
            (
                start
                for start in starts
                if arrival.captured_at - _TOLERANCE <= start <= rows[-1].captured_at + _TOLERANCE
            ),
            default=rows[-1].captured_at,
        )

    # La ligne d'origine devient le dernier morceau : elle garde son arrivée, et son état en cours.
    last = parts.pop()
    kept = ("journey_id", "started_at", "start_odometer_km", "fuel_start_pct", "refuelled")
    db.execute(
        sa.update(_trips).where(_trips.c.id == trip.id).values({key: last[key] for key in kept})
    )
    for part in parts:
        db.execute(sa.insert(_trips).values(vehicle_id=trip.vehicle_id, is_open=False, **part))
    return True


def _refuelled(fuel: int | None, rows: Sequence[Any]) -> bool:
    levels = [level for level in (fuel, *(row.fuel_pct for row in rows)) if level is not None]
    return any(after - before >= _REFUEL_STEP_PCT for before, after in pairwise(levels))


def _correct_departures(
    db: sa.Connection, vehicle_id: int, readings: Sequence[Any], starts: Sequence[datetime]
) -> tuple[int, int]:
    """Renvoie le nombre de départs corrigés, puis de départs inconnus."""
    redated = unknown = 0
    arrived_at: datetime | None = None
    for trip in _all_trips(db, vehicle_id):
        since, arrived_at = arrived_at, trip.ended_at
        moving = _moving(trip, readings)
        before = [
            row
            for row in readings
            if moving
            and row.captured_at < moving[0].captured_at
            and row.odometer_km == trip.start_odometer_km
        ]
        if not before:
            continue
        values: dict[str, Any] = {}
        if before[-1].data.get("engine_running") is not True:
            until = moving[0].captured_at
            if moving[0].data.get("engine_running") is not False:
                # Ce démarrage-là est celui que le relevé montre : la voiture avait déjà roulé.
                until -= _TOLERANCE
            if not any(before[-1].captured_at - _TOLERANCE <= start < until for start in starts):
                values["start_unknown"] = True
        else:
            distance = trip.end_odometer_km - trip.start_odometer_km
            latest = trip.ended_at - timedelta(hours=distance / _MAX_AVERAGE_KMH)
            if trip.started_at <= latest:
                continue
            earlier = [
                start
                for start in starts
                if start <= latest and (since is None or start >= since - _TOLERANCE)
            ]
            values = {"started_at": earlier[-1]} if earlier else {"start_unknown": True}
        if values:
            db.execute(sa.update(_trips).where(_trips.c.id == trip.id).values(values))
            redated += "started_at" in values
            unknown += "start_unknown" in values
    return redated, unknown


def _remove_false_alerts(db: sa.Connection, vehicle_id: int) -> int:
    """Une voiture en route n'est pas restée ouverte."""
    driving = sa.exists().where(
        _trips.c.vehicle_id == _events.c.vehicle_id,
        _trips.c.started_at <= _events.c.occurred_at,
        _trips.c.ended_at > _events.c.occurred_at,
    )
    return db.execute(
        sa.delete(_events).where(
            _events.c.vehicle_id == vehicle_id, _events.c.type == "unlocked", driving
        )
    ).rowcount
