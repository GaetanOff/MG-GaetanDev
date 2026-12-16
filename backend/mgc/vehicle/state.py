"""Enregistrement des relevés et consolidation de l'état."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.history.models import Trip
from mgc.history.trips import Reading, refuelled_between, track
from mgc.notifications.models import Event, EventType
from mgc.vehicle.domain import VehicleStatus
from mgc.vehicle.models import Snapshot, Vehicle

logger = logging.getLogger(__name__)

# Ces états s'arrêtent seuls : un « actif » ancien ne veut plus rien dire.
_VOLATILE = frozenset(
    {"climate", "rear_window_heat", "seat_heat_left", "seat_heat_right", "engine_running"}
)
_VOLATILE_TTL = timedelta(minutes=20)
_INACTIVE: tuple[Any, ...] = (False, "off")

# Un kilométrage qui recule ou saute est d'abord tenu pour faux. S'il se répète, c'est la
# référence qui était fausse.
_MAX_SPEED_KMH = 200
_JUMP_MARGIN_KM = 20
_CONFIRMATIONS = 3
# Une lecture au kilométrage faux a souvent des niveaux faux aussi.
_DOUBTFUL = frozenset({"odometer_km", "fuel_pct", "fuel_range_km", "hybrid_battery_raw"})


async def ingest(
    db: AsyncSession, vehicle: Vehicle, status: VehicleStatus, *, now: datetime, tank_l: float
) -> None:
    """Enregistre un relevé : historique, trajets, pleins et état consolidé."""
    if vehicle.captured_at is not None and status.captured_at < vehicle.captured_at:
        return
    last = await db.scalar(
        select(Snapshot)
        .where(Snapshot.vehicle_id == vehicle.id)
        .order_by(Snapshot.captured_at.desc(), Snapshot.id.desc())
        .limit(1)
    )
    if last is not None and status.captured_at < last.captured_at:
        return

    known = status.known_values()
    trusted = last is None or _is_plausible(last, status)
    if status.odometer_km is None or not (trusted or _is_confirmed(vehicle, status.odometer_km)):
        # Verrouillage, portes et moteur restent à jour : seuls les chiffres douteux sont écartés.
        logger.warning("odometer_implausible")
        merge_state(
            vehicle, {k: v for k, v in known.items() if k not in _DOUBTFUL}, status.captured_at
        )
        return
    vehicle.suspect_odometer_km, vehicle.suspect_readings = None, 0
    if (
        last is not None
        and last.captured_at == status.captured_at
        and all(last.data.get(key) == value for key, value in known.items())
    ):
        last.last_seen_at = now
        return

    snapshot = Snapshot(
        vehicle_id=vehicle.id,
        source=status.source,
        captured_at=status.captured_at,
        last_seen_at=max(now, status.captured_at),
        odometer_km=status.odometer_km,
        fuel_pct=status.fuel_pct,
        fuel_range_km=status.fuel_range_km,
        journey_id=status.journey_id,
        data=known,
    )
    db.add(snapshot)
    merge_state(vehicle, known, status.captured_at)
    if not trusted:
        # Nouvelle référence : l'écart avec l'ancienne n'est pas un trajet.
        logger.warning("odometer_reference_replaced")
        await db.execute(
            update(Trip).where(Trip.vehicle_id == vehicle.id, Trip.is_open).values(is_open=False)
        )
    elif last is not None:
        await _derive_history(
            db, vehicle, Reading.from_snapshot(last), Reading.from_snapshot(snapshot), tank_l
        )
    await db.flush()


def _is_plausible(last: Snapshot, status: VehicleStatus) -> bool:
    if status.odometer_km is None:
        return False
    hours = (status.captured_at - last.captured_at).total_seconds() / 3600
    driven = status.odometer_km - last.odometer_km
    return 0 <= driven <= _JUMP_MARGIN_KM + hours * _MAX_SPEED_KMH


def _is_confirmed(vehicle: Vehicle, odometer_km: float) -> bool:
    suspect = vehicle.suspect_odometer_km
    agrees = suspect is not None and abs(odometer_km - suspect) <= _JUMP_MARGIN_KM * 5
    vehicle.suspect_readings = (vehicle.suspect_readings or 0) + 1 if agrees else 1
    vehicle.suspect_odometer_km = odometer_km
    return vehicle.suspect_readings >= _CONFIRMATIONS


async def _derive_history(
    db: AsyncSession, vehicle: Vehicle, previous: Reading, current: Reading, tank_l: float
) -> None:
    open_trip = await db.scalar(
        select(Trip)
        .where(Trip.vehicle_id == vehicle.id, Trip.is_open)
        .order_by(Trip.ended_at.desc())
        .limit(1)
    )
    created = track(open_trip, previous, current)
    if created is not None:
        created.vehicle_id = vehicle.id
        # Si MG a signalé le démarrage, l'heure de départ est connue au lieu d'être encadrée.
        started_at = await db.scalar(
            select(func.min(Event.occurred_at)).where(
                Event.vehicle_id == vehicle.id,
                Event.type == EventType.VEHICLE_START,
                Event.occurred_at > previous.captured_at,
                Event.occurred_at < current.captured_at,
            )
        )
        created.started_at = started_at or created.started_at
        db.add(created)
    if refuelled_between(previous, current):
        db.add(refuel_event(vehicle.id, previous, current, tank_l))


def refuel_event(vehicle_id: int, previous: Reading, current: Reading, tank_l: float) -> Event:
    added = (current.fuel_pct or 0) - (previous.fuel_pct or 0)
    return Event(
        vehicle_id=vehicle_id,
        type=EventType.REFUEL,
        title="Plein détecté",
        body=(
            f"De {previous.fuel_pct} % à {current.fuel_pct} %, "
            f"soit environ {added * tank_l / 100:.0f} L."
        ),
        occurred_at=current.captured_at,
    )


def merge_state(vehicle: Vehicle, known: dict[str, Any], at: datetime) -> None:
    stamp = at.isoformat()
    vehicle.state = {**vehicle.state, **{k: {"v": v, "at": stamp} for k, v in known.items()}}
    vehicle.captured_at = at


def current_values(vehicle: Vehicle, now: datetime) -> dict[str, Any]:
    values = {}
    for key, entry in vehicle.state.items():
        expired = now - datetime.fromisoformat(entry["at"]) > _VOLATILE_TTL
        if key in _VOLATILE and entry["v"] not in _INACTIVE and expired:
            continue
        values[key] = entry["v"]
    return values


def observed_at(vehicle: Vehicle, *fields: str) -> datetime | None:
    """Date la plus ancienne parmi les champs connus : on ne présente jamais plus frais que vrai."""
    stamps = [vehicle.state[f]["at"] for f in fields if f in vehicle.state]
    return min((datetime.fromisoformat(s) for s in stamps), default=None)
