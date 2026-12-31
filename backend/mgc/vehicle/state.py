"""Enregistrement des relevés et consolidation de l'état."""

from __future__ import annotations

import logging
import math
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.history.models import Trip
from mgc.history.stats import MAX_TRIP_MARGIN, FuelPoint, period_consumption
from mgc.history.trips import (
    MIN_MOVE_KM,
    START_TOLERANCE,
    Bounds,
    Reading,
    refuelled_between,
    track,
)
from mgc.notifications.models import Event, EventType
from mgc.vehicle.domain import ReadSource, VehicleStatus
from mgc.vehicle.models import Snapshot, Vehicle

logger = logging.getLogger(__name__)

# Ces états s'arrêtent seuls : un « actif » ancien ne veut plus rien dire.
_VOLATILE = frozenset({"climate", "seat_heat_left", "seat_heat_right", "engine_running"})
_VOLATILE_TTL = timedelta(minutes=20)
_INACTIVE: tuple[Any, ...] = (False, "off")

# Ce que le cache recopie d'un relevé à l'autre : la position sans GPS, l'autonomie que MG tarde à
# recalculer. {champs comparés: champs à laisser tels quels dans l'état}
_COPIED = {
    ("latitude", "longitude"): frozenset({"latitude", "longitude", "position_at"}),
    ("fuel_range_km",): frozenset({"fuel_range_km"}),
}
# Sur quelques kilomètres, l'autonomie peut vraiment ne pas changer.
_RANGE_LAG_KM = 5

# Un kilométrage qui recule ou saute dénonce un relevé faux. Rien n'en est gardé : la jauge, les
# pneus et le verrouillage y sont faux aussi. S'il se répète, c'est la référence qui était fausse.
_MAX_SPEED_KMH = 200
_JUMP_MARGIN_KM = 20
_CONFIRMATIONS = 3
# MG répète un relevé faux pendant plusieurs minutes : seuls des relevés espacés se confirment.
_CONFIRMATION_GAP = timedelta(hours=1)
# Pendant ce délai, un relevé conforme à l'ancienne référence suffit à y revenir.
_RETURN_WINDOW = timedelta(days=2)
# MG décale parfois tout le message : son compteur vaut alors exactement 64 ou 128 fois le vrai.
_SHIFTS = (64, 128)

# Relevés qui donnent la consommation moyenne, pour estimer un plein.
_AVERAGE_WINDOW = timedelta(days=30)


