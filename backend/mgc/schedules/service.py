"""Chauffage programmé : MG ne propose pas de programmation sur la MG3, le serveur s'en charge.

Chaque occurrence part au plus une fois, même si le serveur redémarre, et jamais en retard de
plus de quelques minutes : un chauffage lancé une heure après le départ ne servirait à rien.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.auth.models import User
from mgc.commands.models import CommandSource, CommandStatus
from mgc.commands.service import CommandService
from mgc.core.db import SessionFactory, utcnow
from mgc.core.errors import AppError
from mgc.notifications.models import EventType
from mgc.notifications.service import Notifier
from mgc.schedules.models import ClimateSchedule
from mgc.schedules.weather import WeatherSource
from mgc.vehicle.domain import ClimateMode, CommandParams, CommandType, VehicleCommand
from mgc.vehicle.models import Vehicle
from mgc.vehicle.service import VehicleService
from mgc.vehicle.state import current_values

logger = logging.getLogger(__name__)

HEAT = VehicleCommand(type=CommandType.CLIMATE_START, params=CommandParams(mode=ClimateMode.HEAT))
# Au-delà, l'occurrence est abandonnée : le serveur était arrêté à l'heure prévue.
GRACE = timedelta(minutes=10)
_TICK_SECONDS = 20
# Le temps d'une commande complète, vérification comprise.
_COMMAND_WAIT_SECONDS = 180
_STALLED_SECONDS = 600

_NOT_STARTED = "Chauffage programmé non lancé"


def occurrence(schedule: ClimateSchedule, day: date, tz: ZoneInfo) -> datetime:
    return datetime.combine(day, schedule.start_time, tzinfo=tz)


def next_run(schedule: ClimateSchedule, now: datetime, tz: ZoneInfo) -> datetime | None:
    """Prochaine occurrence, ou None si la programmation est désactivée."""
    if not schedule.enabled or not schedule.weekdays:
        return None
    today = now.astimezone(tz).date()
    for offset in range(8):
        day = today + timedelta(days=offset)
        at = occurrence(schedule, day, tz)
        if day.weekday() in schedule.weekdays and at > now and schedule.last_run_on != day:
            return at
    return None


def _due(schedule: ClimateSchedule, now: datetime, tz: ZoneInfo) -> datetime | None:
    today = now.astimezone(tz).date()
    at = occurrence(schedule, today, tz)
    if (
        today.weekday() in schedule.weekdays
        and schedule.last_run_on != today
        and at >= schedule.updated_at
        and at <= now < at + GRACE
    ):
        return at
    return None


def degrees(value: float) -> str:
    return f"{round(value)} °C".replace("-", "−")


class ScheduleRunner:
    def __init__(
        self,
        sessions: SessionFactory,
        tz: ZoneInfo,
        vehicles: VehicleService,
        commands: CommandService,
        notifier: Notifier,
        weather: WeatherSource,
        *,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = sessions
        self._tz = tz
        self._vehicles = vehicles
        self._commands = commands
        self._notifier = notifier
        self.weather = weather
        self._clock = clock
        self._task: asyncio.Task[None] | None = None
        self._due_by = 0.0

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    @property
    def alive(self) -> bool:
        return self._task is not None and not self._task.done() and time.monotonic() < self._due_by

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _run(self) -> None:
        while True:
            self._due_by = time.monotonic() + _STALLED_SECONDS
            try:
                await self.tick()
            except Exception:
                logger.exception("schedule_tick_failed")
            self._due_by = time.monotonic() + _TICK_SECONDS + _STALLED_SECONDS
            await asyncio.sleep(_TICK_SECONDS)

    async def tick(self) -> None:
        """Lance les occurrences arrivées à échéance, l'une après l'autre."""
        now = self._clock()
        async with self._sessions() as db:
            schedules = await db.scalars(
                select(ClimateSchedule).where(ClimateSchedule.enabled).order_by(ClimateSchedule.id)
            )
            due = [(s, at) for s in schedules if (at := _due(s, now, self._tz)) is not None]
            # Noté avant l'envoi : une panne au milieu ne relancera pas le chauffage.
            for schedule, at in due:
                schedule.last_run_on = at.date()
            await db.commit()
        for schedule, at in due:
            try:
                await self._fire(schedule, at)
            except Exception:
                logger.exception("schedule_failed", extra={"schedule": schedule.id})

    async def _fire(self, schedule: ClimateSchedule, at: datetime) -> None:
        logger.info("schedule_due", extra={"schedule": schedule.id})
        async with self._sessions() as db:
            vehicle = await self._vehicles.find_vehicle(db)
            if vehicle is None:
                return
            values = current_values(vehicle, self._clock())
            forecast, refusal = await self._forecast(schedule, values, at)
            if refusal is not None:
                await self._report(db, vehicle, refusal, quiet=forecast is not None)
                return
            if values.get("engine_running"):
                await self._report(db, vehicle, "La voiture roule.", quiet=True)
                return
            owner = await db.scalar(select(User).order_by(User.created_at).limit(1))
            if owner is None:
                return
            try:
                command = await self._commands.submit(
                    db,
                    user_id=owner.id,
                    command=HEAT,
                    # Confirmé à l'activation de la programmation, garage fermé compris.
                    confirmed=True,
                    idempotency_key=f"schedule-{schedule.id}-{at:%Y%m%d%H%M}",
                    source=CommandSource.SCHEDULE,
                )
            except AppError as exc:
                await self._report(db, vehicle, exc.message)
                return
        result = await self._commands.wait(command.id, _COMMAND_WAIT_SECONDS)
        # Un échec est déjà notifié par le suivi de la commande.
        if result is None or result.status not in (CommandStatus.CONFIRMED, CommandStatus.RECEIVED):
            return
        local = at.astimezone(self._tz)
        body = f"Programmé à {local:%H:%M}" + (
            f", {degrees(forecast)} prévus." if forecast is not None else "."
        )
        async with self._sessions() as db:
            await self._notifier.notify(
                db,
                vehicle_id=vehicle.id,
                type=EventType.SCHEDULE,
                title="Chauffage programmé lancé",
                body=body,
                occurred_at=self._clock(),
                url="/commandes",
            )
            await db.commit()

    async def _forecast(
        self, schedule: ClimateSchedule, values: dict[str, Any], at: datetime
    ) -> tuple[float | None, str | None]:
        """Prévision et motif de refus. Un refus sans prévision est notifié : il surprendrait."""
        if schedule.below_c is None:
            return None, None
        latitude, longitude = values.get("latitude"), values.get("longitude")
        if latitude is None or longitude is None:
            return None, "Position de la voiture inconnue : pas de prévision météo."
        forecast = await self.weather.temperature_at(latitude, longitude, at)
        if forecast is None:
            return None, "La prévision météo n'a pas pu être lue."
        if forecast >= schedule.below_c:
            return forecast, f"{degrees(forecast)} prévus, seuil à {degrees(schedule.below_c)}."
        return forecast, None

    async def _report(
        self, db: AsyncSession, vehicle: Vehicle, body: str, *, quiet: bool = False
    ) -> None:
        """Explique un chauffage qui ne part pas. `quiet` : dans l'historique seulement."""
        await self._notifier.notify(
            db,
            vehicle_id=vehicle.id,
            type=EventType.SCHEDULE,
            title=_NOT_STARTED,
            body=body,
            occurred_at=self._clock(),
            url="/commandes",
            allowed=not quiet,
        )
        await db.commit()
