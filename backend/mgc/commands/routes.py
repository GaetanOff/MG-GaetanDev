from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field

from mgc.auth.deps import CurrentAuth, CurrentUser, require_recent_password, require_user
from mgc.core.db import Db
from mgc.core.errors import NotFound
from mgc.services import AppServices
from mgc.vehicle.domain import CommandParams, CommandType, VehicleCommand

router = APIRouter(prefix="/api/commands", tags=["commandes"], dependencies=[Depends(require_user)])


Key = Annotated[str, Field(min_length=8, max_length=64, pattern=r"^[\w-]+$")]


class CommandIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: CommandType
    params: CommandParams = CommandParams()
    confirmed: bool = False
    idempotency_key: Key


class CommandOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: str
    params: dict[str, Any]
    source: str
    status: str
    error_code: str | None
    detail: str | None
    created_at: datetime
    sent_at: datetime | None
    accepted_at: datetime | None
    finished_at: datetime | None


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def submit_command(
    body: CommandIn, auth: CurrentAuth, services: AppServices, db: Db
) -> CommandOut:
    """Met la commande en file. Son issue se lit sur GET /api/commands/{id}."""
    user, session = auth
    asked = services.preferences.ask_password and body.type is CommandType.UNLOCK
    require_recent_password(session, enabled=asked)
    services.command_limiter.check(str(user.id))
    command = await services.commands.submit(
        db,
        user_id=user.id,
        command=VehicleCommand(type=body.type, params=body.params),
        confirmed=body.confirmed,
        idempotency_key=body.idempotency_key,
    )
    return CommandOut.model_validate(command)


@router.get("/by-key/{key}")
async def find_command(key: Key, user: CurrentUser, services: AppServices, db: Db) -> CommandOut:
    """Retrouve une commande dont la réponse s'est perdue. 404 : elle n'est jamais arrivée."""
    command = await services.commands.find(db, user.id, key)
    if command is None:
        raise NotFound
    return CommandOut.model_validate(command)


@router.get("/{command_id}")
async def read_command(command_id: uuid.UUID, services: AppServices, db: Db) -> CommandOut:
    command = await services.commands.read(db, command_id)
    if command is None:
        raise NotFound
    return CommandOut.model_validate(command)
