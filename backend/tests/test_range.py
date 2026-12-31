"""À l'arrivée, le cache de MG donne parfois encore l'autonomie du départ."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import httpx

from mgc.core.config import Settings
from mgc.shortcuts.service import describe_status
from tests.conftest import running_app
from tests.test_api import send
from tests.test_false_readings import Car
from tests.test_position import car, client

__all__ = ["car", "client"]


async def autonomy(car: Car) -> tuple[float, bool]:
    vehicle = (await car.client.get("/api/vehicle")).json()["vehicle"]
    return vehicle["values"]["fuel_range_km"], vehicle["range_outdated"]


async def test_range_of_the_departure_is_reported(car: Car) -> None:
    """Le 20 décembre 2026 à 17:20 : 399 km affichés après 37 km, 340 à la lecture directe."""
    await car.poll(10, mileage=21_700, fuelRange=3990)
    assert await autonomy(car) == (399, False)
    await car.poll(60, mileage=22_070, fuelRange=3990)
    assert await autonomy(car) == (399, True)
    for minute in (75, 90):
        await car.poll(minute, captured=60, mileage=22_070, fuelRange=3990)
        assert await autonomy(car) == (399, True)
    await car.read_live(121, mileage=22_070, fuelRange=3400)
    assert await autonomy(car) == (340, False)

    # Toujours garée, le cache revient à l'ancienne valeur : la lecture directe reste affichée.
    await car.poll(140, mileage=22_070, fuelRange=3990)
    assert await autonomy(car) == (340, False)
    await car.poll(200, mileage=22_170, fuelRange=3280)
    assert await autonomy(car) == (328, False)


async def test_short_trips_may_keep_the_same_range(car: Car) -> None:
    """Sous 5 km, l'autonomie peut vraiment ne pas changer. Les petits trajets s'ajoutent."""
    await car.poll(10, mileage=21_700, fuelRange=3990)
    await car.poll(60, mileage=21_730, fuelRange=3990)
    assert await autonomy(car) == (399, False)
    await car.poll(120, mileage=21_760, fuelRange=3990)
    assert await autonomy(car) == (399, True)


async def test_direct_reading_confirms_the_same_range(car: Car) -> None:
    await car.poll(10, mileage=21_700, fuelRange=3990)
    await car.poll(60, mileage=22_070, fuelRange=3990)
    await car.read_live(70, mileage=22_070, fuelRange=3990)
    assert await autonomy(car) == (399, False)


async def test_demo_range_is_current(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        response: httpx.Response = await client.get("/api/vehicle")
        assert response.json()["vehicle"]["range_outdated"] is False


async def test_siri_says_so_too() -> None:
    now = datetime(2026, 12, 20, 16, 30, tzinfo=UTC)
    values = {"fuel_pct": 40, "fuel_range_km": 399.0}
    spoken = describe_status(values, now, now, ZoneInfo("Europe/Paris"), range_outdated=True)
    assert spoken.startswith(
        "Carburant : 40 %, environ 399 km d'autonomie avant le dernier trajet."
    )
