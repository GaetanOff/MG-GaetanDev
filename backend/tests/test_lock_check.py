"""Avant d'alerter pour une voiture ouverte, une lecture directe vérifie ce que dit le cache."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import select

from mgc.core.config import Settings
from mgc.notifications.models import Event, EventType
from tests.conftest import running_app
from tests.fake_gateway import FakeGateway
from tests.test_api import connect_account, login_live, services_of
from tests.test_driving import DEPARTURE, PARKED, PARKED_OPEN
from tests.test_false_readings import FALSE_READING, Car

LOCKED, OPEN = {"lockStatus": 1}, {"lockStatus": 0}


@pytest.fixture
async def client(live_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        yield client


@pytest.fixture
async def car(client: httpx.AsyncClient, gateway: FakeGateway) -> Car:
    gateway.status |= PARKED
    await connect_account(client)
    messages = services_of(client).messages
    messages._on_start = lambda: None
    await messages.check()
    gateway.live_reads = 0
    return Car(client, gateway)


async def alerts(car: Car) -> list[str]:
    async with services_of(car.client).sessions() as db:
        query = select(Event.body).where(Event.type == EventType.UNLOCKED).order_by(Event.id)
        return list(await db.scalars(query))


def verified(car: Car, minute: float) -> str:
    return f"Elle n'est pas verrouillée, vérification faite à {hour(car, minute)}."


def last_contact(car: Car, minute: float) -> str:
    return f"Elle n'était pas verrouillée au dernier contact, à {hour(car, minute)}."


def hour(car: Car, minute: float) -> str:
    return f"{car.at(minute).astimezone(ZoneInfo('Europe/Paris')):%H:%M}"


async def locked(car: Car) -> Any:
    return (await car.shown())[2]


@pytest.mark.parametrize(
    "delay",
    [40, 61, 30, 50, 31, 116],
    ids=["19/12 12:01", "20/12 17:20", "21/12 11:21", "24/12 16:47", "25/12 10:05", "26/12 21:44"],
)
async def test_car_locked_with_the_key_raises_no_alert(
    car: Car, gateway: FakeGateway, delay: int
) -> None:
    """Le cache garde l'état de l'arrivée. Six fois sur six, la voiture était verrouillée."""
    car.answers(**LOCKED)
    for minute in range(10, 10 + delay, 5):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    assert await alerts(car) == []
    assert await locked(car) is True, "l'affichage est corrigé"
    assert gateway.live_reads == 1


async def test_car_really_open_raises_an_alert_dated_by_the_check(
    car: Car, gateway: FakeGateway
) -> None:
    car.answers(**OPEN)
    for minute in range(10, 100, 5):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    assert await alerts(car) == [verified(car, 25)]
    assert gateway.live_reads == 1


async def test_unreachable_car_raises_the_careful_alert(car: Car, gateway: FakeGateway) -> None:
    gateway.refuse_code = 4
    for minute in range(10, 100, 5):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    assert await alerts(car) == [last_contact(car, 10)]
    assert gateway.live_reads == 1, "un seul essai par arrêt"


async def test_mg_outage_raises_the_careful_alert(car: Car, gateway: FakeGateway) -> None:
    await car.poll(10, **PARKED_OPEN)
    gateway.down = True
    for minute in (25, 40):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    assert await alerts(car) == [last_contact(car, 10)]
    # Rétabli, MG répète le relevé de l'arrivée : la voiture n'est pas réveillée pour autant.
    gateway.down = False
    await car.poll(55, captured=10, **PARKED_OPEN)
    assert (len(await alerts(car)), gateway.live_reads) == (1, 0)


async def test_false_answer_proves_nothing(car: Car) -> None:
    car.answers(**FALSE_READING | LOCKED)
    for minute in (10, 25, 40):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    assert await alerts(car) == [last_contact(car, 10)]


async def test_official_app_keeps_the_session(car: Car, gateway: FakeGateway) -> None:
    """La vérification attend la fin de la pause, sans alerter ni reprendre la session."""
    car.answers(**LOCKED)
    await car.poll(10, **PARKED_OPEN)
    gateway.official_app_logs_in()
    logins = gateway.logins
    for minute in (25, 30, 35):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    assert (await alerts(car), gateway.logins, gateway.live_reads) == ([], logins, 0)
    await car.poll(41, captured=10, **PARKED_OPEN)
    assert (await alerts(car), gateway.live_reads) == ([], 1)
    assert await locked(car) is True


async def test_official_app_takes_over_during_the_check(
    car: Car, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = services_of(car.client).vehicles.provider
    assert provider is not None
    read_live = provider.read_live

    async def interrupted(*, user_initiated: bool) -> Any:
        gateway.official_app_logs_in()
        return await read_live(user_initiated=user_initiated)

    await car.poll(10, **PARKED_OPEN)
    with monkeypatch.context() as patch:
        patch.setattr(provider, "read_live", interrupted)
        await car.poll(25, captured=10, **PARKED_OPEN)
    assert await alerts(car) == []
    car.answers(**OPEN)
    await car.poll(41, captured=10, **PARKED_OPEN)
    assert await alerts(car) == [verified(car, 41)]


async def test_weak_battery_is_spared(client: httpx.AsyncClient, gateway: FakeGateway) -> None:
    gateway.status |= PARKED | {"batteryVoltage": 121}
    await connect_account(client)
    car = Car(client, gateway)
    gateway.live_reads = 0
    for minute in (10, 25, 40):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    assert await alerts(car) == [last_contact(car, 10)]
    assert gateway.live_reads == 0


async def test_each_stop_has_its_own_check(car: Car, gateway: FakeGateway) -> None:
    """Démarrage signalé, moteur vu allumé ou compteur qui avance : c'est un nouvel arrêt."""
    car.answers(**LOCKED)
    for minute in (10, 25):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    await car.start(60)
    for minute in (70, 85):
        await car.poll(minute, captured=70, **PARKED_OPEN)
    assert gateway.live_reads == 2
    await car.poll(100, **DEPARTURE)
    for minute in (110, 125):
        await car.poll(minute, captured=110, **PARKED_OPEN)
    assert gateway.live_reads == 3
    farther = {"mileage": PARKED["mileage"] + 80}
    car.answers(**LOCKED | farther)
    for minute in (200, 215):
        await car.poll(minute, captured=200, **PARKED_OPEN | farther)
    assert gateway.live_reads == 4
    assert await alerts(car) == []


