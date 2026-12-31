"""Raccourcis Siri.

`/api/settings/shortcuts` gère les clés depuis l'application. `/api/shortcuts` est appelé par l'app
Raccourcis d'iOS, avec la clé dans l'en-tête `Authorization`. Ces routes-là ignorent le cookie de
session et répondent en texte, que Siri lit tel quel.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import delete, func, select

from mgc.auth.deps import CurrentUser, client_ip, require_user
from mgc.auth.models import User
from mgc.auth.service import check_password
from mgc.commands.models import CommandSource
from mgc.core.crypto import sha256_hex
from mgc.core.db import Db, utcnow
from mgc.core.errors import Conflict, Forbidden, NotFound, Unauthorized
from mgc.core.text import CleanSecret, CleanText
from mgc.services import AppServices
from mgc.shortcuts.models import ShortcutKey
from mgc.shortcuts.service import (
    COMMANDS,
    ShortcutAction,
    describe_outcome,
    describe_status,
    find_key,
    maps_url,
    new_token,
)
from mgc.vehicle.domain import CommandType
from mgc.vehicle.state import current_values, is_range_outdated

MAX_KEYS = 10
# Une commande complète, vérification comprise, tient dans ce délai. L'app Raccourcis attend une
# minute avant d'abandonner.
_COMMAND_WAIT_SECONDS = 40
_TOUCH_INTERVAL = timedelta(minutes=1)

manage_router = APIRouter(
    prefix="/api/settings/shortcuts", tags=["raccourcis"], dependencies=[Depends(require_user)]
)
router = APIRouter(
    prefix="/api/shortcuts", tags=["raccourcis"], default_response_class=PlainTextResponse
)


# Gestion des clés


class ShortcutKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[CleanText, Field(min_length=1, max_length=40)]
    actions: Annotated[list[ShortcutAction], Field(min_length=1, max_length=5)]
    password: Annotated[CleanSecret, Field(min_length=1, max_length=256)]

    @field_validator("actions")
    @classmethod
    def _distinct(cls, actions: list[ShortcutAction]) -> list[ShortcutAction]:
        return sorted(set(actions), key=list(ShortcutAction).index)


class ShortcutKeyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    actions: list[str]
    created_at: datetime
    last_used_at: datetime | None


class CreatedKeyOut(BaseModel):
    """La clé n'est montrée qu'une fois : le serveur n'en garde que l'empreinte."""

    key: ShortcutKeyOut
    token: str


@manage_router.get("")
async def list_keys(user: CurrentUser, db: Db) -> list[ShortcutKeyOut]:
    keys = await db.scalars(
        select(ShortcutKey).where(ShortcutKey.user_id == user.id).order_by(ShortcutKey.created_at)
    )
    return [ShortcutKeyOut.model_validate(key) for key in keys]


@manage_router.post("", status_code=status.HTTP_201_CREATED)
async def create_key(
    body: ShortcutKeyIn, user: CurrentUser, services: AppServices, db: Db
) -> CreatedKeyOut:
    """Le mot de passe est redemandé : la clé commande la voiture sans autre session."""
    services.login_limiter_account.check(f"password:{user.id}")
    await check_password(user, body.password.get_secret_value())
    services.login_limiter_account.reset(f"password:{user.id}")
    count = await db.scalar(select(func.count()).where(ShortcutKey.user_id == user.id))
    if (count or 0) >= MAX_KEYS:
        raise Conflict(f"{MAX_KEYS} clés au plus.", code="too_many_keys")
    token = new_token()
    key = ShortcutKey(
        user_id=user.id,
        name=body.name.strip(),
        token_hash=sha256_hex(token),
        actions=[action.value for action in body.actions],
    )
    db.add(key)
    await db.commit()
    return CreatedKeyOut(key=ShortcutKeyOut.model_validate(key), token=token)


@manage_router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_key(key_id: uuid.UUID, user: CurrentUser, db: Db) -> None:
    await db.execute(
        delete(ShortcutKey).where(ShortcutKey.id == key_id, ShortcutKey.user_id == user.id)
    )
    await db.commit()


# Appels de l'app Raccourcis


class UnknownKey(Unauthorized):
    message = "Clé inconnue ou retirée. Créez-en une dans les réglages de MG Companion."


class ActionNotAllowed(Forbidden):
    code = "action_not_allowed"
    message = "Cette clé ne permet pas cette action."


class UnlockNeedsPassword(Forbidden):
    code = "password_required"
    message = "Le déverrouillage demande votre mot de passe : utilisez l'application."


async def _authenticate(
    request: Request, services: AppServices, db: Db
) -> tuple[ShortcutKey, User]:
    """Clé seule : un cookie de session ne suffit pas ici, et n'est même pas lu."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    key = await find_key(db, token.strip()) if scheme.lower() == "bearer" else None
    user = await db.get(User, key.user_id) if key is not None else None
    if key is None or user is None:
        # Deviner une clé de 256 bits est vain ; ce plafond évite seulement d'occuper la base.
        services.shortcut_failures.check(client_ip(request))
        raise UnknownKey
    services.shortcut_limiter.check(str(key.id))
    now = utcnow()
    if key.last_used_at is None or now - key.last_used_at > _TOUCH_INTERVAL:
        key.last_used_at = now
        await db.commit()
    return key, user


ShortcutAuth = Annotated[tuple[ShortcutKey, User], Depends(_authenticate)]


def _require(key: ShortcutKey, action: ShortcutAction) -> None:
    if action.value not in key.actions:
        raise ActionNotAllowed


@router.get("/status")
async def read_status(auth: ShortcutAuth, services: AppServices, db: Db) -> str:
    """État lu à voix haute : verrouillage, carburant, autonomie, fraîcheur du relevé."""
    _require(auth[0], ShortcutAction.READ)
    vehicle = await services.vehicles.require_vehicle(db)
    now = utcnow()
    return describe_status(
        current_values(vehicle, now),
        vehicle.captured_at,
        now,
        services.settings.tz,
        range_outdated=is_range_outdated(vehicle),
    )


@router.get("/location")
async def read_location(auth: ShortcutAuth, services: AppServices, db: Db) -> str:
    """Adresse Plans de la dernière position connue, à ouvrir avec « Ouvrir les URL »."""
    _require(auth[0], ShortcutAction.READ)
    vehicle = await services.vehicles.require_vehicle(db)
    values = current_values(vehicle, utcnow())
    latitude, longitude = values.get("latitude"), values.get("longitude")
    if latitude is None or longitude is None:
        raise NotFound("Position de la voiture inconnue.")
    return maps_url(latitude, longitude, vehicle.name)


@router.post("/commands/{name}")
async def run_command(name: str, auth: ShortcutAuth, services: AppServices, db: Db) -> str:
    """Envoie la commande et attend la réponse de la voiture, au plus 40 secondes."""
    key, user = auth
    entry = COMMANDS.get(name)
    if entry is None:
        raise NotFound("Commande inconnue.")
    action, command = entry
    _require(key, action)
    # Le déverrouillage protégé par mot de passe : aucune clé n'y échappe.
    if command.type is CommandType.UNLOCK and services.preferences.ask_password:
        raise UnlockNeedsPassword
    services.command_limiter.check(str(user.id))
    row = await services.commands.submit(
        db,
        user_id=user.id,
        command=command,
        # Le geste est explicite : vous avez lancé ce raccourci, et confié cette action à la clé.
        confirmed=True,
        idempotency_key=f"shortcut-{uuid.uuid4().hex}",
        source=CommandSource.SHORTCUT,
    )
    return describe_outcome(await services.commands.wait(row.id, _COMMAND_WAIT_SECONDS))
