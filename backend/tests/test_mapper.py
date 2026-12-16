from __future__ import annotations

import time
from dataclasses import fields
from datetime import UTC, datetime, timedelta

import pytest
from saic_ismart_client_ng.api.schema import GpsPosition
from saic_ismart_client_ng.api.vehicle import BasicVehicleStatus, VehicleModelConfiguration, VinInfo

from mgc.providers.base import EmptyStatus
from mgc.providers.saic.mapper import SensorMap, model_config, to_identity, to_status
from mgc.vehicle.domain import Climate, CommandType, Evidence, ReadSource, VehicleStatus
from tests.fake_gateway import MG3_CONFIG, MG3_STATUS, VIN

NOW = datetime.now(tz=UTC)


def vin_info(config: dict[str, str] | None = None, series: str = "ZP22 EU") -> VinInfo:
    return VinInfo(
        vin=VIN,
        modelName="MG3",
        modelYear="2026",
        series=series,
        vehicleModelConfiguration=[
            VehicleModelConfiguration(itemCode=k, itemName=k, itemValue=v)
            for k, v in (MG3_CONFIG if config is None else config).items()
        ],
    )


def convert(gps: GpsPosition | None = None, at: int | None = None, **changes: int) -> VehicleStatus:
    known = {f.name for f in fields(BasicVehicleStatus)}
    raw = {k: v for k, v in {**MG3_STATUS, **changes}.items() if k in known}
    return to_status(
        BasicVehicleStatus(**raw),
        gps,
        int(time.time()) if at is None else at,
        source=ReadSource.LIVE,
        sensors=SensorMap.from_config(model_config(vin_info())),
        now=NOW,
    )


def gps(latitude: int, longitude: int, status: int | None = 2) -> GpsPosition:
    return GpsPosition(
        gpsStatus=status,
        timeStamp=int(time.time()),
        wayPoint=GpsPosition.WayPoint(
            position=GpsPosition.WayPoint.Position(latitude=latitude, longitude=longitude)
        ),
    )


def test_real_mg3_reading_is_converted() -> None:
    status = convert()
    assert status.odometer_km == 2167.0
    assert status.fuel_pct == 76
    assert status.fuel_range_km == 643.0
    assert status.locked is True
    assert status.aux_battery_v == 12.4
    assert status.interior_temp_c == 26
    assert status.journey_km == 17.0
    assert status.climate is Climate.OFF
    assert status.tyre_front_left_bar == 2.8


def test_tyre_unit_can_be_corrected() -> None:
    psi = SensorMap.from_config({}, tyre_bar_per_unit=0.0345)
    status = to_status(
        BasicVehicleStatus(mileage=100, frontLeftTyrePressure=70),
        None,
        int(time.time()),
        source=ReadSource.LIVE,
        sensors=psi,
        now=NOW,
    )
    assert status.tyre_front_left_bar == pytest.approx(2.41, abs=0.01)


def test_missing_sensors_stay_unknown() -> None:
    """La MG3 n'a ni capteur de capot, ni sonde extérieure, ni état des vitres passagers."""
    status = convert()
    assert status.bonnet is None
    assert status.exterior_temp_c is None
    assert status.window_driver is False
    assert status.window_passenger is None
    assert status.window_rear_left is None


@pytest.mark.parametrize("field", ["interiorTemperature", "fuelRange", "lockStatus", "driverDoor"])
def test_sentinel_is_never_shown_as_a_value(field: str) -> None:
    names = {
        "interiorTemperature": "interior_temp_c",
        "fuelRange": "fuel_range_km",
        "lockStatus": "locked",
        "driverDoor": "door_driver",
    }
    assert getattr(convert(**{field: -128}), names[field]) is None


@pytest.mark.parametrize("mileage", [0, -128])
def test_generic_reply_is_rejected(mileage: int) -> None:
    with pytest.raises(EmptyStatus):
        convert(mileage=mileage)


@pytest.mark.parametrize("timestamp", [0, 2147483647, int(time.time()) + 86400])
def test_impossible_date_is_rejected(timestamp: int) -> None:
    with pytest.raises(EmptyStatus):
        convert(at=timestamp)


@pytest.mark.parametrize("mileage", [65535, 16_777_215, 2**31 - 2])
def test_impossible_odometer_is_unknown(mileage: int) -> None:
    """Le reste du relevé, dont le verrouillage, garde sa valeur."""
    status = convert(mileage=mileage)
    assert status.odometer_km is None
    assert status.locked is True


def test_empty_gauge_is_unknown() -> None:
    assert convert(fuelLevelPrc=0).fuel_pct is None
    assert convert(fuelLevelPrc=1).fuel_pct == 1


def test_slight_clock_skew_is_tolerated() -> None:
    ahead = NOW + timedelta(minutes=2)
    assert convert(at=int(ahead.timestamp())).captured_at <= NOW


def test_position() -> None:
    status = convert(gps(44841200, -569500))
    assert (status.latitude, status.longitude) == (44.8412, -0.5695)


def test_cached_position_is_dated_by_the_reading() -> None:
    position = gps(44841200, -569500, status=None)
    position.timeStamp = None
    at = int(time.time()) - 3600
    assert convert(position, at=at).position_at == datetime.fromtimestamp(at, tz=UTC)


@pytest.mark.parametrize(
    "position", [gps(0, 0), gps(44841200, -569500, status=0), gps(144841200, -569500)]
)
def test_invalid_position_is_dropped(position: GpsPosition) -> None:
    assert convert(position).latitude is None


def test_identity() -> None:
    identity = to_identity(vin_info())
    assert identity.name == "MG3 Hybrid+"
    assert identity.model_year is None
    evidence = {c.type: c.evidence for c in identity.commands}
    assert evidence[CommandType.UNLOCK] is Evidence.REPORTED
    assert evidence[CommandType.CLIMATE_START] is Evidence.REPORTED
    assert evidence[CommandType.FIND_CAR] is Evidence.UNVERIFIED


def test_commands_follow_equipment() -> None:
    identity = to_identity(vin_info({**MG3_CONFIG, "HeatedSeat": "0", "T11": "0"}))
    types = {c.type for c in identity.commands}
    assert CommandType.SEAT_HEAT not in types
    assert CommandType.CLIMATE_START not in types
