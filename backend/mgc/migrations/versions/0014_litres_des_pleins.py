"""litres des pleins déjà enregistrés, carburant brûlé compris

La jauge ne montre pas le carburant brûlé entre les deux relevés qui encadrent un plein. Il est
ajouté d'après la consommation moyenne des 30 derniers jours. Le retour en arrière garde ces textes.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from datetime import timedelta
from itertools import pairwise
from typing import Any

import sqlalchemy as sa
from alembic import op

from mgc.core.config import get_settings

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

_REFUEL_STEP_PCT = 5
_MIN_USED_PCT = 3
_MAX_MARGIN = 1.5
_LEVELS = re.compile(r"De (\d+) % à (\d+) %")

_instant = sa.DateTime(timezone=True)
_snapshots = sa.table(
    "snapshots",
    sa.column("id", sa.BigInteger),
    sa.column("vehicle_id", sa.BigInteger),
    sa.column("captured_at", _instant),
    sa.column("odometer_km", sa.Double),
    sa.column("fuel_pct", sa.Integer),
    sa.column("discarded", sa.Boolean),
)
_events = sa.table(
    "events",
    sa.column("id", sa.BigInteger),
    sa.column("vehicle_id", sa.BigInteger),
    sa.column("type", sa.String),
    sa.column("body", sa.String),
    sa.column("occurred_at", _instant),
)


def upgrade() -> None:
    db = op.get_bind()
    tank_l = get_settings().tank_capacity_l
    for vehicle_id in db.scalars(sa.text("SELECT id FROM vehicles")).all():
        _correct(db, vehicle_id, tank_l)


def downgrade() -> None:
    pass


def _correct(db: sa.Connection, vehicle_id: int, tank_l: float) -> None:
    levels = db.execute(
        sa.select(_snapshots)
        .where(
            _snapshots.c.vehicle_id == vehicle_id,
            _snapshots.c.fuel_pct.is_not(None),
            ~_snapshots.c.discarded,
        )
        .order_by(_snapshots.c.captured_at, _snapshots.c.id)
    ).all()
    average = _average(levels, tank_l)
    corrected = 0
    for event in db.execute(
        sa.select(_events).where(_events.c.vehicle_id == vehicle_id, _events.c.type == "refuel")
    ).all():
        body = _body(event, levels, average, tank_l)
        if body is not None and body != event.body:
            db.execute(sa.update(_events).where(_events.c.id == event.id).values(body=body))
            corrected += 1
    if corrected:
        print(f"Pleins corrigés : {corrected}.")


def _body(event: Any, levels: Sequence[Any], average: float | None, tank_l: float) -> str | None:
    """Nouveau texte, ou None si les deux relevés du plein ne se retrouvent pas."""
    found = _LEVELS.match(event.body)
    if found is None:
        return None
    low, high = int(found[1]), int(found[2])
    for before, after in pairwise(levels):
        if after.captured_at == event.occurred_at and (before.fuel_pct, after.fuel_pct) == (
            low,
            high,
        ):
            break
    else:
        return None
    litres = (high - low) * tank_l / 100
    distance = after.odometer_km - before.odometer_km
    if average is None and distance >= 0.1:
        return f"De {low} % à {high} %, soit au moins {math.floor(litres)} L."
    burnt = min(distance * (average or 0), low * tank_l) / 100
    return f"De {low} % à {high} %, soit environ {litres + burnt:.0f} L."


def _average(levels: Sequence[Any], tank_l: float) -> float | None:
    """Consommation des 30 derniers jours, en L/100 km : baisses de jauge entre deux pleins."""
    if not levels:
        return None
    recent = [
        row for row in levels if row.captured_at >= levels[-1].captured_at - timedelta(days=30)
    ]
    segments = [[recent[0]]]
    for before, after in pairwise(recent):
        if after.fuel_pct - before.fuel_pct >= _REFUEL_STEP_PCT:
            segments.append([])
        segments[-1].append(after)
    driven = [s for s in segments if s[-1].odometer_km > s[0].odometer_km]
    used = sum(s[0].fuel_pct - s[-1].fuel_pct for s in driven)
    distance = sum(s[-1].odometer_km - s[0].odometer_km for s in driven)
    if used < _MIN_USED_PCT or len(driven) * tank_l / distance > _MAX_MARGIN:
        return None
    return round(used * tank_l / distance, 1)
