"""Conversion des réponses SAIC vers le modèle métier.

Les unités et valeurs sentinelles propres à la MG3 Hybrid+ sont regroupées ici. Leurs sources
sont citées dans docs/01-faisabilite-saic.md.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from zoneinfo import ZoneInfo

from saic_ismart_client_ng.api.message import MessageEntity
from saic_ismart_client_ng.api.schema import GpsPosition
from saic_ismart_client_ng.api.vehicle import BasicVehicleStatus, VinInfo
from saic_ismart_client_ng.api.vehicle.alarm import AlarmSwitch

from mgc.providers.base import EmptyStatus
from mgc.vehicle.domain import (
    MG3_CLIMATE_MODES,
    AlarmSwitches,
    Climate,
    CommandCapability,
    CommandType,
    Evidence,
    MessageKind,
    ReadSource,
    VehicleIdentity,
    VehicleMessage,
    VehicleStatus,
)

NOT_AVAILABLE = -128
_INVALID_TIMESTAMPS = frozenset({0, 2147483647})
_CLOCK_SKEW = timedelta(minutes=10)

# Compteur au maximum de ses 16 bits, et valeurs qu'aucune voiture n'atteint : la lecture est
# fausse, ou le champ saturé. Le kilométrage est alors inconnu.
_ODOMETER_SATURATED = 65535
_ODOMETER_MAX = 10_000_000

MG3_SERIES = "ZP22"

# Types d'alerte du protocole MG : 0 anomalie, 1 déplacement, 2 zone, 3 démarrage.
ALARM_FAULT = 0
ALARM_MOTION = 1
ALARM_START = 3
_MESSAGE_VEHICLE_START = "323"
_SERVER_TZ = ZoneInfo("Europe/Paris")

_CLIMATE = {0: Climate.OFF, 1: Climate.FAN, 2: Climate.ON, 5: Climate.DEFROST}


@dataclass(frozen=True)
class SensorMap:
    """Capteurs déclarés par `vehicleModelConfiguration`."""

    doors: tuple[bool, bool, bool, bool] = (True, True, True, True)
    windows: tuple[bool, bool, bool, bool] = (True, False, False, False)
    boot: bool = True
    bonnet: bool = False
    exterior_temp: bool = False
    seat_heat: bool = True
    tyre_bar_per_unit: float = 0.04

    @classmethod
    def from_config(
        cls, config: Mapping[str, str], *, tyre_bar_per_unit: float = 0.04
    ) -> SensorMap:
        default = cls()
        return cls(
            doors=_digits(config.get("DOOR"), default.doors),
            # Ordre supposé, celui de l'état : conducteur, passager, arrière gauche, arrière droit.
            windows=_digits(config.get("WINDOW"), default.windows),
            boot=_flag(config.get("BOOT"), default.boot),
            bonnet=_flag(config.get("BONNUT"), default.bonnet),
            exterior_temp=_flag(config.get("EXTEMP"), default.exterior_temp),
            seat_heat=_flag(config.get("HEATEDSEAT"), default.seat_heat),
            tyre_bar_per_unit=tyre_bar_per_unit,
        )


def _digits(
    value: str | None, default: tuple[bool, bool, bool, bool]
) -> tuple[bool, bool, bool, bool]:
    if value is None or len(value) != 4 or not value.isdigit():
        return default
    a, b, c, d = (digit != "0" for digit in value)
    return (a, b, c, d)


def _flag(value: str | None, default: bool) -> bool:
    return default if value is None or value == "" else value != "0"


def model_config(vin: VinInfo) -> dict[str, str]:
    return {
        str(item.itemCode).strip().upper(): str(item.itemValue).strip()
        for item in vin.vehicleModelConfiguration
        if item.itemCode is not None and item.itemValue is not None
    }


def to_identity(vin: VinInfo) -> VehicleIdentity:
    if not vin.vin:
        raise EmptyStatus("MG n'a pas renvoyé d'identifiant pour ce véhicule.")
    config = model_config(vin)
    series = (vin.series or "").strip()
    is_mg3 = series.upper().startswith(MG3_SERIES)
    commands = [
        CommandCapability(type=CommandType.LOCK, evidence=Evidence.REPORTED),
        CommandCapability(type=CommandType.UNLOCK, evidence=Evidence.REPORTED),
    ]
    if _flag(config.get("T11"), True):
        commands += [
            CommandCapability(
                type=CommandType.CLIMATE_START,
                evidence=Evidence.REPORTED if is_mg3 else Evidence.PARTIAL,
                modes=MG3_CLIMATE_MODES if is_mg3 else None,
            ),
            CommandCapability(type=CommandType.CLIMATE_STOP, evidence=Evidence.REPORTED),
        ]
    if SensorMap.from_config(config).seat_heat:
        commands.append(CommandCapability(type=CommandType.SEAT_HEAT, evidence=Evidence.REPORTED))
    commands += [
        CommandCapability(type=CommandType.REAR_WINDOW_HEAT, evidence=Evidence.UNVERIFIED),
        CommandCapability(type=CommandType.FIND_CAR, evidence=Evidence.UNVERIFIED),
    ]
    model = (vin.modelName or "").strip()
    name = "MG3 Hybrid+" if is_mg3 else model or "MG"
    return VehicleIdentity(
        vin=vin.vin,
        name=name,
        # MG renvoie 2023 pour les MG3 Hybrid+ connues, même récentes : rien n'est affiché.
        model_year=None if is_mg3 else (vin.modelYear or "").strip() or None,
        series=series or None,
        color=(vin.colorName or "").strip() or None,
        commands=tuple(commands),
    )


def to_status(
    basic: BasicVehicleStatus | None,
    gps: GpsPosition | None,
    status_time: int | None,
    *,
    source: ReadSource,
    sensors: SensorMap,
    now: datetime,
) -> VehicleStatus:
    """Normalise un relevé. Lève EmptyStatus si MG a renvoyé une réponse générique."""
    if basic is None:
        raise EmptyStatus
    captured_at = _timestamp(status_time, now)
    if captured_at is None or basic.mileage is None or basic.mileage < 1:
        raise EmptyStatus
    odometer = (
        _scaled(basic.mileage, 10, minimum=1, maximum=_ODOMETER_MAX)
        if basic.mileage != _ODOMETER_SATURATED
        else None
    )

    doors = (basic.driverDoor, basic.passengerDoor, basic.rearLeftDoor, basic.rearRightDoor)
    door = [_open(v) if s else None for v, s in zip(doors, sensors.doors, strict=True)]
    windows = (
        basic.driverWindow,
        basic.passengerWindow,
        basic.rearLeftWindow,
        basic.rearRightWindow,
    )
    window = [_open(v) if s else None for v, s in zip(windows, sensors.windows, strict=True)]
    latitude, longitude, position_at = _position(gps, now)
    if latitude is not None and position_at is None:
        # Le cache ne date pas la position : elle est celle du dernier contact avec la voiture.
        position_at = captured_at
    tyre = partial(_tyre, bar_per_unit=sensors.tyre_bar_per_unit)

    return VehicleStatus(
        captured_at=captured_at,
        source=source,
        locked=_open(basic.lockStatus),
        door_driver=door[0],
        door_passenger=door[1],
        door_rear_left=door[2],
        door_rear_right=door[3],
        boot=_open(basic.bootStatus) if sensors.boot else None,
        bonnet=_open(basic.bonnetStatus) if sensors.bonnet else None,
        window_driver=window[0],
        window_passenger=window[1],
        window_rear_left=window[2],
        window_rear_right=window[3],
        engine_running=None if basic.engineStatus is None else basic.engineStatus == 1,
        handbrake=None if basic.handBrake is None else basic.handBrake == 1,
        # 0 % accompagne surtout les lectures fausses : le dernier niveau connu est gardé.
        fuel_pct=_ranged(basic.fuelLevelPrc, 1, 100),
        fuel_range_km=_scaled(basic.fuelRange, 10, minimum=0, maximum=20000),
        odometer_km=odometer,
        journey_id=_ranged(basic.currentJourneyId, 1, 2**31),
        journey_km=_scaled(basic.currentJourneyDistance, 10, minimum=0),
        interior_temp_c=_temperature(basic.interiorTemperature),
        exterior_temp_c=_temperature(basic.exteriorTemperature) if sensors.exterior_temp else None,
        aux_battery_v=_scaled(basic.batteryVoltage, 10, minimum=50, maximum=200),
        tyre_front_left_bar=tyre(basic.frontLeftTyrePressure),
        tyre_front_right_bar=tyre(basic.frontRightTyrePressure),
        tyre_rear_left_bar=tyre(basic.rearLeftTyrePressure),
        tyre_rear_right_bar=tyre(basic.rearRightTyrePressure),
        climate=_CLIMATE.get(basic.remoteClimateStatus)
        if basic.remoteClimateStatus is not None
        else None,
        rear_window_heat=_open(basic.rmtHtdRrWndSt),
        seat_heat_left=_open(basic.frontLeftSeatHeatLevel) if sensors.seat_heat else None,
        seat_heat_right=_open(basic.frontRightSeatHeatLevel) if sensors.seat_heat else None,
        hybrid_battery_raw=_ranged(basic.extendedData1, 0, 100),
        latitude=latitude,
        longitude=longitude,
        position_at=position_at,
    )


def read_entry(raw: Any) -> MessageEntity | None:
    """Lit un message brut. MG envoie certains champs tantôt en nombre, tantôt en texte."""
    if not isinstance(raw, dict):
        return None

    def text(key: str) -> str | None:
        value = raw.get(key)
        return str(value) if isinstance(value, str | int) else None

    created = raw.get("createTime")
    return MessageEntity(
        messageId=text("messageId"),
        messageType=text("messageType"),
        messageTime=text("messageTime"),
        createTime=created if isinstance(created, int) else None,
        title=text("title"),
        vin=text("vin"),
    )


def to_message(message: MessageEntity, *, now: datetime) -> VehicleMessage | None:
    """Convertit un message MG. Renvoie None s'il n'a pas d'identifiant."""
    if message.messageId is None:
        return None
    sent_at = message.create_time_utc
    if sent_at is None and message.message_time_or_none is not None:
        # Les serveurs européens datent les messages en heure d'Europe centrale, sans le préciser.
        sent_at = _server_time(message.message_time_or_none, now)
    is_start = message.messageType == _MESSAGE_VEHICLE_START
    return VehicleMessage(
        id=str(message.messageId)[:64],
        kind=MessageKind.START if is_start else MessageKind.ALARM,
        title=(message.title or "Message sans titre").strip()[:200],
        sent_at=min(sent_at or now, now),
    )


