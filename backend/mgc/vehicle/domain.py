"""Modèle métier du véhicule, indépendant du fournisseur de données.

`None` signifie toujours « la voiture ne communique pas cette information », jamais « faux ».
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict


class ReadSource(StrEnum):
    LIVE = "live"
    CACHE = "cache"
    DEMO = "demo"


class Climate(StrEnum):
    OFF = "off"
    FAN = "fan"
    ON = "on"
    DEFROST = "defrost"


class VehicleStatus(BaseModel):
    """Relevé normalisé. `captured_at` est la date donnée par la voiture, pas celle de lecture."""

    model_config = ConfigDict(frozen=True)

    captured_at: datetime
    source: ReadSource

    locked: bool | None = None
    door_driver: bool | None = None
    door_passenger: bool | None = None
    door_rear_left: bool | None = None
    door_rear_right: bool | None = None
    boot: bool | None = None
    bonnet: bool | None = None
    window_driver: bool | None = None
    window_passenger: bool | None = None
    window_rear_left: bool | None = None
    window_rear_right: bool | None = None

    engine_running: bool | None = None
    handbrake: bool | None = None
    fuel_pct: int | None = None
    fuel_range_km: float | None = None
    odometer_km: float | None = None
    journey_id: int | None = None
    journey_km: float | None = None

    interior_temp_c: int | None = None
    exterior_temp_c: int | None = None
    aux_battery_v: float | None = None
    tyre_front_left_bar: float | None = None
    tyre_front_right_bar: float | None = None
    tyre_rear_left_bar: float | None = None
    tyre_rear_right_bar: float | None = None

    climate: Climate | None = None
    rear_window_heat: bool | None = None
    seat_heat_left: bool | None = None
    seat_heat_right: bool | None = None

    # extendedData1 : probablement la batterie hybride, jamais confirmé sur MG3 (docs/01).
    hybrid_battery_raw: int | None = None

    latitude: float | None = None
    longitude: float | None = None
    position_at: datetime | None = None

    def known_values(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True, exclude={"captured_at", "source"})


class CommandType(StrEnum):
    LOCK = "lock"
    UNLOCK = "unlock"
    CLIMATE_START = "climate_start"
    CLIMATE_STOP = "climate_stop"
    SEAT_HEAT = "seat_heat"
    REAR_WINDOW_HEAT = "rear_window_heat"
    FIND_CAR = "find_car"


# Commandes qui exposent la voiture ou peuvent démarrer un organe : confirmation exigée.
SENSITIVE_COMMANDS = frozenset(
    {CommandType.UNLOCK, CommandType.CLIMATE_START, CommandType.FIND_CAR}
)


class ClimateMode(StrEnum):
    FAN = "fan"
    COOL = "cool"
    HEAT = "heat"
    DEFROST = "defrost"


class CommandParams(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    mode: ClimateMode | None = None
    left: bool | None = None
    right: bool | None = None
    on: bool | None = None
    horn: bool | None = None


class VehicleCommand(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: CommandType
    params: CommandParams = CommandParams()


def matches_expectation(command: VehicleCommand, status: VehicleStatus) -> bool | None:
    """Dit si l'état relu correspond à la commande. None : l'effet n'est pas observable."""
    params = command.params
    match command.type:
        case CommandType.LOCK:
            return None if status.locked is None else status.locked
        case CommandType.UNLOCK:
            return None if status.locked is None else not status.locked
        case CommandType.CLIMATE_START:
            if status.climate is None:
                return None
            expected = {
                ClimateMode.FAN: Climate.FAN,
                ClimateMode.DEFROST: Climate.DEFROST,
            }.get(params.mode or ClimateMode.COOL, Climate.ON)
            return status.climate is expected
        case CommandType.CLIMATE_STOP:
            return None if status.climate is None else status.climate is Climate.OFF
        case CommandType.SEAT_HEAT:
            if status.seat_heat_left is None or status.seat_heat_right is None:
                return None
            return (status.seat_heat_left, status.seat_heat_right) == (
                bool(params.left),
                bool(params.right),
            )
        case CommandType.REAR_WINDOW_HEAT:
            if status.rear_window_heat is None:
                return None
            return status.rear_window_heat is bool(params.on)
        case CommandType.FIND_CAR:
            return None


class MessageKind(StrEnum):
    START = "start"
    ALARM = "alarm"


class VehicleMessage(BaseModel):
    """Message déposé par MG. `title` est le titre d'origine, en anglais."""

    model_config = ConfigDict(frozen=True)

    id: str
    kind: MessageKind
    title: str
    sent_at: datetime


class AlarmSwitches(BaseModel):
    """Alertes activées chez MG. None : la voiture ne propose pas ce type d'alerte."""

    model_config = ConfigDict(frozen=True)

    start: bool | None = None
    fault: bool | None = None
    motion: bool | None = None


class Evidence(StrEnum):
    """Niveau de preuve qu'une commande fonctionne sur MG3 Hybrid+."""

    REPORTED = "reported"
    PARTIAL = "partial"
    UNVERIFIED = "unverified"


# La MG3 Hybrid+ accepte le dégivrage avant mais ne l'exécute pas (docs/01).
MG3_CLIMATE_MODES = (ClimateMode.HEAT, ClimateMode.COOL, ClimateMode.FAN)


class CommandCapability(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: CommandType
    evidence: Evidence
    # Modes de climatisation proposés. None : tous.
    modes: tuple[ClimateMode, ...] | None = None


class VehicleIdentity(BaseModel):
    model_config = ConfigDict(frozen=True)

    vin: str
    name: str
    model_year: str | None = None
    series: str | None = None
    color: str | None = None
    commands: tuple[CommandCapability, ...] = ()
