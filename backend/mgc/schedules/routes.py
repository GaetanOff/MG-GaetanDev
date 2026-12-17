from __future__ import annotations

from datetime import datetime, time
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select

from mgc.auth.deps import require_user
from mgc.commands.service import ConfirmationRequired, check_available
from mgc.core.db import Db, utcnow
from mgc.core.errors import Conflict, NotFound
from mgc.schedules.models import ClimateSchedule
from mgc.schedules.service import HEAT, next_run
from mgc.services import AppServices

router = APIRouter(
    prefix="/api/schedules", tags=["programmation"], dependencies=[Depends(require_user)]
)

MAX_SCHEDULES = 6

Weekdays = Annotated[list[Annotated[int, Field(ge=0, le=6)]], Field(min_length=1, max_length=7)]
Threshold = Annotated[int | None, Field(ge=-20, le=25)]


def _minute(value: time) -> time:
    if value.tzinfo is not None:
        raise ValueError("heure locale attendue, sans fuseau")
    return value.replace(second=0, microsecond=0)


def _distinct(days: list[int] | None) -> list[int] | None:
    return None if days is None else sorted(set(days))


class ScheduleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: time
    weekdays: Weekdays
    below_c: Threshold = None
    enabled: bool = True
    # Le moteur peut démarrer : l'activation est confirmée comme une commande de climatisation.
    confirmed: bool = False

    check_minute = field_validator("start_time")(_minute)
    distinct_days = field_validator("weekdays")(_distinct)


class SchedulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_time: time | None = None
    weekdays: Weekdays | None = None
    below_c: Threshold = None
    # Distingue « seuil retiré » de « seuil inchangé ».
    clear_below: bool = False
    enabled: bool | None = None
    confirmed: bool = False

    @field_validator("start_time")
    @classmethod
    def _minute(cls, value: time | None) -> time | None:
        return None if value is None else _minute(value)

    distinct_days = field_validator("weekdays")(_distinct)


class ScheduleOut(BaseModel):
    id: int
    enabled: bool
    start_time: str
    weekdays: list[int]
    below_c: int | None
    next_run_at: datetime | None


def _out(schedule: ClimateSchedule, services: AppServices) -> ScheduleOut:
    return ScheduleOut(
        id=schedule.id,
        enabled=schedule.enabled,
        start_time=f"{schedule.start_time:%H:%M}",
        weekdays=schedule.weekdays,
        below_c=schedule.below_c,
        next_run_at=next_run(schedule, utcnow(), services.settings.tz),
    )


async def _find(db: Db, services: AppServices, schedule_id: int) -> ClimateSchedule:
    vehicle = await services.vehicles.require_vehicle(db)
    schedule = await db.get(ClimateSchedule, schedule_id)
    if schedule is None or schedule.vehicle_id != vehicle.id:
        raise NotFound
    return schedule


@router.get("")
async def list_schedules(services: AppServices, db: Db) -> list[ScheduleOut]:
    vehicle = await services.vehicles.find_vehicle(db)
    if vehicle is None:
        return []
    schedules = await db.scalars(
        select(ClimateSchedule)
        .where(ClimateSchedule.vehicle_id == vehicle.id)
        .order_by(ClimateSchedule.start_time, ClimateSchedule.id)
    )
    return [_out(schedule, services) for schedule in schedules]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_schedule(body: ScheduleIn, services: AppServices, db: Db) -> ScheduleOut:
    vehicle = await services.vehicles.require_vehicle(db)
    check_available(HEAT, vehicle)
    if body.enabled and not body.confirmed:
        raise ConfirmationRequired
    count = await db.scalar(select(func.count()).where(ClimateSchedule.vehicle_id == vehicle.id))
    if (count or 0) >= MAX_SCHEDULES:
        raise Conflict(f"{MAX_SCHEDULES} programmations au plus.", code="too_many_schedules")
    schedule = ClimateSchedule(
        vehicle_id=vehicle.id,
        enabled=body.enabled,
        start_time=body.start_time,
        weekdays=body.weekdays,
        below_c=body.below_c,
        updated_at=utcnow(),
    )
    db.add(schedule)
    await db.commit()
    return _out(schedule, services)


@router.patch("/{schedule_id}")
async def update_schedule(
    schedule_id: int, body: SchedulePatch, services: AppServices, db: Db
) -> ScheduleOut:
    schedule = await _find(db, services, schedule_id)
    if body.enabled and not schedule.enabled and not body.confirmed:
        raise ConfirmationRequired
    if body.start_time is not None:
        schedule.start_time = body.start_time
    if body.weekdays is not None:
        schedule.weekdays = body.weekdays
    if body.clear_below:
        schedule.below_c = None
    elif body.below_c is not None:
        schedule.below_c = body.below_c
    if body.enabled is not None:
        schedule.enabled = body.enabled
    # Repart de zéro : une heure déplacée plus tard dans la journée compte encore aujourd'hui.
    schedule.updated_at = utcnow()
    schedule.last_run_on = None
    await db.commit()
    return _out(schedule, services)


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(schedule_id: int, services: AppServices, db: Db) -> None:
    schedule = await _find(db, services, schedule_id)
    await db.delete(schedule)
    await db.commit()
