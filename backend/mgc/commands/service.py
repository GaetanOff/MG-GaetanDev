"""Cycle de vie des commandes à distance.

Une commande n'est « confirmée » que si l'état relu sur la voiture correspond à la demande.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.commands.models import ACTIVE_STATUSES, Command, CommandSource, CommandStatus
from mgc.core.db import SessionFactory, utcnow
from mgc.core.errors import AppError, Conflict, ServiceUnavailable
from mgc.notifications.models import EventType
from mgc.notifications.service import Notifier
from mgc.providers.base import ProviderError, VehicleProvider
from mgc.vehicle.domain import (
    SENSITIVE_COMMANDS,
    ClimateMode,
    CommandType,
    VehicleCommand,
    matches_expectation,
)
from mgc.vehicle.models import Vehicle
from mgc.vehicle.service import VehicleService

logger = logging.getLogger(__name__)

VERIFY_DELAYS_SECONDS = (4.0, 8.0, 12.0)
# La voiture date ses états à la seconde, avec sa propre horloge.
_CLOCK_TOLERANCE = timedelta(seconds=30)

_UNCONFIRMED = "La voiture n'a pas confirmé. Vérifiez son état avant de recommencer."
_INTERRUPTED = "Le serveur a redémarré pendant la commande. Vérifiez l'état de la voiture."
_LOST = "Le suivi de la commande a été perdu. Vérifiez l'état de la voiture."

_LABELS = {
    CommandType.LOCK: "Verrouillage",
    CommandType.UNLOCK: "Déverrouillage",
    CommandType.CLIMATE_START: "Climatisation",
    CommandType.CLIMATE_STOP: "Arrêt de la climatisation",
    CommandType.SEAT_HEAT: "Sièges chauffants",
    CommandType.FIND_CAR: "Appel de la voiture",
}
_SOURCE_LABELS = {CommandSource.SCHEDULE: "Chauffage programmé"}


class ConfirmationRequired(AppError):
    status_code = 409
    code = "confirmation_required"
    message = "Cette commande doit être confirmée."


class CommandUnavailable(AppError):
    status_code = 422
    code = "command_unavailable"
    message = "Votre voiture ne propose pas cette commande."


class CommandService:
    def __init__(
        self,
        sessions: SessionFactory,
        vehicles: VehicleService,
        notifier: Notifier,
        *,
        verify_delays: Sequence[float] = VERIFY_DELAYS_SECONDS,
        grace_seconds: float = 12,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = sessions
        self._vehicles = vehicles
        self._notifier = notifier
        self._verify_delays = verify_delays
        self._grace_seconds = grace_seconds
        self._clock = clock
        self._submit_lock = asyncio.Lock()
        self._tasks: dict[uuid.UUID, asyncio.Task[None] | None] = {}

    async def recover(self) -> None:
        """Au démarrage, clôt les commandes interrompues : leur effet est inconnu."""
        async with self._sessions() as db:
            await self._close_untracked(db, _INTERRUPTED)

    async def _close_untracked(self, db: AsyncSession, detail: str) -> None:
        """Clôt les commandes que plus aucune tâche ne suit. Elles bloqueraient les autres."""
        await db.execute(
            update(Command)
            .where(Command.status.in_(ACTIVE_STATUSES), Command.id.not_in(self._tasks))
            .values(
                status=CommandStatus.UNCONFIRMED,
                error_code="interrupted",
                detail=detail,
                finished_at=self._clock(),
            )
        )
        await db.commit()

    async def submit(
        self,
        db: AsyncSession,
        *,
        user_id: uuid.UUID,
        command: VehicleCommand,
        confirmed: bool,
        idempotency_key: str,
        source: CommandSource = CommandSource.APP,
    ) -> Command:
        if command.type in SENSITIVE_COMMANDS and not confirmed:
            raise ConfirmationRequired
        _check_params(command)
        provider = self._vehicles.provider
        if provider is None:
            raise ServiceUnavailable("Le compte MG n'est pas configuré.", code="not_configured")

        async with self._submit_lock:
            existing = await db.scalar(
                select(Command).where(
                    Command.user_id == user_id, Command.idempotency_key == idempotency_key
                )
            )
            params = command.params.model_dump(mode="json", exclude_none=True)
            if existing is not None:
                if (existing.type, existing.params) != (command.type.value, params):
                    raise Conflict(
                        "Cette demande a déjà servi à une autre commande.",
                        code="idempotency_key_reused",
                    )
                return existing
            vehicle = await self._vehicles.require_vehicle(db)
            check_available(command, vehicle)
            if await self.active(db, vehicle) is not None:
                raise Conflict("Une commande est déjà en cours.", code="command_in_progress")
            row = Command(
                id=uuid.uuid4(),
                vehicle_id=vehicle.id,
                user_id=user_id,
                idempotency_key=idempotency_key,
                type=command.type,
                params=params,
                source=source,
            )
            db.add(row)
            self._tasks[row.id] = None
            try:
                await db.commit()
            except BaseException:
                del self._tasks[row.id]
                raise

        command_id = row.id
        task = asyncio.create_task(self._run(command_id, command, provider, source))
        self._tasks[command_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(command_id, None))
        return row

    async def active(self, db: AsyncSession, vehicle: Vehicle) -> Command | None:
        command = await db.scalar(
            select(Command)
            .where(Command.vehicle_id == vehicle.id, Command.status.in_(ACTIVE_STATUSES))
            .order_by(Command.created_at.desc())
            .limit(1)
        )
        if command is None or command.id in self._tasks:
            return command
        # Sa tâche s'est arrêtée sans pouvoir écrire son issue, par exemple base coupée.
        await self._close_untracked(db, _LOST)
        return None

    async def read(self, db: AsyncSession, command_id: uuid.UUID) -> Command | None:
        command = await db.get(Command, command_id)
        if (
            command is not None
            and command.status in ACTIVE_STATUSES
            and command.id not in self._tasks
        ):
            await self._close_untracked(db, _LOST)
            await db.refresh(command)
        return command

    async def find(
        self, db: AsyncSession, user_id: uuid.UUID, idempotency_key: str
    ) -> Command | None:
        command_id = await db.scalar(
            select(Command.id).where(
                Command.user_id == user_id, Command.idempotency_key == idempotency_key
            )
        )
        return None if command_id is None else await self.read(db, command_id)

    async def wait(self, command_id: uuid.UUID, seconds: float) -> Command | None:
        """Attend l'issue d'une commande, au plus `seconds` secondes, puis la relit."""
        task = self._tasks.get(command_id)
        if task is not None:
            await asyncio.wait([task], timeout=seconds)
        async with self._sessions() as db:
            return await self.read(db, command_id)

    async def shutdown(self) -> None:
        tasks = [task for task in self._tasks.values() if task is not None]
        if tasks:
            # Laisse la commande en cours se conclure, plutôt que de perdre son issue.
            await asyncio.wait(tasks, timeout=self._grace_seconds)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _run(
        self,
        command_id: uuid.UUID,
        command: VehicleCommand,
        provider: VehicleProvider,
        source: CommandSource = CommandSource.APP,
    ) -> None:
        async def accepted() -> None:
            await self._update(
                command_id, status=CommandStatus.PROCESSING, accepted_at=self._clock()
            )

        async def finish(status: CommandStatus, error: ProviderError | None = None) -> None:
            await self._finish(command_id, command, status, error, source=source)

        sent_at = self._clock()
        try:
            await self._update(command_id, status=CommandStatus.SENT, sent_at=sent_at)
            replied = False
            try:
                reply = await provider.execute(command, accepted)
            except ProviderError as exc:
                if not exc.outcome_unknown:
                    await finish(CommandStatus.FAILED, exc)
                    return
            else:
                replied = True
                if reply.status is not None:
                    credible = await self._vehicles.record_status(reply.status)
                    if credible and matches_expectation(command, reply.status):
                        await finish(CommandStatus.CONFIRMED)
                        return
            status = await self._verify(command, provider, sent_at=sent_at, replied=replied)
            await finish(status)
        except Exception:
            logger.exception("command_crashed", extra={"command": command.type})
            try:
                await finish(CommandStatus.UNCONFIRMED)
            except Exception:
                # Base injoignable : la commande sera close à la prochaine lecture.
                logger.exception("command_outcome_not_saved", extra={"command": command.type})

    async def _verify(
        self,
        command: VehicleCommand,
        provider: VehicleProvider,
        *,
        sent_at: datetime,
        replied: bool,
    ) -> CommandStatus:
        """Relit l'état jusqu'à le voir changer.

        MG renvoie parfois un état ancien ou faux : il ne prouve rien sur la commande.
        """
        if command.type is CommandType.FIND_CAR:
            return CommandStatus.RECEIVED if replied else CommandStatus.UNCONFIRMED
        observable = False
        for delay in self._verify_delays:
            await asyncio.sleep(delay)
            try:
                status = await provider.read_live(user_initiated=True)
            except ProviderError:
                continue
            if not await self._vehicles.record_status(status):
                continue
            if status.captured_at < sent_at - _CLOCK_TOLERANCE:
                observable = True
                continue
            match = matches_expectation(command, status)
            if match:
                return CommandStatus.CONFIRMED
            observable = observable or match is not None
        if replied and not observable:
            return CommandStatus.RECEIVED
        return CommandStatus.UNCONFIRMED

    async def _finish(
        self,
        command_id: uuid.UUID,
        command: VehicleCommand,
        status: CommandStatus,
        error: ProviderError | None = None,
        *,
        source: CommandSource = CommandSource.APP,
    ) -> None:
        now = self._clock()
        detail = error.message if error else None
        if status is CommandStatus.UNCONFIRMED:
            detail = _UNCONFIRMED
        logger.info("command_finished", extra={"command": command.type, "status": status})
        async with self._sessions() as db:
            row = await db.get_one(Command, command_id)
            row.status = status
            row.error_code = error.code if error else None
            row.detail = detail
            row.finished_at = now
            if status in (CommandStatus.FAILED, CommandStatus.UNCONFIRMED):
                suffix = "refusé" if status is CommandStatus.FAILED else "non confirmé"
                await self._notifier.notify(
                    db,
                    vehicle_id=row.vehicle_id,
                    type=EventType.COMMAND_FAILED,
                    title=f"{_SOURCE_LABELS.get(source, _LABELS[command.type])} : {suffix}",
                    body=detail or "",
                    occurred_at=now,
                    url="/commandes",
                )
            await db.commit()

    async def _update(self, command_id: uuid.UUID, **values: object) -> None:
        async with self._sessions() as db:
            await db.execute(update(Command).where(Command.id == command_id).values(**values))
            await db.commit()


def check_available(command: VehicleCommand, vehicle: Vehicle) -> None:
    capability = next((c for c in vehicle.commands if c["type"] == command.type.value), None)
    if capability is None:
        raise CommandUnavailable
    modes = capability.get("modes")
    if modes is not None and command.params.mode not in modes:
        raise CommandUnavailable


def _check_params(command: VehicleCommand) -> None:
    """Refuse une commande incomplète plutôt que d'en deviner les réglages."""
    params = command.params
    required = {
        CommandType.CLIMATE_START: isinstance(params.mode, ClimateMode),
        CommandType.SEAT_HEAT: params.left is not None and params.right is not None,
        CommandType.FIND_CAR: params.horn is not None,
    }
    if not required.get(command.type, True):
        raise AppError("La commande est incomplète.", code="invalid_input")
