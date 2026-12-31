"""Synchronisation du véhicule et vue consolidée."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import logging
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.core.config import Settings
from mgc.core.crypto import sha256_hex
from mgc.core.db import SessionFactory, utcnow
from mgc.core.errors import ServiceUnavailable, TooManyRequests
from mgc.history.models import Trip
from mgc.notifications.models import Event, EventType
from mgc.notifications.service import Notifier
from mgc.providers.base import (
    EmptyStatus,
    InvalidCredentials,
    ProviderError,
    ServerClockWrong,
    ServiceDown,
    SessionState,
    SessionTakenOver,
    VehicleProvider,
    VehicleUnreachable,
)
from mgc.vehicle.alerts import evaluate
from mgc.vehicle.domain import ReadSource, VehicleIdentity, VehicleStatus
from mgc.vehicle.models import Snapshot, Vehicle
from mgc.vehicle.state import (
    current_values,
    ingest,
    is_position_unconfirmed,
    is_range_outdated,
    last_value,
    observed_at,
)

logger = logging.getLogger(__name__)

_FAILURES_BEFORE_ALERT = 4
# Aucun passage ne dure aussi longtemps : au-delà, la boucle est bloquée.
_STALLED_SECONDS = 900
_DRIVING_INTERVAL = timedelta(minutes=5)
_START_FOLLOW_UP = timedelta(minutes=20)
# Lecture quotidienne restée sans réponse : nouveaux essais avant de reprendre le rythme normal.
_WAKE_RETRIES = 2
_WAKE_RETRY_DELAY = timedelta(hours=2)
# MG répète le relevé du départ pendant tout le trajet. Au-delà, il a sans doute manqué l'arrêt.
_LONGEST_DRIVE = timedelta(hours=4)
_DOOR_FIELDS = ("door_driver", "door_passenger", "door_rear_left", "door_rear_right", "boot")


class ConnectionStatus(StrEnum):
    NOT_CONFIGURED = "not_configured"
    SYNCING = "syncing"
    PAUSED = "paused"
    ERROR = "error"
    UNAVAILABLE = "unavailable"
    STALE = "stale"
    ONLINE = "online"


class Connection(BaseModel):
    status: ConnectionStatus
    error_code: str | None = None
    message: str | None = None
    captured_at: datetime | None = None
    last_sync_at: datetime | None = None
    paused_until: datetime | None = None
    refresh_available_at: datetime | None = None


class CommandView(BaseModel):
    type: str
    modes: list[str] | None


class VehicleView(BaseModel):
    name: str
    model_year: str | None
    series: str | None
    color: str | None
    vin_suffix: str
    values: dict[str, Any]
    doors_observed_at: datetime | None
    locked_observed_at: datetime | None
    position_unconfirmed: bool
    range_outdated: bool
    commands: list[CommandView]


_ERROR_MESSAGES = {
    error.code: error.message
    for error in (
        VehicleUnreachable,
        ServiceDown,
        InvalidCredentials,
        EmptyStatus,
        ServerClockWrong,
    )
}


class VehicleService:
    def __init__(
        self,
        sessions: SessionFactory,
        settings: Settings,
        notifier: Notifier,
        *,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = sessions
        self._settings = settings
        self._notifier = notifier
        self._clock = clock
        self.provider: VehicleProvider | None = None
        self.vehicle_id: int | None = None
        self._refresh_task: asyncio.Task[None] | None = None
        self._last_wake_attempt: datetime | None = None
        self._failed_wakes = 0
        self._last_refresh_request: datetime | None = None
        self._failures = 0
        self._error_reported = False
        # Erreur survenue avant que la voiture soit connue : elle n'a pas encore de ligne en base.
        self._early_error: str | None = None
        self._started_at: datetime | None = None
        # Les équipements sont relus une fois par démarrage : leur interprétation peut évoluer.
        self._identified = False
        self._store_lock = asyncio.Lock()

    # Fournisseur

    async def set_provider(self, provider: VehicleProvider | None) -> None:
        previous, self.provider = self.provider, provider
        self._failures = 0
        self._error_reported = False
        self._early_error = None
        self._last_refresh_request = None
        self._identified = False
        if previous is not None:
            await previous.close()

    async def register(self, db: AsyncSession, identity: VehicleIdentity) -> Vehicle:
        vin_hash = self._vin_digest(identity.vin)
        suffix = identity.vin[-6:]
        # La fin du VIN retrouve la voiture après un changement de MASTER_KEY, ou si elle a été
        # enregistrée avec l'ancienne empreinte.
        vehicle = await db.scalar(
            select(Vehicle)
            .where(or_(Vehicle.vin_hash == vin_hash, Vehicle.vin_suffix == suffix))
            .order_by((Vehicle.vin_hash == vin_hash).desc())
            .limit(1)
        )
        if vehicle is None:
            vehicle = Vehicle(vin_suffix=suffix, state={}, active_alerts=[])
            db.add(vehicle)
        vehicle.vin_hash = vin_hash
        vehicle.name = identity.name
        vehicle.model_year = identity.model_year
        vehicle.series = identity.series
        vehicle.color = identity.color
        vehicle.commands = [c.model_dump(mode="json") for c in identity.commands]
        await db.flush()
        self.vehicle_id = vehicle.id
        self._identified = True
        return vehicle

    def _vin_digest(self, vin: str) -> str:
        """Avec une clé absente de la base : un VIN se retrouve vite depuis une empreinte nue."""
        if self._settings.master_key is None:
            return sha256_hex(vin)
        return hmac.new(self._settings.master_key_bytes, vin.encode(), "sha256").hexdigest()

    async def require_vehicle(self, db: AsyncSession) -> Vehicle:
        vehicle = await self.find_vehicle(db)
        if vehicle is None:
            raise ServiceUnavailable("Aucune voiture n'est encore synchronisée.", code="no_vehicle")
        return vehicle

    async def find_vehicle(self, db: AsyncSession) -> Vehicle | None:
        if self.vehicle_id is not None:
            return await db.get(Vehicle, self.vehicle_id)
        vehicle = await db.scalar(select(Vehicle).order_by(Vehicle.id.desc()).limit(1))
        if vehicle is not None:
            self.vehicle_id = vehicle.id
        return vehicle

    # Synchronisation

    @property
    def refreshing(self) -> bool:
        return self._refresh_task is not None and not self._refresh_task.done()

    async def request_refresh(self) -> None:
        """Lance une lecture directe à la demande de l'utilisateur."""
        if self.provider is None:
            raise ServiceUnavailable("Le compte MG n'est pas configuré.", code="not_configured")
        if self.refreshing:
            return
        available_at = self._refresh_available_at()
        if available_at is not None:
            wait = int((available_at - self._clock()).total_seconds()) + 1
            raise TooManyRequests(
                wait, f"Attendez {wait} s avant de réveiller à nouveau la voiture."
            )
        self._last_refresh_request = self._clock()
        self._refresh_task = asyncio.create_task(self.sync(live=True, user_initiated=True))

    def _refresh_available_at(self) -> datetime | None:
        if self._last_refresh_request is None:
            return None
        cooldown = timedelta(seconds=self._settings.saic_refresh_cooldown_seconds)
        available_at = self._last_refresh_request + cooldown
        return available_at if available_at > self._clock() else None

    def mark_started(self, at: datetime) -> None:
        """MG vient de signaler un démarrage : la voiture sera suivie de plus près."""
        self._started_at = at

    def _started_recently(self) -> bool:
        return self._started_at is not None and self._clock() - self._started_at < _START_FOLLOW_UP

    async def tick(self) -> timedelta:
        """Passage régulier. Renvoie le délai avant le suivant, plus court pendant un trajet."""
        interval = timedelta(minutes=self._settings.saic_poll_minutes)
        if self.provider is None or self.refreshing:
            return interval
        async with self._sessions() as db:
            live = self._should_wake(await self.find_vehicle(db))
        if live:
            await self._wake()
        else:
            await self.sync(live=False, user_initiated=False)
        await self._check_lock(just_tried=live)
        driving = await self._watch_vehicle() or self._started_recently()
        return min(interval, _DRIVING_INTERVAL) if driving else interval

    def _may_wake(self, vehicle: Vehicle) -> bool:
        """Le serveur a-t-il le droit de réveiller la voiture de lui-même ?"""
        if self._settings.saic_wake_hours == 0 or self._settings.is_demo:
            return False
        voltage = vehicle.state.get("aux_battery_v", {}).get("v")
        return voltage is None or voltage >= self._settings.saic_min_wake_voltage

    def _should_wake(self, vehicle: Vehicle | None) -> bool:
        if vehicle is None or self._paused or not self._may_wake(vehicle):
            return False
        now = self._clock()
        interval = timedelta(hours=self._settings.saic_wake_hours)
        if vehicle.last_live_at is not None and now - vehicle.last_live_at < interval:
            return False
        if self._last_wake_attempt is None:
            return True
        retrying = 0 < self._failed_wakes <= _WAKE_RETRIES
        delay = min(_WAKE_RETRY_DELAY, interval) if retrying else interval
        return now - self._last_wake_attempt >= delay

    async def _wake(self) -> None:
        """Lecture directe quotidienne. Compte les essais restés sans réponse."""
        before = self._last_wake_attempt, self._failed_wakes
        self._last_wake_attempt = self._clock()
        # `_store` remet ce compte à zéro si la voiture répond.
        self._failed_wakes = 1 if self._failed_wakes > _WAKE_RETRIES else self._failed_wakes + 1
        await self.sync(live=True, user_initiated=False)
        if self._paused:
            # L'application officielle tient la session : la voiture n'a pas été appelée.
            self._last_wake_attempt, self._failed_wakes = before

    @property
    def _paused(self) -> bool:
        """L'application officielle a pris la session."""
        return self.provider is not None and self.provider.session.state is SessionState.PAUSED

    async def sync(self, *, live: bool, user_initiated: bool) -> None:
        provider = self.provider
        if provider is None:
            return
        try:
            async with self._sessions() as db:
                if not self._identified or await self.find_vehicle(db) is None:
                    await self.register(db, await provider.identify())
                    await db.commit()
            if live:
                await self._read_live(provider, user_initiated=user_initiated)
            else:
                await self._store(await provider.read_cached(), live=False)
        except ProviderError as exc:
            await self._record_failure(exc, user_initiated=user_initiated)
        except Exception:
            logger.exception("sync_failed")
            await self._record_failure(ProviderError(), user_initiated=user_initiated)
        else:
            await self._record_success()

    async def _read_live(self, provider: VehicleProvider, *, user_initiated: bool) -> None:
        try:
            status = await provider.read_live(user_initiated=user_initiated)
        except VehicleUnreachable:
            # La voiture dort : le dernier état connu de MG reste utile. L'utilisateur qui a
            # demandé une lecture directe doit tout de même savoir qu'elle a échoué.
            await self._store(await provider.read_cached(), live=False)
            if user_initiated:
                raise
        else:
            await self._store(status, live=True)

    async def record_status(self, status: VehicleStatus) -> bool:
        """Enregistre un état reçu en réponse à une commande. Renvoie False s'il est faux."""
        return await self._store(status, live=True)

    async def _store(self, status: VehicleStatus, *, live: bool) -> bool:
        now = self._clock()
        # Un relevé se compare au précédent : deux à la fois compteraient le même trajet deux fois.
        async with self._store_lock, self._sessions() as db:
            vehicle = await self.require_vehicle(db)
            credible = await ingest(
                db, vehicle, status, now=now, tank_l=self._settings.tank_capacity_l
            )
            if live:
                vehicle.last_live_at = now
                self._failed_wakes = 0
            await db.commit()
        return credible

    async def _record_success(self) -> None:
        self._failures = 0
        self._error_reported = False
        self._early_error = None
        now = self._clock()
        async with self._sessions() as db:
            vehicle = await self.require_vehicle(db)
            vehicle.last_attempt_at = vehicle.last_success_at = now
            vehicle.last_error_code = None
            await db.commit()

    async def _record_failure(self, exc: ProviderError, *, user_initiated: bool) -> None:
        logger.info("sync_error", extra={"code": exc.code, "user_initiated": user_initiated})
        now = self._clock()
        async with self._sessions() as db:
            vehicle = await self.find_vehicle(db)
            if vehicle is None:
                self._early_error = exc.code
                return
            vehicle.last_attempt_at = vehicle.last_error_at = now
            vehicle.last_error_code = exc.code
            # L'application officielle a simplement repris la main : ce n'est pas un incident.
            if not isinstance(exc, SessionTakenOver):
                self._failures += 1
                await self._alert_failure(db, vehicle.id, exc, now)
            await db.commit()

    async def _alert_failure(
        self, db: AsyncSession, vehicle_id: int, exc: ProviderError, now: datetime
    ) -> None:
        urgent = isinstance(exc, InvalidCredentials)
        if self._error_reported or not (urgent or self._failures >= _FAILURES_BEFORE_ALERT):
            return
        self._error_reported = True
        await self._notifier.notify(
            db,
            vehicle_id=vehicle_id,
            type=EventType.SYNC_ERROR,
            title="Synchronisation interrompue",
            body=exc.message,
            occurred_at=now,
            url="/reglages" if urgent else "/",
        )

    async def _watch_vehicle(self) -> bool:
        """Surveille le verrouillage et les niveaux. Renvoie True si la voiture roule."""
        now = self._clock()
        async with self._sessions() as db:
            vehicle = await self.find_vehicle(db)
            if vehicle is None:
                return False
            # Sans péremption : tant que MG n'a pas transmis l'arrêt, la voiture roule.
            running = last_value(vehicle, "engine_running") is True
            running_at = observed_at(vehicle, "engine_running")
            driving = running and running_at is not None and now - running_at < _LONGEST_DRIVE
            if await self._left_open(db, vehicle, now) and not await self._check_pending(
                db, vehicle, now
            ):
                await self._alert_unlocked(db, vehicle, now)
            values = current_values(vehicle, now)
            raised, vehicle.active_alerts = evaluate(values, vehicle.active_alerts)
            for title, body in raised:
                await self._notifier.notify(
                    db,
                    vehicle_id=vehicle.id,
                    type=EventType.VEHICLE_INFO,
                    title=title,
                    body=body,
                    occurred_at=now,
                )
            await db.commit()
        return driving

    async def _check_lock(self, *, just_tried: bool) -> None:
        """Demande son état à la voiture avant d'alerter, une fois par arrêt.

        Le cache de MG garde souvent l'état de l'arrivée, d'avant le verrouillage à la clé.
        `just_tried` : la lecture quotidienne vient d'avoir lieu, inutile de recommencer.
        """
        provider = self.provider
        async with self._sessions() as db:
            vehicle = await self.find_vehicle(db)
            now = self._clock()
            pending = (
                vehicle is not None
                and await self._left_open(db, vehicle, now)
                and await self._check_pending(db, vehicle, now)
            )
            await db.commit()
        if not pending or provider is None or self._paused:
            return
        # La session de base est refermée : `_store` ouvre la sienne sur la même ligne.
        if not just_tried:
            try:
                await self._store(await provider.read_live(user_initiated=False), live=True)
            except SessionTakenOver:
                # L'application officielle garde la main : ce sera pour après la pause.
                return
            except ProviderError as exc:
                logger.info("lock_check_failed", extra={"code": exc.code})
            except Exception:
                logger.exception("lock_check_crashed")
        async with self._sessions() as db:
            vehicle = await self.require_vehicle(db)
            vehicle.lock_checked_at = self._clock()
            await db.commit()

    async def _check_pending(self, db: AsyncSession, vehicle: Vehicle, now: datetime) -> bool:
        """Une lecture directe peut-elle encore confirmer que la voiture est ouverte ?"""
        if not self._may_wake(vehicle) or await self._seen_open_live(db, vehicle, now):
            return False
        checked_at = vehicle.lock_checked_at
        if checked_at is None:
            return True
        arrived_at = await db.scalar(
            select(func.max(Trip.ended_at)).where(Trip.vehicle_id == vehicle.id)
        )
        moves = (arrived_at, await self._last_start(db, vehicle))
        return any(at is not None and at > checked_at for at in moves)

    async def _seen_open_live(self, db: AsyncSession, vehicle: Vehicle, now: datetime) -> bool:
        """L'état vient-il d'une lecture directe récente ? Ancienne, elle a le défaut du cache."""
        seen = observed_at(vehicle, "locked")
        if seen is None or now - seen >= self._unlocked_delay:
            return False
        live = select(Snapshot.id).where(
            Snapshot.vehicle_id == vehicle.id,
            Snapshot.captured_at == seen,
            Snapshot.source == ReadSource.LIVE,
            ~Snapshot.discarded,
        )
        return await db.scalar(live.limit(1)) is not None

    async def _last_start(self, db: AsyncSession, vehicle: Vehicle) -> datetime | None:
        """Dernier démarrage signalé par MG."""
        started_at: datetime | None = await db.scalar(
            select(func.max(Event.occurred_at)).where(
                Event.vehicle_id == vehicle.id, Event.type == EventType.VEHICLE_START
            )
        )
        return started_at

    @property
    def _unlocked_delay(self) -> timedelta:
        return timedelta(minutes=self._settings.unlocked_alert_minutes)

    async def _left_open(self, db: AsyncSession, vehicle: Vehicle, now: datetime) -> bool:
        """La voiture est-elle restée ouverte trop longtemps, sans que l'alerte soit partie ?"""
        seen = observed_at(vehicle, "locked")
        left_at = await self._last_start(db, vehicle)
        running = last_value(vehicle, "engine_running") is True
        if running:
            vehicle.lock_checked_at = None
        # Un verrouillage observé avant le dernier départ ne dit rien de la voiture garée.
        outdated = seen is not None and left_at is not None and left_at >= seen
        if seen is None or outdated or running or last_value(vehicle, "locked") is not False:
            vehicle.unlocked_since = None
            vehicle.unlocked_alert_sent = False
            return False
        since = vehicle.unlocked_since
        if since is None or (left_at is not None and since <= left_at):
            # Nouvel arrêt : le délai court depuis le relevé qui le montre.
            vehicle.unlocked_since = since = seen
            vehicle.unlocked_alert_sent = False
        return not vehicle.unlocked_alert_sent and now - since >= self._unlocked_delay

    async def _alert_unlocked(self, db: AsyncSession, vehicle: Vehicle, now: datetime) -> None:
        seen = observed_at(vehicle, "locked") or now
        at = f"{seen.astimezone(self._settings.tz):%H:%M}"
        verified = await self._seen_open_live(db, vehicle, now)
        vehicle.unlocked_alert_sent = True
        await self._notifier.notify(
            db,
            vehicle_id=vehicle.id,
            type=EventType.UNLOCKED,
            title="Voiture déverrouillée",
            body=f"Elle n'est pas verrouillée, vérification faite à {at}."
            if verified
            else f"Elle n'était pas verrouillée au dernier contact, à {at}.",
            occurred_at=now,
            url="/commandes",
        )

    # Lecture

    def connection(self, vehicle: Vehicle | None) -> Connection:
        captured_at = vehicle.captured_at if vehicle else None
        connection = Connection(
            status=ConnectionStatus.ONLINE,
            captured_at=captured_at,
            last_sync_at=vehicle.last_success_at if vehicle else None,
            refresh_available_at=self._refresh_available_at(),
        )
        session = self.provider.session if self.provider else None
        if session is None or session.state is SessionState.NOT_CONFIGURED:
            connection.status = ConnectionStatus.NOT_CONFIGURED
            return connection
        if self.refreshing:
            connection.status = ConnectionStatus.SYNCING
            return connection
        if session.state is SessionState.PAUSED:
            connection.status = ConnectionStatus.PAUSED
            connection.message = SessionTakenOver.message
            connection.paused_until = session.paused_until
            return connection

        error = vehicle.last_error_code if vehicle else self._early_error
        if error is not None and error != SessionTakenOver.code:
            unreachable = error == VehicleUnreachable.code
            connection.status = (
                ConnectionStatus.UNAVAILABLE if unreachable else ConnectionStatus.ERROR
            )
            connection.error_code = error
            connection.message = _ERROR_MESSAGES.get(error, ProviderError.message)
        elif captured_at is None:
            connection.status = ConnectionStatus.SYNCING
        elif self._clock() - captured_at > timedelta(hours=self._settings.stale_after_hours):
            connection.status = ConnectionStatus.STALE
        return connection

    def view(self, vehicle: Vehicle) -> VehicleView:
        return VehicleView(
            name=vehicle.name,
            model_year=vehicle.model_year,
            series=vehicle.series,
            color=vehicle.color,
            vin_suffix=vehicle.vin_suffix,
            values=current_values(vehicle, self._clock()),
            doors_observed_at=observed_at(vehicle, *_DOOR_FIELDS),
            locked_observed_at=observed_at(vehicle, "locked"),
            position_unconfirmed=is_position_unconfirmed(vehicle),
            range_outdated=is_range_outdated(vehicle),
            commands=[
                CommandView(type=command["type"], modes=command.get("modes"))
                for command in vehicle.commands
            ],
        )

    async def shutdown(self) -> None:
        if self._refresh_task is not None:
            self._refresh_task.cancel()
            await asyncio.gather(self._refresh_task, return_exceptions=True)
        if self.provider is not None:
            await self.provider.close()


class SyncScheduler:
    """Boucle de fond de la synchronisation."""

    def __init__(self, service: VehicleService) -> None:
        self._service = service
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._due = 0.0

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    @property
    def alive(self) -> bool:
        """La boucle tourne encore, et son dernier passage n'est pas en retard."""
        return self._task is not None and not self._task.done() and time.monotonic() < self._due

    def nudge(self) -> None:
        """Avance le prochain passage."""
        self._wake.set()

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _run(self) -> None:
        while True:
            delay = timedelta(minutes=5)
            self._due = time.monotonic() + _STALLED_SECONDS
            try:
                delay = await self._service.tick()
            except Exception:
                logger.exception("scheduler_tick_failed")
            self._due = time.monotonic() + delay.total_seconds() + _STALLED_SECONDS
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), delay.total_seconds())
