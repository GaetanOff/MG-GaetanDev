"""La voiture roule : MG répète le relevé du départ, et signale les démarrages à part."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any

import httpx
import pytest

from mgc.core.config import Settings
from tests.conftest import running_app
from tests.fake_gateway import FakeGateway
from tests.test_api import connect_account, login_live, send, services_of
from tests.test_false_readings import Car

FAST, NORMAL = timedelta(minutes=5), timedelta(minutes=15)
UNLOCKED = "Voiture déverrouillée"
PARKED = {"mileage": 25_340, "fuelLevelPrc": 40}
PARKED_OPEN = PARKED | {"lockStatus": 0}
# Relevé capté au départ : moteur allumé, portes encore déverrouillées.
DEPARTURE = PARKED_OPEN | {"engineStatus": 1}


def clock(time: str) -> float:
    """Minute d'une heure du 30 décembre 2026. La voiture est reliée à 10 h UTC."""
    hours, minutes, seconds = (int(part) for part in time.split(":"))
    return (hours - 10) * 60 + minutes + seconds / 60


@pytest.fixture
async def client(live_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    settings = live_settings.model_copy(update={"saic_wake_hours": 0})
    async with running_app(settings) as client:
        await login_live(client, settings)
        yield client


@pytest.fixture
async def car(client: httpx.AsyncClient, gateway: FakeGateway) -> Car:
    gateway.status |= PARKED
    await connect_account(client)
    messages = services_of(client).messages
    # Le test choisit seul l'heure de chaque lecture.
    messages._on_start = lambda: None
    await messages.check()
    return Car(client, gateway)


async def drive(car: Car, minute: float, km: float, fuel: int = 40, **raw: Any) -> None:
    await car.poll(minute, mileage=round(km * 10), fuelLevelPrc=fuel, **{"engineStatus": 1} | raw)


async def trips(car: Car) -> list[dict[str, Any]]:
    """Trajets, du plus ancien au plus récent."""
    found: list[dict[str, Any]] = (await car.client.get("/api/trips")).json()
    return found[::-1]


def bounds(car: Car, trip: dict[str, Any]) -> tuple[float, float, float, float]:
    """(km de départ, km d'arrivée, minute de départ, minute d'arrivée)."""
    start, end = (
        round((datetime.fromisoformat(trip[key]) - car.at(0)).total_seconds() / 60, 4)
        for key in ("started_at", "ended_at")
    )
    return trip["start_odometer_km"], trip["end_odometer_km"], start, end


def expected(from_km: float, to_km: float, start: str, end: str) -> tuple[float, ...]:
    return from_km, to_km, round(clock(start), 4), round(clock(end), 4)


# Alerte de verrouillage


async def test_repeated_departure_reading_raises_no_alert(car: Car) -> None:
    """Deux heures de route : seul le relevé du départ est connu, déverrouillée."""
    for minute in range(10, 131, 5):
        await car.poll(minute, captured=10, **DEPARTURE)
    assert UNLOCKED not in await car.alerts()


async def test_car_left_open_raises_one_alert_after_the_delay(car: Car) -> None:
    """Le délai court depuis le relevé moteur éteint, pas depuis le départ."""
    for minute in range(10, 71, 5):
        await car.poll(minute, captured=10, **DEPARTURE)
    for minute in (72, 80, 86):
        await car.poll(minute, captured=72, **PARKED_OPEN)
        assert UNLOCKED not in await car.alerts()
    for minute in (87, 95, 200):
        await car.poll(minute, captured=72, **PARKED_OPEN)
        assert (await car.alerts()).count(UNLOCKED) == 1


async def test_start_after_the_lock_reading_raises_no_alert(car: Car) -> None:
    """MG signale le départ, mais répète encore le relevé d'avant."""
    await car.poll(10, **PARKED_OPEN)
    await car.start(12)
    for minute in range(15, 61, 5):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    assert UNLOCKED not in await car.alerts()


async def test_short_trip_restarts_the_delay(car: Car) -> None:
    """Un trajet entre deux lectures : le délai repart du relevé de l'arrivée."""
    await car.poll(10, **PARKED_OPEN)
    await car.start(12)
    await car.poll(22, **PARKED_OPEN)
    await car.poll(27, captured=22, **PARKED_OPEN)
    assert UNLOCKED not in await car.alerts()
    await car.poll(37, captured=22, **PARKED_OPEN)
    assert (await car.alerts()).count(UNLOCKED) == 1


async def test_second_stop_raises_its_own_alert(car: Car) -> None:
    await car.poll(10, **PARKED_OPEN)
    await car.poll(26, captured=10, **PARKED_OPEN)
    await car.start(30)
    await car.poll(50, **PARKED_OPEN)
    assert (await car.alerts()).count(UNLOCKED) == 1
    await car.poll(66, captured=50, **PARKED_OPEN)
    assert (await car.alerts()).count(UNLOCKED) == 2


# Rythme des lectures


async def test_pace_stays_fast_for_the_whole_drive(car: Car) -> None:
    assert await car.poll(5, **PARKED) == NORMAL
    assert await car.poll(10, **DEPARTURE) == FAST
    assert await car.poll(70, captured=10, **DEPARTURE) == FAST
    assert await car.poll(249, captured=10, **DEPARTURE) == FAST
    # Quatre heures sans rien de neuf : MG a sans doute manqué l'arrêt.
    assert await car.poll(251, captured=10, **DEPARTURE) == NORMAL
    assert await car.poll(255, **PARKED) == NORMAL


# Découpage des trajets


async def test_reported_restart_splits_the_trip(car: Car) -> None:
    """Le 30 décembre 2026 : un arrêt de quelques minutes, moteur jamais vu éteint."""
    await car.start(clock("13:56:43"))
    await drive(car, clock("13:56:43"), 2534, 40)
    await drive(car, clock("14:24:49"), 2540, 38)
    await car.start(clock("14:24:50"))
    await drive(car, clock("14:30:28"), 2540, 38)
    await car.start(clock("14:30:28"))
    await drive(car, clock("14:47:22"), 2544, 37, engineStatus=0)

    first, second = await trips(car)
    assert bounds(car, first) == expected(2534, 2540, "13:56:43", "14:24:49")
    assert bounds(car, second) == expected(2540, 2544, "14:30:28", "14:47:22")
    assert (first["fuel_start_pct"], first["fuel_end_pct"]) == (40, 38)
    assert (second["fuel_start_pct"], second["fuel_end_pct"]) == (38, 37)
    assert not first["in_progress"]
    assert not second["in_progress"]


@pytest.mark.parametrize("late", [0, 1 / 60])
async def test_restart_reading_first_completes_the_previous_trip(car: Car, late: float) -> None:
    """Le relevé du redémarrage arrive avant son message, parfois daté d'une seconde de plus."""
    await car.start(10)
    await drive(car, 10, 2534)
    await drive(car, 20, 2540)
    await drive(car, 30, 2543)
    await car.start(30 + late, received=32)
    assert [t["distance_km"] for t in await trips(car)] == [9], "rien à couper avant de repartir"

    await drive(car, 40, 2550, engineStatus=0)
    first, second = await trips(car)
    assert bounds(car, first) == (2534, 2543, 10, 30)
    assert bounds(car, second) == (2543, 2550, round(30 + late, 4), 40)


async def test_restart_known_before_its_reading(car: Car) -> None:
    """Le message arrive d'abord : son relevé termine quand même le trajet précédent."""
    await car.start(10)
    await drive(car, 10, 2534)
    await drive(car, 20, 2540)
    await car.start(30)
    await drive(car, 30, 2543)
    await drive(car, 40, 2550, engineStatus=0)
    assert [bounds(car, t) for t in await trips(car)] == [
        (2534, 2543, 10, 30),
        (2543, 2550, 30, 40),
    ]


async def test_restart_without_moving_changes_nothing(car: Car) -> None:
    await car.start(10)
    await drive(car, 10, 2534)
    await drive(car, 20, 2540)
    await car.start(25)
    await drive(car, 25, 2540)
    await drive(car, 30, 2540, engineStatus=0)
    (trip,) = await trips(car)
    assert bounds(car, trip) == (2534, 2540, 10, 20)
    assert not trip["in_progress"]


async def test_trip_without_restart_stays_whole(car: Car) -> None:
    await car.start(10)
    await drive(car, 10, 2534)
    for minute, km in ((12, 2535), (25, 2545), (45, 2560)):
        await drive(car, minute, km)
    await drive(car, 60, 2570, engineStatus=0)
    (trip,) = await trips(car)
    assert bounds(car, trip) == (2534, 2570, 10, 60)


async def test_restart_without_reading_does_not_split(car: Car) -> None:
    """Le kilométrage de l'arrêt est inconnu : couper en inventerait un."""
    await car.start(10)
    await drive(car, 10, 2534)
    await drive(car, 20, 2540)
    await car.start(30)
    await drive(car, 40, 2550, engineStatus=0)
    (trip,) = await trips(car)
    assert bounds(car, trip) == (2534, 2550, 10, 40)


async def test_refuel_belongs_to_the_trip_before_the_stop(car: Car) -> None:
    await car.start(10)
    await drive(car, 10, 2534, 24)
    await drive(car, 15, 2540, 22)
    await drive(car, 30, 2552, 100)
    await car.start(30)
    await drive(car, 40, 2558, 99, engineStatus=0)
    found = [(t["distance_km"], t["refuelled"]) for t in await trips(car)]
    assert found == [(18, True), (6, False)]


# Heure de départ


async def test_departure_is_unknown_without_a_reported_start(car: Car) -> None:
    """Le 21 décembre 2026 : 25 km en 3 minutes, car MG répétait le relevé d'avant le départ."""
    await car.poll(10, **PARKED)
    await car.poll(37, captured=10, **PARKED)
    await drive(car, 40, 2559)
    (trip,) = await trips(car)
    assert (trip["start_unknown"], trip["in_progress"]) == (True, True)
    assert bounds(car, trip) == (2534, 2559, 37, 40), "l'heure sert encore au tri"
    await drive(car, 45, 2560, engineStatus=0)
    (trip,) = await trips(car)
    assert (trip["start_unknown"], trip["in_progress"]) == (True, False)


async def test_departure_is_known_when_the_start_is_reported(car: Car) -> None:
    await car.poll(10, **PARKED)
    await car.start(18)
    await car.poll(37, captured=10, **PARKED)
    await drive(car, 40, 2559, engineStatus=0)
    (trip,) = await trips(car)
    assert trip["start_unknown"] is False
    assert bounds(car, trip) == (2534, 2559, 18, 40)


async def test_engine_seen_running_gives_the_departure(car: Car) -> None:
    await drive(car, 10, 2534)
    await drive(car, 40, 2559, engineStatus=0)
    (trip,) = await trips(car)
    assert trip["start_unknown"] is False
    assert bounds(car, trip) == (2534, 2559, 10, 40)


async def test_impossible_speed_looks_for_an_earlier_start(car: Car) -> None:
    """Le 30 décembre 2026 : 2 km en 17 secondes, démarrage signalé six minutes plus tôt."""
    await car.start(clock("10:04:49"))
    await drive(car, clock("10:10:23"), 2534)
    await drive(car, clock("10:10:40"), 2536, engineStatus=0)
    (trip,) = await trips(car)
    assert bounds(car, trip) == expected(2534, 2536, "10:04:49", "10:10:40")
    assert trip["start_unknown"] is False


async def test_impossible_speed_without_start_is_unknown(car: Car) -> None:
    await drive(car, clock("10:10:23"), 2534)
    await drive(car, clock("10:10:40"), 2536, engineStatus=0)
    (trip,) = await trips(car)
    assert trip["start_unknown"] is True


async def test_start_of_the_previous_trip_does_not_date_this_one(car: Car) -> None:
    await car.start(10)
    await drive(car, 10, 2534)
    await drive(car, 20, 2540, engineStatus=0)
    await drive(car, 60, 2540)
    await drive(car, 60.3, 2542, engineStatus=0)
    _, trip = await trips(car)
    assert trip["start_unknown"] is True


async def test_demo_departures_are_known(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        found = (await client.get("/api/trips?limit=100")).json()
        assert len(found) == 100
        assert not any(trip["start_unknown"] for trip in found)