async def ingest(
    db: AsyncSession, vehicle: Vehicle, status: VehicleStatus, *, now: datetime, tank_l: float
) -> bool:
    """Enregistre un relevé : historique, trajets, pleins et état consolidé.

    Renvoie False s'il est tenu pour faux : il ne prouve alors rien sur la voiture.
    """
    if vehicle.captured_at is not None and status.captured_at < vehicle.captured_at:
        return True
    last = await db.scalar(
        select(Snapshot)
        .where(Snapshot.vehicle_id == vehicle.id, ~Snapshot.discarded)
        .order_by(Snapshot.captured_at.desc(), Snapshot.id.desc())
        .limit(1)
    )
    if last is not None and status.captured_at < last.captured_at:
        return True

    trusted = last is None or _is_plausible(last, status)
    if not trusted and (former := await _former_reference(db, vehicle, status)) is not None:
        logger.warning("odometer_reference_restored")
        await _discard_since(db, vehicle, former.captured_at)
        last, trusted = former, True
        vehicle.former_snapshot_id = None
    # Décodé, ce relevé confirme la référence : il ne compte pas contre elle.
    shifted = last is not None and not trusted and _is_shifted(last, status)
    if shifted or status.odometer_km is None or not (trusted or _is_confirmed(vehicle, status)):
        logger.warning(
            "odometer_implausible",
            extra={
                "odometer_km": status.odometer_km,
                "reference_km": last.odometer_km if last else None,
                "captured_at": status.captured_at.isoformat(),
            },
        )
        if shifted:
            await _keep_shifted(db, vehicle, status, now)
        return False
    vehicle.suspect_odometer_km = vehicle.suspect_captured_at = None
    vehicle.suspect_readings = 0
    copied = await _copied_fields(db, vehicle, status)
    if last is not None and last.captured_at == status.captured_at:
        if last.source == ReadSource.LIVE and status.source is ReadSource.CACHE:
            status = _complete(last, status)
        if all(last.data.get(key) == value for key, value in status.known_values().items()):
            last.last_seen_at = now
            return True
    known = status.known_values()

    snapshot = _to_snapshot(vehicle, status, now)
    # Le relevé est gardé tel que reçu, pour être reconnu s'il revient. L'état, lui, ne prend pas
    # une ancienne valeur pour celle de l'arrivée.
    news = {key: value for key, value in known.items() if key not in copied}
    merge_state(vehicle, news, status.captured_at)
    if last is not None and not trusted:
        # Nouvelle référence : l'écart avec l'ancienne n'est pas un trajet.
        logger.warning("odometer_reference_replaced")
        vehicle.former_snapshot_id = last.id if await _is_established(db, last) else None
        await db.execute(
            update(Trip).where(Trip.vehicle_id == vehicle.id, Trip.is_open).values(is_open=False)
        )
    elif last is not None:
        await _derive_history(
            db, vehicle, Reading.from_snapshot(last), Reading.from_snapshot(snapshot), tank_l
        )
    # Ajouté à la fin : l'historique se déduit des seuls relevés d'avant, parfois de même date.
    db.add(snapshot)
    await db.flush()
    return True


def _to_snapshot(vehicle: Vehicle, status: VehicleStatus, now: datetime) -> Snapshot:
    return Snapshot(
        vehicle_id=vehicle.id,
        source=status.source,
        captured_at=status.captured_at,
        last_seen_at=max(now, status.captured_at),
        odometer_km=status.odometer_km,
        fuel_pct=status.fuel_pct,
        fuel_range_km=status.fuel_range_km,
        journey_id=status.journey_id,
        data=status.known_values(),
    )


def _complete(live: Snapshot, cached: VehicleStatus) -> VehicleStatus:
    """Lecture directe complétée par le cache daté de la même seconde.

    Le cache peut garder l'état d'avant : il ne donne que ce que la voiture n'a pas répondu. À une
    seconde d'écart, il l'emporte : MG répète un relevé pendant des heures, un vrai changement
    écarté une fois le resterait.
    """
    return VehicleStatus.model_validate(
        {**cached.known_values(), **live.data}
        | {"captured_at": live.captured_at, "source": ReadSource.LIVE}
    )


async def _copied_fields(
    db: AsyncSession, vehicle: Vehicle, status: VehicleStatus
) -> frozenset[str]:
    """Champs que le cache recopie d'un relevé plus ancien : ils ne disent rien de l'arrivée.

    Deux mesures ne tombent pas au même millionième de degré. Une valeur est comparée à la dernière
    connue, et à la dernière du cache : une lecture directe a pu en donner une autre entre-temps.
    """
    copied: frozenset[str] = frozenset()
    if status.source is not ReadSource.CACHE:
        return copied
    known = status.known_values()
    for compared, fields in _COPIED.items():
        received = [known.get(key) for key in compared]
        if None in received:
            continue
        if received == [last_value(vehicle, key) for key in compared] or received == (
            await _last_cached(db, vehicle, compared)
        ):
            copied |= fields
    return copied


async def _last_cached(
    db: AsyncSession, vehicle: Vehicle, fields: tuple[str, ...]
) -> list[Any] | None:
    data = await db.scalar(
        select(Snapshot.data)
        .where(
            Snapshot.vehicle_id == vehicle.id,
            Snapshot.source == ReadSource.CACHE,
            Snapshot.data[fields[0]].is_not(None),
            ~Snapshot.discarded,
        )
        .order_by(Snapshot.captured_at.desc(), Snapshot.id.desc())
        .limit(1)
    )
    return None if data is None else [data.get(key) for key in fields]


