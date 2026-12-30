"""Historique fictif du mode DEMO.

Les trajets simulés passent par le même détecteur que les vrais relevés : les statistiques
affichées en DEMO exercent donc le code réel. Les lieux sont des places publiques de Bordeaux.
"""

from __future__ import annotations

import math
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.commands.models import Command, CommandStatus
from mgc.core.config import Settings
from mgc.history.models import Trip
from mgc.history.trips import Reading, refuelled_between, track
from mgc.notifications.models import Event, EventType
from mgc.vehicle.domain import Climate, CommandType, ReadSource, VehicleStatus
from mgc.vehicle.models import Snapshot, Vehicle
from mgc.vehicle.state import merge_state, refuel_event

_DAYS = 240
_KM_PER_FUEL_PCT = 8.5
_HOME = (44.8536, -0.5703)
_WORK = (44.8256, -0.5562)
_PLACES = ((44.8412, -0.5695), (44.8625, -0.5505), (44.8379, -0.5795), (44.8089, -0.5901))
_FAR_PLACES = ((44.6581, -1.1690), (44.8937, -0.1558), (45.1960, -0.7470))


@dataclass
class _Simulation:
    rng: random.Random
    tank_l: float
    odometer_km: float = 3184.6
    fuel_l: float = 29.0
    journey_id: int = 212
    position: tuple[float, float] = _HOME
    snapshots: list[Snapshot] = field(default_factory=list)
    trips: list[Trip] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)

    def status(self, at: datetime, *, running: bool = False, trip_km: float = 0.0) -> VehicleStatus:
        fuel_pct = round(self.fuel_l / self.tank_l * 100)
        winter = math.cos((at.timetuple().tm_yday - 15) / 365 * 2 * math.pi)
        return VehicleStatus(
            captured_at=at,
            source=ReadSource.DEMO,
            locked=not running,
            door_driver=False,
            door_passenger=False,
            door_rear_left=False,
            door_rear_right=False,
            boot=False,
            window_driver=False,
            engine_running=running,
            handbrake=not running,
            fuel_pct=fuel_pct,
            fuel_range_km=round(fuel_pct * _KM_PER_FUEL_PCT),
            odometer_km=round(self.odometer_km, 1),
            journey_id=self.journey_id,
            journey_km=round(trip_km, 1),
            interior_temp_c=round(17 - 8 * winter + self.rng.uniform(-2, 3)),
            aux_battery_v=round(14.1 if running else self.rng.uniform(12.5, 12.8), 1),
            tyre_front_left_bar=2.31,
            tyre_front_right_bar=2.34,
            tyre_rear_left_bar=2.28,
            tyre_rear_right_bar=2.24,
            climate=Climate.OFF,
            seat_heat_left=False,
            seat_heat_right=False,
            hybrid_battery_raw=self.rng.randint(48, 82),
            latitude=self.position[0],
            longitude=self.position[1],
            position_at=at,
        )


def _record(
    sim: _Simulation,
    vehicle_id: int,
    status: VehicleStatus,
    *,
    departure: datetime | None = None,
) -> None:
    snapshot = Snapshot(
        vehicle_id=vehicle_id,
        source=status.source,
        captured_at=status.captured_at,
        last_seen_at=status.captured_at,
        odometer_km=status.odometer_km,
        fuel_pct=status.fuel_pct,
        fuel_range_km=status.fuel_range_km,
        journey_id=status.journey_id,
        data=status.known_values(),
    )
    if sim.snapshots:
        previous = Reading.from_snapshot(sim.snapshots[-1])
        current = Reading.from_snapshot(snapshot)
        open_trip = sim.trips[-1] if sim.trips and sim.trips[-1].is_open else None
        # Le démarrage est signalé, comme par MG.
        starts = () if departure is None else (departure,)
        created = track(open_trip, previous, current, starts)
        if created is not None:
            created.vehicle_id = vehicle_id
            sim.trips.append(created)
        if refuelled_between(previous, current):
            sim.events.append(refuel_event(vehicle_id, previous, current, sim.tank_l))
    sim.snapshots.append(snapshot)


def _drive(
    sim: _Simulation,
    vehicle_id: int,
    departure: datetime,
    distance_km: float,
    destination: tuple[float, float],
) -> datetime:
    """Simule un trajet et renvoie son heure d'arrivée."""
    if sim.snapshots:
        sim.snapshots[-1].last_seen_at = departure - timedelta(minutes=sim.rng.randint(1, 9))
    sim.journey_id += 1
    speed = 24 if distance_km < 10 else 41 if distance_km < 40 else 82
    duration = timedelta(hours=distance_km / (speed * sim.rng.uniform(0.85, 1.15)))
    cold = max(0.0, math.cos((departure.timetuple().tm_yday - 15) / 365 * 2 * math.pi))
    litres_per_100 = 4.3 + 0.7 * cold + (0.9 if distance_km > 60 else 0.0)
    litres_per_100 += (0.8 if distance_km < 6 else 0.0) + sim.rng.uniform(-0.35, 0.35)

    stops = 2 if distance_km > 40 else 1
    for step in range(1, stops + 1):
        sim.odometer_km += distance_km / stops
        sim.fuel_l -= distance_km / stops * litres_per_100 / 100
        if step == stops:
            sim.position = destination
        at = departure + duration * step / stops
        _record(
            sim,
            vehicle_id,
            sim.status(at, running=step < stops, trip_km=distance_km * step / stops),
            departure=departure,
        )
    return departure + duration


