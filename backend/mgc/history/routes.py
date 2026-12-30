from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, computed_field
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.auth.deps import require_user
from mgc.commands.models import Command
from mgc.commands.routes import CommandOut
from mgc.core.db import Db, utcnow
from mgc.history.cursor import Cursor
from mgc.history.models import Trip
from mgc.history.stats import (
    Consumption,
    ConsumptionBucket,
    DistanceBucket,
    FuelPoint,
    OdometerPoint,
    StatsRange,
    consumption_buckets,
    distance_buckets,
    period_consumption,
    trip_consumption,
)
from mgc.notifications.models import Event, EventType
from mgc.services import AppServices
from mgc.vehicle.models import Snapshot

router = APIRouter(prefix="/api", tags=["historique"], dependencies=[Depends(require_user)])

Limit = Annotated[int, Query(ge=1, le=100)]


class TripOut(BaseModel):
    id: int
    started_at: datetime
    ended_at: datetime
    start_unknown: bool
    distance_km: float
    start_odometer_km: float
    end_odometer_km: float
    fuel_start_pct: int | None
    fuel_end_pct: int | None
    refuelled: bool
    in_progress: bool
    consumption: Consumption | None

    @classmethod
    def build(cls, trip: Trip, tank_l: float) -> TripOut:
        return cls(
            id=trip.id,
            started_at=trip.started_at,
            ended_at=trip.ended_at,
            start_unknown=trip.start_unknown,
            distance_km=trip.distance_km,
            start_odometer_km=trip.start_odometer_km,
            end_odometer_km=trip.end_odometer_km,
            fuel_start_pct=trip.fuel_start_pct,
            fuel_end_pct=trip.fuel_end_pct,
            refuelled=trip.refuelled,
            in_progress=trip.is_open,
            consumption=trip_consumption(trip, tank_l),
        )


class StatsOut(BaseModel):
    range: StatsRange
    collecting_since: datetime | None
    distance_km: float
    trip_count: int
    consumption: Consumption | None
    distance_unit: Literal["day", "week", "month"]
    distance: list[DistanceBucket]
    consumption_unit: Literal["week", "month"]
    consumption_trend: list[ConsumptionBucket]
    odometer: list[OdometerPoint]


async def _trips_before(
    db: AsyncSession, vehicle_id: int, before: Cursor | None, limit: int
) -> list[Trip]:
    query = select(Trip).where(Trip.vehicle_id == vehicle_id)
    if before is not None:
        query = query.where(before.older("trip", Trip.ended_at, Trip.id, int))
    return list(await db.scalars(query.order_by(Trip.ended_at.desc(), Trip.id.desc()).limit(limit)))


def _cursor(before: Annotated[str | None, Query(max_length=120)] = None) -> Cursor | None:
    """Le `cursor` de la dernière entrée déjà lue."""
    return Cursor.parse(before) if before else None


Before = Annotated[Cursor | None, Depends(_cursor)]


@router.get("/stats")
async def read_stats(
    services: AppServices, db: Db, range: StatsRange = StatsRange.MONTH
) -> StatsOut:
    settings = services.settings
    vehicle = await services.vehicles.require_vehicle(db)
    now = utcnow()
    today = now.astimezone(settings.tz).date()
    first_day = today - timedelta(days=range.days - 1)
    since = datetime.combine(first_day, datetime.min.time(), tzinfo=settings.tz)

    trips = list(
        await db.scalars(
            select(Trip)
            .where(Trip.vehicle_id == vehicle.id, Trip.ended_at >= since)
            .order_by(Trip.ended_at)
        )
    )
    rows = (
        await db.execute(
            select(Snapshot.captured_at, Snapshot.odometer_km, Snapshot.fuel_pct)
            .where(
                Snapshot.vehicle_id == vehicle.id,
                Snapshot.captured_at >= since,
                ~Snapshot.discarded,
            )
            .order_by(Snapshot.captured_at, Snapshot.id)
        )
    ).all()
    collecting_since = await db.scalar(
        select(func.min(Snapshot.captured_at)).where(
            Snapshot.vehicle_id == vehicle.id, ~Snapshot.discarded
        )
    )
    fuel = [FuelPoint(at=at, odometer_km=km, fuel_pct=pct) for at, km, pct in rows if pct]

    distance_unit: Literal["day", "week", "month"] = {
        StatsRange.MONTH: "day",
        StatsRange.QUARTER: "week",
        StatsRange.YEAR: "month",
    }[range]  # type: ignore[assignment]
    consumption_unit: Literal["week", "month"] = "month" if range is StatsRange.YEAR else "week"
    return StatsOut(
        range=range,
        collecting_since=collecting_since,
        distance_km=round(sum(trip.distance_km for trip in trips), 1),
        trip_count=len(trips),
        consumption=period_consumption(fuel, settings.tank_capacity_l),
        distance_unit=distance_unit,
        distance=distance_buckets(trips, first_day, today, distance_unit, settings.tz),
        consumption_unit=consumption_unit,
        consumption_trend=consumption_buckets(
            fuel, first_day, today, consumption_unit, settings.tz, settings.tank_capacity_l
        ),
        odometer=_daily_odometer([(at, km) for at, km, _ in rows], services),
    )