def _is_plausible(last: Snapshot, status: VehicleStatus) -> bool:
    return _is_reachable(last.odometer_km, last.captured_at, status)


def _is_reachable(from_km: float, since: datetime, status: VehicleStatus) -> bool:
    if status.odometer_km is None:
        return False
    hours = (status.captured_at - since).total_seconds() / 3600
    return 0 <= status.odometer_km - from_km <= _JUMP_MARGIN_KM + hours * _MAX_SPEED_KMH


def _is_shifted(last: Snapshot, status: VehicleStatus) -> bool:
    """Le kilométrage se décode-t-il exactement, d'une seule façon plausible ?"""
    if status.odometer_km is None:
        return False
    tenths = round(status.odometer_km * 10)
    decoded = [tenths // shift / 10 for shift in _SHIFTS if tenths % shift == 0]
    return (
        sum(_is_plausible(last, status.model_copy(update={"odometer_km": km})) for km in decoded)
        == 1
    )


async def _keep_shifted(
    db: AsyncSession, vehicle: Vehicle, status: VehicleStatus, now: datetime
) -> None:
    """Garde un relevé décalé, écarté partout : seuls sa date et son compteur serviront."""
    known = await db.scalar(
        select(Snapshot)
        .where(
            Snapshot.vehicle_id == vehicle.id,
            Snapshot.captured_at == status.captured_at,
            Snapshot.odometer_km == status.odometer_km,
            Snapshot.discarded,
        )
        .limit(1)
    )
    if known is not None:
        known.last_seen_at = now
        return
    snapshot = _to_snapshot(vehicle, status, now)
    snapshot.discarded = True
    db.add(snapshot)


async def _bounds(
    db: AsyncSession, vehicle: Vehicle, previous: Reading, current: Reading
) -> Bounds:
    """Ce que les relevés décalés reçus entre deux relevés justes disent du trajet."""
    if current.odometer_km - previous.odometer_km < MIN_MOVE_KM:
        return Bounds()
    rows = (
        await db.execute(
            select(Snapshot.captured_at, Snapshot.odometer_km)
            .where(
                Snapshot.vehicle_id == vehicle.id,
                Snapshot.captured_at > previous.captured_at,
                Snapshot.captured_at < current.captured_at,
                Snapshot.discarded,
            )
            .order_by(Snapshot.captured_at)
        )
    ).all()

    def seen_at(km: float) -> list[datetime]:
        shifted = {round(km * 10) * shift for shift in _SHIFTS}
        return [at for at, odometer in rows if round(odometer * 10) in shifted]

    still, arrived = seen_at(previous.odometer_km), seen_at(current.odometer_km)
    return Bounds(still_at=still[-1] if still else None, arrived_at=arrived[0] if arrived else None)


def _is_confirmed(vehicle: Vehicle, status: VehicleStatus) -> bool:
    """Compte les relevés suspects qui concordent. Relire le même ne prouve rien."""
    suspect_km, counted_at = vehicle.suspect_odometer_km, vehicle.suspect_captured_at
    if (
        suspect_km is not None
        and counted_at is not None
        and _is_reachable(suspect_km, counted_at, status)
    ):
        if status.captured_at - counted_at < _CONFIRMATION_GAP:
            return False
        vehicle.suspect_readings += 1
    else:
        vehicle.suspect_readings = 1
    vehicle.suspect_odometer_km = status.odometer_km
    vehicle.suspect_captured_at = status.captured_at
    return vehicle.suspect_readings >= _CONFIRMATIONS


async def _former_reference(
    db: AsyncSession, vehicle: Vehicle, status: VehicleStatus
) -> Snapshot | None:
    """Dernier relevé de l'ancienne référence, si celui-ci lui fait suite."""
    if vehicle.former_snapshot_id is None:
        return None
    former = await db.get(Snapshot, vehicle.former_snapshot_id)
    if former is None or status.captured_at - former.last_seen_at > _RETURN_WINDOW:
        return None
    return former if _is_plausible(former, status) else None


async def _is_established(db: AsyncSession, last: Snapshot) -> bool:
    """Une toute première lecture n'a rien prouvé : on n'y revient pas."""
    earlier = select(Snapshot.id).where(
        Snapshot.vehicle_id == last.vehicle_id,
        Snapshot.captured_at < last.captured_at,
        ~Snapshot.discarded,
    )
    return await db.scalar(earlier.limit(1)) is not None


async def _discard_since(db: AsyncSession, vehicle: Vehicle, since: datetime) -> None:
    """La référence était fausse depuis cette date : ses relevés, et tout ce qui en découle."""
    await db.execute(
        update(Snapshot)
        .where(Snapshot.vehicle_id == vehicle.id, Snapshot.captured_at > since)
        .values(discarded=True)
    )
    await db.execute(delete(Trip).where(Trip.vehicle_id == vehicle.id, Trip.ended_at > since))
    await db.execute(
        delete(Event).where(
            Event.vehicle_id == vehicle.id,
            Event.type == EventType.REFUEL,
            Event.occurred_at > since,
        )
    )


async def _derive_history(
    db: AsyncSession, vehicle: Vehicle, previous: Reading, current: Reading, tank_l: float
) -> None:
    # Sans le dernier niveau connu, un plein fait entre-temps passerait inaperçu.
    gauge = previous if previous.fuel_pct is not None else await _last_gauge(db, vehicle, previous)
    previous = replace(previous, fuel_pct=gauge.fuel_pct if gauge else None)
    last_trip = await db.scalar(
        select(Trip)
        .where(Trip.vehicle_id == vehicle.id)
        .order_by(Trip.ended_at.desc(), Trip.id.desc())
        .limit(1)
    )
    open_trip = last_trip if last_trip is not None and last_trip.is_open else None
    starts = await _starts_since(db, vehicle, last_trip, current)
    bounds = await _bounds(db, vehicle, previous, current)
    created = track(open_trip, previous, current, starts, bounds)
    if created is not None:
        created.vehicle_id = vehicle.id
        db.add(created)
    if gauge is not None and refuelled_between(gauge, current):
        average = await _average_consumption(db, vehicle, current, tank_l)
        db.add(refuel_event(vehicle.id, gauge, current, tank_l, average))


async def _starts_since(
    db: AsyncSession, vehicle: Vehicle, last_trip: Trip | None, current: Reading
) -> list[datetime]:
    """Démarrages signalés par MG depuis la fin du dernier trajet."""
    query = select(Event.occurred_at).where(
        Event.vehicle_id == vehicle.id,
        Event.type == EventType.VEHICLE_START,
        Event.occurred_at <= current.captured_at + START_TOLERANCE,
    )
    if last_trip is not None:
        query = query.where(Event.occurred_at >= last_trip.ended_at - START_TOLERANCE)
    return list(await db.scalars(query.order_by(Event.occurred_at)))


async def _last_gauge(db: AsyncSession, vehicle: Vehicle, until: Reading) -> Reading | None:
    """Dernier relevé dont le niveau de carburant est connu."""
    snapshot = await db.scalar(
        select(Snapshot)
        .where(
            Snapshot.vehicle_id == vehicle.id,
            Snapshot.captured_at <= until.captured_at,
            # Un compteur plus haut trahit une première référence fausse, jamais écartée.
            Snapshot.odometer_km <= until.odometer_km,
            Snapshot.fuel_pct.is_not(None),
            ~Snapshot.discarded,
        )
        .order_by(Snapshot.captured_at.desc(), Snapshot.id.desc())
        .limit(1)
    )
    return None if snapshot is None else Reading.from_snapshot(snapshot)


async def _average_consumption(
    db: AsyncSession, vehicle: Vehicle, until: Reading, tank_l: float
) -> float | None:
    """Consommation des 30 derniers jours, en L/100 km. None si elle est trop incertaine."""
    rows = await db.execute(
        select(Snapshot.captured_at, Snapshot.odometer_km, Snapshot.fuel_pct)
        .where(
            Snapshot.vehicle_id == vehicle.id,
            Snapshot.captured_at >= until.captured_at - _AVERAGE_WINDOW,
            Snapshot.captured_at <= until.captured_at,
            ~Snapshot.discarded,
        )
        .order_by(Snapshot.captured_at, Snapshot.id)
    )
    points = [FuelPoint(at=at, odometer_km=km, fuel_pct=fuel) for at, km, fuel in rows if fuel]
    average = period_consumption(points, tank_l)
    return None if average is None or average.margin > MAX_TRIP_MARGIN else average.value


def refuel_event(
    vehicle_id: int,
    previous: Reading,
    current: Reading,
    tank_l: float,
    average: float | None = None,
) -> Event:
    """Plein entre deux niveaux connus. `average` : consommation moyenne, en L/100 km.

    La jauge ne montre pas le carburant brûlé entre les deux, et remis avec le reste.
    """
    level = previous.fuel_pct or 0
    litres = ((current.fuel_pct or 0) - level) * tank_l / 100
    distance = current.odometer_km - previous.odometer_km
    if average is None and distance >= MIN_MOVE_KM:
        amount = f"au moins {math.floor(litres)} L"
    else:
        # On ne brûle pas plus que ce que contenait le réservoir.
        burnt = min(distance * (average or 0), level * tank_l) / 100
        amount = f"environ {litres + burnt:.0f} L"
    return Event(
        vehicle_id=vehicle_id,
        type=EventType.REFUEL,
        title="Plein détecté",
        body=f"De {previous.fuel_pct} % à {current.fuel_pct} %, soit {amount}.",
        occurred_at=current.captured_at,
    )


def merge_state(vehicle: Vehicle, known: dict[str, Any], at: datetime) -> None:
    stamp = at.isoformat()
    vehicle.state = {**vehicle.state, **{k: {"v": v, "at": stamp} for k, v in known.items()}}
    vehicle.captured_at = at
    odometer = last_value(vehicle, "odometer_km")
    if "latitude" in known:
        vehicle.position_odometer_km = odometer
    if "fuel_range_km" in known:
        vehicle.range_odometer_km = odometer


def is_position_unconfirmed(vehicle: Vehicle) -> bool:
    """La voiture a-t-elle roulé depuis sa dernière position mesurée ?"""
    return _driven_since(vehicle, vehicle.position_odometer_km) >= MIN_MOVE_KM


def is_range_outdated(vehicle: Vehicle) -> bool:
    """L'autonomie affichée est-elle encore celle d'avant le dernier trajet ?"""
    return _driven_since(vehicle, vehicle.range_odometer_km) >= _RANGE_LAG_KM


def _driven_since(vehicle: Vehicle, odometer_km: float | None) -> float:
    current: float | None = last_value(vehicle, "odometer_km")
    return 0 if current is None or odometer_km is None else current - odometer_km


def current_values(vehicle: Vehicle, now: datetime) -> dict[str, Any]:
    values = {}
    for key, entry in vehicle.state.items():
        expired = now - datetime.fromisoformat(entry["at"]) > _VOLATILE_TTL
        if key in _VOLATILE and entry["v"] not in _INACTIVE and expired:
            continue
        values[key] = entry["v"]
    return values


def last_value(vehicle: Vehicle, field: str) -> Any:
    """Dernière valeur reçue, même périmée pour l'affichage."""
    return vehicle.state.get(field, {}).get("v")


def observed_at(vehicle: Vehicle, *fields: str) -> datetime | None:
    """Date la plus ancienne parmi les champs connus : on ne présente jamais plus frais que vrai."""
    stamps = [vehicle.state[f]["at"] for f in fields if f in vehicle.state]
    return min((datetime.fromisoformat(s) for s in stamps), default=None)