def _refuel_if_needed(sim: _Simulation, vehicle_id: int, at: datetime) -> None:
    if sim.fuel_l < sim.tank_l * sim.rng.uniform(0.12, 0.24):
        sim.fuel_l = sim.tank_l * sim.rng.uniform(0.93, 0.99)
        _record(sim, vehicle_id, sim.status(at + timedelta(minutes=14)))


def _simulate(settings: Settings, vehicle_id: int, now: datetime) -> _Simulation:
    sim = _Simulation(rng=random.Random(2026), tank_l=settings.tank_capacity_l)  # noqa: S311
    rng = sim.rng
    midnight = now.astimezone(settings.tz).replace(hour=0, minute=0, second=0, microsecond=0)
    _record(sim, vehicle_id, sim.status(midnight - timedelta(days=_DAYS)))

    for offset in range(_DAYS - 1, -1, -1):
        day = midnight - timedelta(days=offset)
        plan: list[tuple[float, float, tuple[float, float]]] = []
        if day.weekday() < 5 and rng.random() < 0.86:
            plan += [(7.9, rng.uniform(11.2, 13.4), _WORK), (17.8, rng.uniform(11.2, 14.8), _HOME)]
            if rng.random() < 0.28:
                plan.append((19.4, rng.uniform(2.4, 6.5), rng.choice(_PLACES)))
                plan.append((21.6, rng.uniform(2.4, 6.5), _HOME))
        elif day.weekday() >= 5 and rng.random() < 0.8:
            if rng.random() < 0.36:
                far = rng.choice(_FAR_PLACES)
                length = rng.uniform(52, 128)
                plan += [(9.6, length, far), (17.2, length * rng.uniform(0.97, 1.05), _HOME)]
            else:
                plan += [(10.4, rng.uniform(3, 14), rng.choice(_PLACES))]
                plan += [(12.2, rng.uniform(3, 14), _HOME)]
        for hour, distance, destination in plan:
            departure = day + timedelta(hours=hour, minutes=rng.randint(-12, 14))
            if departure > now - timedelta(hours=3):
                break
            arrival = _drive(sim, vehicle_id, departure, distance, destination)
            _refuel_if_needed(sim, vehicle_id, arrival)
    return sim


def _past_activity(
    vehicle_id: int, user_id: uuid.UUID, now: datetime, tz: ZoneInfo
) -> list[Command | Event]:
    def command(
        hours: float,
        type_: CommandType,
        status: CommandStatus = CommandStatus.CONFIRMED,
        params: dict[str, object] | None = None,
        detail: str | None = None,
    ) -> Command:
        at = now - timedelta(hours=hours)
        return Command(
            vehicle_id=vehicle_id,
            user_id=user_id,
            idempotency_key=uuid.uuid4().hex,
            type=type_,
            params=params or {},
            status=status,
            detail=detail,
            created_at=at,
            sent_at=at,
            accepted_at=at + timedelta(seconds=2),
            finished_at=at + timedelta(seconds=9),
        )

    unlocked_at = now - timedelta(hours=21)
    last_contact = (unlocked_at - timedelta(minutes=16)).astimezone(tz)
    unreachable = "La voiture ne répond pas. Elle est peut-être en veille ou sans réseau."
    return [
        command(20, CommandType.LOCK),
        command(26, CommandType.CLIMATE_START, params={"mode": "heat"}),
        command(51, CommandType.UNLOCK),
        command(74, CommandType.LOCK, CommandStatus.FAILED, detail=unreachable),
        command(98, CommandType.SEAT_HEAT, params={"left": True, "right": False}),
        Event(
            vehicle_id=vehicle_id,
            type=EventType.COMMAND_FAILED,
            title="Verrouillage : refusé",
            body=unreachable,
            occurred_at=now - timedelta(hours=74),
            notified=True,
            read_at=now - timedelta(hours=70),
        ),
        Event(
            vehicle_id=vehicle_id,
            type=EventType.UNLOCKED,
            title="Voiture déverrouillée",
            body=f"Elle n'était pas verrouillée au dernier contact, à {last_contact:%H:%M}.",
            occurred_at=unlocked_at,
            notified=True,
        ),
    ]


async def reset_demo_history(
    db: AsyncSession, vehicle: Vehicle, user_id: uuid.UUID, settings: Settings, now: datetime
) -> VehicleStatus:
    """Remplace tout l'historique DEMO et renvoie l'état de départ de la voiture simulée."""
    for table in (Snapshot, Trip, Event, Command):
        await db.execute(delete(table).where(table.vehicle_id == vehicle.id))
    sim = _simulate(settings, vehicle.id, now)
    parked = sim.status(now)
    for trip in sim.trips:
        trip.is_open = False
    _record(sim, vehicle.id, parked)
    merge_state(vehicle, parked.known_values(), now)
    vehicle.last_success_at = vehicle.last_live_at = now
    vehicle.last_error_code = None
    vehicle.active_alerts = []
    vehicle.last_message_id = None
    vehicle.messages_checked_at = None
    db.add_all(
        [
            *sim.snapshots,
            *sim.trips,
            *sim.events,
            *_past_activity(vehicle.id, user_id, now, settings.tz),
        ]
    )
    await db.flush()
    return parked