def _daily_odometer(
    rows: list[tuple[datetime, float]], services: AppServices
) -> list[OdometerPoint]:
    """Garde le dernier relevé de chaque jour."""
    by_day = {at.astimezone(services.settings.tz).date(): (at, km) for at, km in rows}
    return [OdometerPoint(at=at, km=km) for at, km in by_day.values()]


@router.get("/trips")
async def list_trips(
    services: AppServices, db: Db, before: Before, limit: Limit = 20
) -> list[TripOut]:
    vehicle = await services.vehicles.require_vehicle(db)
    trips = await _trips_before(db, vehicle.id, before, limit)
    return [TripOut.build(trip, services.settings.tank_capacity_l) for trip in trips]


class EventOut(BaseModel):
    type: str
    title: str
    body: str


class JournalEntry(BaseModel):
    id: str
    kind: Literal["trip", "command", "event"]
    at: datetime
    trip: TripOut | None = None
    command: CommandOut | None = None
    event: EventOut | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def cursor(self) -> str:
        return str(Cursor(self.at, self.kind, self.key))

    @property
    def key(self) -> str:
        return self.id.split("-", 1)[1]


JournalKind = Literal["trip", "command", "event"]


@router.get("/history")
async def read_history(
    services: AppServices,
    db: Db,
    before: Before,
    kind: JournalKind | None = None,
    limit: Limit = 40,
) -> list[JournalEntry]:
    """Journal : trajets, commandes et événements, du plus récent au plus ancien."""
    vehicle = await services.vehicles.require_vehicle(db)
    tank_l = services.settings.tank_capacity_l
    entries: list[JournalEntry] = []
    if kind in (None, "trip"):
        entries += [
            JournalEntry(
                id=f"trip-{t.id}", kind="trip", at=t.ended_at, trip=TripOut.build(t, tank_l)
            )
            for t in await _trips_before(db, vehicle.id, before, limit)
        ]
    if kind in (None, "command"):
        commands = select(Command).where(Command.vehicle_id == vehicle.id)
        if before is not None:
            commands = commands.where(
                before.older("command", Command.created_at, Command.id, uuid.UUID)
            )
        entries += [
            JournalEntry(
                id=f"command-{c.id}",
                kind="command",
                at=c.created_at,
                command=CommandOut.model_validate(c),
            )
            for c in await db.scalars(
                commands.order_by(Command.created_at.desc(), Command.id.desc()).limit(limit)
            )
        ]
    if kind in (None, "event"):
        # L'échec d'une commande figure déjà sur la commande elle-même.
        events = select(Event).where(
            Event.vehicle_id == vehicle.id, Event.type != EventType.COMMAND_FAILED
        )
        if kind is None:
            # Le trajet dit déjà que la voiture a démarré : le répéter doublerait chaque ligne.
            recorded_trip = exists().where(
                Trip.vehicle_id == Event.vehicle_id,
                Trip.started_at <= Event.occurred_at,
                Trip.ended_at >= Event.occurred_at,
            )
            events = events.where(or_(Event.type != EventType.VEHICLE_START, ~recorded_trip))
        if before is not None:
            events = events.where(before.older("event", Event.occurred_at, Event.id, int))
        entries += [
            JournalEntry(
                id=f"event-{e.id}",
                kind="event",
                at=e.occurred_at,
                event=EventOut(type=e.type, title=e.title, body=e.body),
            )
            for e in await db.scalars(
                events.order_by(Event.occurred_at.desc(), Event.id.desc()).limit(limit)
            )
        ]
    # Tri stable : à date égale, l'ordre des types puis des identifiants est conservé.
    entries.sort(key=lambda entry: entry.at, reverse=True)
    return entries[:limit]
