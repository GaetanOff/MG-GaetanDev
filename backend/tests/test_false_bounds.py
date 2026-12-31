"""Un relevé faux vaut 64 ou 128 fois le vrai kilométrage : décodé, il borne un départ ou une
arrivée. Le reste du relevé est faux et ne sert à rien.
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.test_driving import bounds, car, client, clock, drive, expected, trips
from tests.test_false_readings import Car

__all__ = ["car", "client"]

JUNK = {"fuelLevelPrc": 3, "lockStatus": 0, "frontLeftTyrePressure": 15}


async def false(car: Car, minute: float, km: float, factor: int, **raw: Any) -> None:
    await car.poll(minute, mileage=round(km * 10 * factor), **JUNK | raw)


async def test_false_reading_gives_the_arrival(car: Car) -> None:
    """Le 24 décembre 2026 : 6 min au plus pour 2 km, pas 34."""
    await car.start(clock("12:53:06"))
    await drive(car, clock("12:53:06"), 2534)
    await false(car, clock("12:59:04"), 2536, 64)
    before = await car.shown()
    assert before[0] == 2534, "l'affichage ne change pas"
    await drive(car, clock("13:27:06"), 2536, engineStatus=0)
    (trip,) = await trips(car)
    assert bounds(car, trip) == expected(2534, 2536, "12:53:06", "12:59:04")
    assert await car.refuels() == []


async def test_false_readings_delay_the_departure(car: Car) -> None:
    """Le 28 décembre 2026 : toujours garée à 10:59, le trajet n'a pas pu durer 2 h 18."""
    await car.poll(clock("10:10:00"), mileage=25_340, fuelLevelPrc=40)
    await car.start(clock("10:34:44"))
    await false(car, clock("10:34:50"), 2534, 128)
    await false(car, clock("11:59:47"), 2534, 128)
    await drive(car, clock("12:52:44"), 2552, engineStatus=0)
    (trip,) = await trips(car)
    assert bounds(car, trip) == expected(2534, 2552, "11:59:47", "12:52:44")
    assert trip["start_unknown"] is False


async def test_start_reported_after_the_false_reading_is_preferred(car: Car) -> None:
    await car.poll(10, mileage=25_340)
    await car.start(20)
    await false(car, 60, 2534, 64)
    await car.start(75)
    await drive(car, 100, 2552, engineStatus=0)
    (trip,) = await trips(car)
    assert bounds(car, trip) == (2534, 2552, 75, 100)


async def test_false_reading_at_the_start_changes_nothing(car: Car) -> None:
    """MG décale souvent le relevé du démarrage : le message donne déjà l'heure du départ."""
    await car.poll(10, mileage=25_340)
    await car.start(20)
    await false(car, 20 + 3 / 60, 2534, 64)
    await drive(car, 45, 2552, engineStatus=0)
    (trip,) = await trips(car)
    assert bounds(car, trip) == (2534, 2552, 20, 45)


async def test_unknown_departure_stays_unknown(car: Car) -> None:
    """La voiture était encore garée, mais rien ne dit quand elle est partie."""
    await car.poll(10, mileage=25_340)
    await false(car, 60, 2534, 64)
    await drive(car, 100, 2552, engineStatus=0)
    (trip,) = await trips(car)
    assert bounds(car, trip) == (2534, 2552, 60, 100)
    assert trip["start_unknown"] is True


@pytest.mark.parametrize(
    ("minute", "km", "factor"),
    [
        (30, 2540, 64),  # en route : ni le départ, ni l'arrivée
        (30, 2552, 100),  # ni 64, ni 128 fois
        (30, 2300, 64),  # compteur d'avant
        (21, 2552, 64),  # 18 km en une minute
        (44, 2534, 128),  # encore garée une minute avant l'arrivée, 18 km plus loin
    ],
)
async def test_other_false_readings_bound_nothing(
    car: Car, minute: float, km: float, factor: int
) -> None:
    await car.start(20)
    await drive(car, 20, 2534)
    await false(car, minute, km, factor)
    await drive(car, 45, 2552, engineStatus=0)
    (trip,) = await trips(car)
    assert bounds(car, trip) == (2534, 2552, 20, 45)


async def test_repeated_false_reading_is_kept_once(car: Car) -> None:
    before = await car.snapshots()
    for minute in (20, 35, 50):
        await car.poll(minute, captured=20, mileage=25_340 * 64, **JUNK)
    assert await car.snapshots() == before + 1


async def test_kept_false_reading_stays_invisible(car: Car) -> None:
    shown = await car.shown()
    for minute in (20, 100, 170, 240):
        await false(car, minute, 2534, 64)
        # Même espacés et concordants, ils ne deviennent pas la référence : ils la confirment.
        assert await car.shown() == shown
    await car.poll(250, mileage=25_340, fuelLevelPrc=40)
    stats = (await car.client.get("/api/stats")).json()
    assert {point["km"] for point in stats["odometer"]} == {2534}
    assert (await car.refuels(), await trips(car)) == ([], [])
