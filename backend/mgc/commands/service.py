"""Cycle de vie des commandes à distance.

Une commande n'est « confirmée » que si l'état relu sur la voiture correspond à la demande.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.commands.models import ACTIVE_STATUSES, Command, CommandStatus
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

_LABELS = {
    CommandType.LOCK: "Verrouillage",
    CommandType.UNLOCK: "Déverrouillage",
    CommandType.CLIMATE_START: "Climatisation",
    CommandType.CLIMATE_STOP: "Arrêt de la climatisation",
    CommandType.SEAT_HEAT: "Sièges chauffants",
    CommandType.REAR_WINDOW_HEAT: "Dégivrage arrière",
    CommandType.FIND_CAR: "Appel de la voiture",
}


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
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._sessions = sessions
        self._vehicles = vehicles
        self._notifier = notifier
        self._verify_delays = verify_delays
        self._clock = clock
        self._submit_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()

    async def recover(self) -> None:
        """Au démarrage, clôt les commandes interrompues : leur effet est inconnu."""
        async with self._sessions() as db:
            await db.execute(
                update(Command)
                .where(Command.status.in_(ACTIVE_STATUSES))
                .values(
                    status=CommandStatus.UNCONFIRMED,
                    error_code="interrupted",
                    detail=_INTERRUPTED,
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
            if existing is not None:
                return existing
            vehicle = await self._vehicles.require_vehicle(db)
            if command.type.value not in {c["type"] for c in vehicle.commands}:
                raise CommandUnavailable
            if await self.active(db, vehicle) is not None:
                raise Conflict("Une commande est déjà en cours.", code="command_in_progress")
            row = Command(
                vehicle_id=vehicle.id,
                user_id=user_id,
                idempotency_key=idempotency_key,
                type=command.type,
                params=command.params.model_dump(mode="json", exclude_none=True),
            )
            db.add(row)
            await db.commit()

        task = asyncio.create_task(self._run(row.id, command, provider))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return row

    async def active(self, db: AsyncSession, vehicle: Vehicle) -> Command | None:
        return await db.scalar(
            select(Command)
            .where(Command.vehicle_id == vehicle.id, Command.status.in_(ACTIVE_STATUSES))
            .order_by(Command.created_at.desc())
            .limit(1)
        )

    async def confirmed_types(self, db: AsyncSession, vehicle: Vehicle) -> dict[str, datetime]:
        """Commandes déjà confirmées sur cette voiture, avec la dernière date."""
        rows = await db.execute(
            select(Command.type, func.max(Command.finished_at))
            .where(Command.vehicle_id == vehicle.id, Command.status == CommandStatus.CONFIRMED)
            .group_by(Command.type)
        )
        return {type_: at for type_, at in rows if at is not None}

    async def shutdown(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _run(
        self, command_id: uuid.UUID, command: VehicleCommand, provider: VehicleProvider
    ) -> None:
        async def accepted() -> None:
            await self._update(
                command_id, status=CommandStatus.PROCESSING, accepted_at=self._clock()
            )

        sent_at = self._clock()
        try:
            await self._update(command_id, status=CommandStatus.SENT, sent_at=sent_at)
            replied = False
            try:
                reply = await provider.execute(command, accepted)
            except ProviderError as exc:
                if not exc.outcome_unknown:
                    await self._finish(command_id, command, CommandStatus.FAILED, exc)
                    return
            else:
                replied = True
                if reply.status is not None:
                    await self._vehicles.record_status(reply.status)
                    if matches_expectation(command, reply.status):
                        await self._finish(command_id, command, CommandStatus.CONFIRMED)
                        return
            status = await self._verify(command, provider, sent_at=sent_at, replied=replied)
            await self._finish(command_id, command, status)
        except Exception:
            logger.exception("command_crashed", extra={"command": command.type})
            await self._finish(command_id, command, CommandStatus.UNCONFIRMED)

    async def _verify(
        self,
        command: VehicleCommand,
        provider: VehicleProvider,
        *,
        sent_at: datetime,
        replied: bool,
    ) -> CommandStatus:
        """Relit l'état jusqu'à le voir changer.

        MG renvoie parfois un état ancien : il ne prouve rien sur une commande plus récente.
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
            await self._vehicles.record_status(status)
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
                    title=f"{_LABELS[command.type]} : {suffix}",
                    body=detail or "",
                    occurred_at=now,
                    url="/commandes",
                )
            await db.commit()

    async def _update(self, command_id: uuid.UUID, **values: object) -> None:
        async with self._sessions() as db:
            await db.execute(update(Command).where(Command.id == command_id).values(**values))
            await db.commit()


def _check_params(command: VehicleCommand) -> None:
    """Refuse une commande incomplète plutôt que d'en deviner les réglages."""
    params = command.params
    required = {
        CommandType.CLIMATE_START: isinstance(params.mode, ClimateMode),
        CommandType.SEAT_HEAT: params.left is not None and params.right is not None,
        CommandType.REAR_WINDOW_HEAT: params.on is not None,
        CommandType.FIND_CAR: params.horn is not None,
    }
    if not required.get(command.type, True):
        raise AppError("La commande est incomplète.", code="invalid_input")
