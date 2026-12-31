"""Sans GPS à l'arrivée, le cache de MG recopie l'ancienne position. Elle ne doit pas passer
pour celle de l'arrivée.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

import httpx
import pytest

from mgc.core.config import Settings
from tests.conftest import running_app
from tests.fake_gateway import FakeGateway
from tests.test_api import connect_account, login_live, send
from tests.test_false_readings import Car

HOME = {"latitude": 44841200, "longitude": -569500, "altitude": 12}
SHOP = {"latitude": 44862500, "longitude": -550500, "altitude": 9}
WORK = {"latitude": 44825600, "longitude": -556200, "altitude": 7}


@pytest.fixture
async def client(live_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    settings = live_settings.model_copy(update={"saic_wake_hours": 0})
    async with running_app(settings) as client:
        await login_live(client, settings)
        yield client


@pytest.fixture
async def car(client: httpx.AsyncClient, gateway: FakeGateway) -> Car:
    gateway.position = HOME
    await connect_account(client)
    return Car(client, gateway)


async def position(car: Car) -> tuple[float, float, bool]:
    """(latitude, minute de la position, non confirmée)."""
    vehicle: dict[str, Any] = (await car.client.get("/api/vehicle")).json()["vehicle"]
    values = vehicle["values"]
    seconds = (datetime.fromisoformat(values["position_at"]) - car.at(0)).total_seconds()
    return values["latitude"], round(seconds / 60, 1), vehicle["position_unconfirmed"]


async def test_position_copied_at_arrival_keeps_its_date(car: Car, gateway: FakeGateway) -> None:
    """Le 19 décembre 2026 à 14:40 : 8,6 km d'erreur, datée de l'arrivée."""
    gateway.position = SHOP
    await car.poll(10, mileage=21_700)
    assert await position(car) == (44.8625, 10, False)

    await car.poll(60, mileage=21_780)
    assert await position(car) == (44.8625, 10, True)

    before = await car.snapshots()
    for minute in (65, 80, 95):
        await car.poll(minute, captured=60, mileage=21_780)
        assert await position(car) == (44.8625, 10, True)
    assert await car.snapshots() == before, "relire le même relevé n'ajoute rien"

    # Toujours garée, un relevé plus récent ne confirme rien.
    await car.poll(110, mileage=21_780, lockStatus=0)
    assert await position(car) == (44.8625, 10, True)

    gateway.position = WORK
    await car.poll(200, mileage=21_850)
    assert await position(car) == (44.8256, 200, False)


async def test_parked_car_keeps_a_confirmed_position(car: Car, gateway: FakeGateway) -> None:
    gateway.position = SHOP
    await car.poll(10, mileage=21_700)
    for minute in (25, 300):
        await car.poll(minute, mileage=21_700, lockStatus=minute % 2)
        assert await position(car) == (44.8625, 10, False)


async def test_direct_reading_without_gps_confirms_nothing(car: Car, gateway: FakeGateway) -> None:
    gateway.position = SHOP
    await car.poll(10, mileage=21_700)
    gateway.gps_signal = False
    await car.read_live(60, mileage=21_780)
    assert await position(car) == (44.8625, 10, True)


async def test_direct_reading_with_gps_confirms_the_same_place(
    car: Car, gateway: FakeGateway
) -> None:
    """Aller-retour : la position recopiée était juste, une mesure le prouve."""
    gateway.position = SHOP
    await car.poll(10, mileage=21_700)
    await car.poll(60, mileage=21_780)
    await car.read_live(70, mileage=21_780)
    assert await position(car) == (44.8625, 70, False)


async def test_cache_does_not_bring_back_an_older_position(car: Car, gateway: FakeGateway) -> None:
    """La lecture directe a mesuré la bonne position, le cache garde celle d'avant."""
    gateway.position = SHOP
    await car.poll(10, mileage=21_700)
    gateway.position = WORK
    await car.read_live(60, mileage=21_780)
    gateway.position = SHOP
    await car.poll(75, mileage=21_780, lockStatus=0)
    assert await position(car) == (44.8256, 60, False)


async def test_demo_position_is_confirmed(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        vehicle = (await client.get("/api/vehicle")).json()["vehicle"]
        assert vehicle["position_unconfirmed"] is False
