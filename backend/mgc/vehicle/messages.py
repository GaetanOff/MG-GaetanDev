"""Messages de MG : démarrages, anomalies et alarmes.

MG les dépose dans une boîte liée au compte. La consulter ne réveille pas la voiture. MG Companion
la lit sans rien y modifier : les messages restent non lus dans l'application officielle.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.core.config import Settings
from mgc.core.db import SessionFactory, utcnow
from mgc.notifications.models import Event, EventType
from mgc.notifications.service import Notifier
from mgc.providers.base import ProviderError, SessionTakenOver
from mgc.vehicle.domain import MessageKind, VehicleMessage
from mgc.vehicle.models import Vehicle
from mgc.vehicle.service import VehicleService

logger = logging.getLogger(__name__)

# Un démarrage ancien n'apprend plus rien. Une alerte reste utile, même reçue en retard.
_START_FRESHNESS = timedelta(minutes=30)
_LATE = timedelta(minutes=10)
# MG envoie parfois plusieurs messages, d'identifiants différents, pour un même démarrage.
_SAME_START = timedelta(seconds=5)
# Écart toléré dans l'ordre d'arrivée des messages.
_DISORDER = timedelta(hours=1)
# Un quart d'heure au rythme par défaut.
_FAILURES_BEFORE_ALERT = 15
_STALLED_SECONDS = 900


class MessageWatcher:
    def __init__(
        self,
        sessions: SessionFactory,
        settings: Settings,
        notifier: Notifier,
        vehicles: VehicleService,
        *,
        on_start: Callable[[], None],
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = sessions
        self._settings = settings
        self._notifier = notifier
        self._vehicles = vehicles
        self._on_start = on_start
        self._clock = clock
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._failures = 0
        self._due = 0.0

    def start(self) -> None:
        if self._settings.saic_message_poll_seconds > 0:
            self._task = asyncio.create_task(self._run())

    @property
    def alive(self) -> bool:
        if self._settings.saic_message_poll_seconds == 0:
            return True
        return self._task is not None and not self._task.done() and time.monotonic() < self._due

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _run(self) -> None:
        while True:
            self._due = (
                time.monotonic() + self._settings.saic_message_poll_seconds + _STALLED_SECONDS
            )
            try:
                await self.check()
            except Exception:
                logger.exception("message_check_failed")
                await self._count_failure()
            await asyncio.sleep(self._settings.saic_message_poll_seconds)

    async def check(self) -> None:
        """Relève les nouveaux messages. Sans effet tant que la voiture n'est pas connue."""
        async with self._lock:
            provider = self._vehicles.provider
            if provider is None:
                return
            async with self._sessions() as db:
                vehicle = await self._vehicles.find_vehicle(db)
                if vehicle is None:
                    return
                last_id = vehicle.last_message_id
            try:
                messages = await provider.read_messages(until_id=last_id)
            except ProviderError as exc:
                # La synchronisation régulière signale déjà les pannes : pas de doublon ici.
                logger.info("message_check_skipped", extra={"code": exc.code})
                if not isinstance(exc, SessionTakenOver):
                    await self._count_failure()
                return
            async with self._sessions() as db:
                vehicle = await self._vehicles.require_vehicle(db)
                started_at = await self._record(db, vehicle, messages)
                await db.commit()
            self._failures = 0
            if started_at is not None:
                self._vehicles.mark_started(started_at)
                self._on_start()

    async def _count_failure(self) -> None:
        """Prévient si les alertes ne passent plus alors que la synchronisation, elle, marche."""
        self._failures += 1
        if self._failures != _FAILURES_BEFORE_ALERT:
            return
        try:
            async with self._sessions() as db:
                vehicle = await self._vehicles.find_vehicle(db)
                if vehicle is None or vehicle.last_error_code is not None:
                    self._failures -= 1
                    return
                await self._notifier.notify(
                    db,
                    vehicle_id=vehicle.id,
                    type=EventType.SYNC_ERROR,
                    title="Alertes MG indisponibles",
                    body="Les messages de MG sont illisibles depuis un moment. Les démarrages et"
                    " les alertes ne vous parviennent plus. L'état de la voiture reste à jour.",
                    occurred_at=self._clock(),
                )
                await db.commit()
        except Exception:
            logger.exception("message_failure_not_reported")

    async def _record(
        self, db: AsyncSession, vehicle: Vehicle, messages: list[VehicleMessage]
    ) -> datetime | None:
        """Ajoute les messages au journal. Renvoie l'heure du dernier démarrage s'il est récent."""
        now = self._clock()
        # À la première relève, les anciens messages rejoignent l'historique sans être notifiés.
        first_time = vehicle.messages_checked_at is None
        vehicle.messages_checked_at = now
        if not messages:
            return None
        known = set(
            await db.scalars(
                select(Event.external_id).where(
                    Event.vehicle_id == vehicle.id,
                    Event.external_id.in_([message.id for message in messages]),
                )
            )
        )
        # Si le dernier message lu a été supprimé dans l'application officielle, la relève remonte
        # plus loin que lui : ces vieux messages sont gardés, pas annoncés.
        newest_known = await db.scalar(
            select(func.max(Event.occurred_at)).where(
                Event.vehicle_id == vehicle.id, Event.external_id.is_not(None)
            )
        )
        starts = await _recorded_starts(db, vehicle, messages)
        started_at: datetime | None = None
        # MG date à la seconde : à égalité, l'ordre de la boîte départage.
        for message in sorted(reversed(messages), key=lambda m: m.sent_at):
            if message.id in known:
                continue
            fresh = not first_time and (
                newest_known is None or message.sent_at >= newest_known - _DISORDER
            )
            if message.kind is MessageKind.START:
                if any(abs(message.sent_at - start) <= _SAME_START for start in starts):
                    continue
                starts.append(message.sent_at)
                fresh = fresh and now - message.sent_at <= _START_FRESHNESS
                started_at = message.sent_at if fresh else started_at
            await self._notify(db, vehicle.id, message, notify=fresh)
        vehicle.last_message_id = messages[0].id
        return started_at

    async def _notify(
        self, db: AsyncSession, vehicle_id: int, message: VehicleMessage, *, notify: bool
    ) -> None:
        # L'heure n'est utile que si le message arrive en retard : sinon, c'est maintenant.
        late = self._clock() - message.sent_at > _LATE
        at = f" à {message.sent_at.astimezone(self._settings.tz):%H:%M}" if late else ""
        if message.kind is MessageKind.START:
            type_, title = EventType.VEHICLE_START, "Voiture démarrée"
            body = "Si ce n'est pas vous, vérifiez sa position."
        else:
            type_, title = EventType.ALARM, "Alerte de la voiture"
            # MG rédige ces titres en anglais : ils sont cités, pas traduits au hasard.
            body = f"Signalé par MG{at} : « {message.title} »."
        await self._notifier.notify(
            db,
            vehicle_id=vehicle_id,
            type=type_,
            title=title,
            body=body,
            occurred_at=message.sent_at,
            url="/localisation",
            external_id=message.id,
            allowed=notify,
            urgent=message.kind is MessageKind.ALARM,
        )


async def _recorded_starts(
    db: AsyncSession, vehicle: Vehicle, messages: list[VehicleMessage]
) -> list[datetime]:
    """Démarrages déjà au journal, sur la période des messages reçus."""
    dates = [message.sent_at for message in messages]
    return list(
        await db.scalars(
            select(Event.occurred_at).where(
                Event.vehicle_id == vehicle.id,
                Event.type == EventType.VEHICLE_START,
                Event.occurred_at >= min(dates) - _SAME_START,
                Event.occurred_at <= max(dates) + _SAME_START,
            )
        )
    )