async def test_car_opened_again_is_not_woken_twice(car: Car, gateway: FakeGateway) -> None:
    """Vérifiée fermée, puis un nouveau relevé la montre ouverte : alerte prudente, sans réveil."""
    car.answers(**LOCKED)
    for minute in (10, 25):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    for minute in range(60, 120, 5):
        await car.poll(minute, captured=60, **PARKED_OPEN)
    assert await alerts(car) == [last_contact(car, 60)]
    assert gateway.live_reads == 1


async def test_car_gone_again_raises_no_alert(car: Car) -> None:
    car.answers(**DEPARTURE)
    for minute in (10, 25, 40):
        await car.poll(minute, captured=10, **PARKED_OPEN)
    assert await alerts(car) == []


async def test_recent_direct_reading_is_enough(car: Car, gateway: FakeGateway) -> None:
    await car.poll(10, **PARKED_OPEN)
    await car.read_live(20, **OPEN)
    await car.poll(26, captured=10, **PARKED_OPEN)
    assert await alerts(car) == [verified(car, 20)]
    assert gateway.live_reads == 1


async def test_failed_daily_reading_is_not_repeated(car: Car, gateway: FakeGateway) -> None:
    """La lecture quotidienne vient d'échouer : inutile de rappeler la voiture aussitôt."""
    day = timedelta(hours=24) / timedelta(minutes=1)
    gateway.refuse_code = 4
    await car.poll(day - 5, **PARKED_OPEN)
    await car.poll(day + 11, captured=day - 5, **PARKED_OPEN)
    assert await alerts(car) == [last_contact(car, day - 5)]
    assert gateway.live_reads == 1
