"""Raccourcis Siri : clés, actions permises, et phrases que Siri lit à voix haute."""

from __future__ import annotations

import secrets
from datetime import datetime
from enum import StrEnum
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.commands.models import Command, CommandStatus
from mgc.core.crypto import sha256_hex
from mgc.shortcuts.models import ShortcutKey
from mgc.vehicle.domain import ClimateMode, CommandParams, CommandType, VehicleCommand

TOKEN_PREFIX = "mgc_"  # noqa: S105 (préfixe public, pas un secret)
MAX_TOKEN_LENGTH = 100


class ShortcutAction(StrEnum):
    READ = "read"
    LOCK = "lock"
    CLIMATE = "climate"
    FIND_CAR = "find_car"
    UNLOCK = "unlock"


def _climate(mode: ClimateMode) -> VehicleCommand:
    return VehicleCommand(type=CommandType.CLIMATE_START, params=CommandParams(mode=mode))


# Nom dans l'adresse, action exigée, commande envoyée.
COMMANDS: dict[str, tuple[ShortcutAction, VehicleCommand]] = {
    "lock": (ShortcutAction.LOCK, VehicleCommand(type=CommandType.LOCK)),
    "unlock": (ShortcutAction.UNLOCK, VehicleCommand(type=CommandType.UNLOCK)),
    "heat": (ShortcutAction.CLIMATE, _climate(ClimateMode.HEAT)),
    "cool": (ShortcutAction.CLIMATE, _climate(ClimateMode.COOL)),
    "fan": (ShortcutAction.CLIMATE, _climate(ClimateMode.FAN)),
    "climate-stop": (ShortcutAction.CLIMATE, VehicleCommand(type=CommandType.CLIMATE_STOP)),
    "lights": (
        ShortcutAction.FIND_CAR,
        VehicleCommand(type=CommandType.FIND_CAR, params=CommandParams(horn=False)),
    ),
    "horn": (
        ShortcutAction.FIND_CAR,
        VehicleCommand(type=CommandType.FIND_CAR, params=CommandParams(horn=True)),
    ),
}


def new_token() -> str:
    """256 bits aléatoires. Le préfixe la fait reconnaître, par vous comme par un scanner."""
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


async def find_key(db: AsyncSession, token: str) -> ShortcutKey | None:
    if not token.startswith(TOKEN_PREFIX) or len(token) > MAX_TOKEN_LENGTH:
        return None
    return await db.scalar(select(ShortcutKey).where(ShortcutKey.token_hash == sha256_hex(token)))


_MONTHS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)


def _when(at: datetime, now: datetime, tz: ZoneInfo) -> str:
    minutes = int((now - at).total_seconds() // 60)
    if minutes < 1:
        return "à l'instant"
    if minutes < 60:
        return f"il y a {minutes} minute{'s' if minutes > 1 else ''}"
    local, today = at.astimezone(tz), now.astimezone(tz)
    if local.date() == today.date():
        return f"à {local.hour} h {local:%M}"
    return f"le {local.day} {_MONTHS[local.month - 1]}"


_DOORS = ("door_driver", "door_passenger", "door_rear_left", "door_rear_right", "boot")


def describe_status(
    values: dict[str, Any],
    captured_at: datetime | None,
    now: datetime,
    tz: ZoneInfo,
    *,
    range_outdated: bool = False,
) -> str:
    """Ce que Siri dit de la voiture. Une valeur inconnue est tue, jamais devinée."""
    if captured_at is None:
        return "La voiture n'a encore rien transmis."
    parts = []
    locked = values.get("locked")
    if locked is not None:
        parts.append(f"La voiture {'est' if locked else "n'est pas"} verrouillée.")
    if any(values.get(door) for door in _DOORS):
        parts.append("Une portière ou le coffre est ouvert.")
    fuel, autonomy = values.get("fuel_pct"), values.get("fuel_range_km")
    when = " avant le dernier trajet" if range_outdated else ""
    if fuel is not None and autonomy is not None:
        parts.append(f"Carburant : {fuel} %, environ {round(autonomy)} km d'autonomie{when}.")
    elif fuel is not None:
        parts.append(f"Carburant : {fuel} %.")
    elif autonomy is not None:
        parts.append(f"Environ {round(autonomy)} km d'autonomie{when}.")
    climate = values.get("climate")
    if climate == "fan":
        parts.append("La ventilation tourne.")
    elif climate in ("on", "defrost"):
        parts.append("La climatisation tourne.")
    parts.append(f"Relevé {_when(captured_at, now, tz)}.")
    return " ".join(parts)


def maps_url(latitude: float, longitude: float, name: str) -> str:
    """Ouvre Plans sur la dernière position connue."""
    return f"https://maps.apple.com/?ll={latitude:.6f},{longitude:.6f}&q={quote(name)}"


_DONE: dict[str, str] = {
    CommandType.LOCK: "La voiture est verrouillée.",
    CommandType.UNLOCK: "La voiture est déverrouillée.",
    CommandType.CLIMATE_STOP: "La climatisation est arrêtée.",
    CommandType.FIND_CAR: "La voiture a reçu l'appel.",
}
_CLIMATE_DONE: dict[str, str] = {
    ClimateMode.HEAT: "Le chauffage est lancé.",
    ClimateMode.COOL: "La climatisation est lancée.",
    ClimateMode.FAN: "La ventilation est lancée.",
}


def describe_outcome(command: Command | None) -> str:
    """Ne dit « fait » que si la voiture l'a confirmé."""
    if command is None:
        return "Le suivi de la commande a été perdu. Vérifiez l'état de la voiture."
    match command.status:
        case CommandStatus.CONFIRMED:
            if command.type == CommandType.CLIMATE_START:
                mode = str(command.params.get("mode"))
                return _CLIMATE_DONE.get(mode, "La climatisation est lancée.")
            return _DONE.get(command.type, "C'est fait.")
        case CommandStatus.RECEIVED:
            return "La voiture a reçu la commande."
        case CommandStatus.FAILED:
            return f"Refusé. {command.detail or ''}".strip()
        case CommandStatus.UNCONFIRMED:
            return "La voiture n'a pas confirmé. Vérifiez son état dans l'application."
        case _:
            return "Commande envoyée. La voiture n'a pas encore répondu."