def _server_time(naive: datetime, now: datetime) -> datetime:
    """Au passage à l'heure d'hiver, une heure existe deux fois : la plus récente déjà passée."""
    winter = naive.replace(tzinfo=_SERVER_TZ, fold=1).astimezone(UTC)
    if winter <= now + _CLOCK_SKEW:
        return winter
    return naive.replace(tzinfo=_SERVER_TZ, fold=0).astimezone(UTC)


def to_alarm_switches(switches: list[AlarmSwitch]) -> AlarmSwitches:
    enabled = {s.alarmType: bool(s.alarmSwitch) and bool(s.functionSwitch) for s in switches}
    return AlarmSwitches(
        start=enabled.get(ALARM_START),
        fault=enabled.get(ALARM_FAULT),
        motion=enabled.get(ALARM_MOTION),
    )


def _open(value: int | None) -> bool | None:
    return None if value is None or value < 0 else value > 0


def _ranged(value: int | None, minimum: int, maximum: int) -> int | None:
    return value if value is not None and minimum <= value <= maximum else None


def _scaled(
    value: int | None, divisor: int, *, minimum: int, maximum: int = 2**31 - 2
) -> float | None:
    return value / divisor if value is not None and minimum <= value <= maximum else None


def _temperature(value: int | None) -> int | None:
    # 87 est une autre valeur « absente », relevée par la passerelle MQTT.
    if value is None or value == 87 or not NOT_AVAILABLE < value < 127:
        return None
    return value


def _tyre(value: int | None, *, bar_per_unit: float) -> float | None:
    return round(value * bar_per_unit, 2) if value is not None and 0 < value <= 255 else None


def _timestamp(value: int | None, now: datetime) -> datetime | None:
    if value is None or value in _INVALID_TIMESTAMPS or value < 0:
        return None
    try:
        parsed = datetime.fromtimestamp(value, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None
    return None if parsed > now + _CLOCK_SKEW else min(parsed, now)


def _position(
    gps: GpsPosition | None, now: datetime
) -> tuple[float | None, float | None, datetime | None]:
    point = gps.wayPoint.position if gps and gps.wayPoint else None
    if gps is None or point is None or not point.latitude or not point.longitude:
        return None, None, None
    # Le cache n'indique pas la qualité du signal. Une lecture directe sans signal est ignorée.
    if gps.gpsStatus in (0, 1):
        return None, None, None
    latitude, longitude = point.latitude / 1_000_000, point.longitude / 1_000_000
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None, None, None
    return latitude, longitude, _timestamp(gps.timeStamp, now)
