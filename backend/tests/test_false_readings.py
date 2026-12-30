"""Relevés faux de MG : kilométrage impossible, et avec lui pneus, jauge et verrouillage faux."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from mgc.core.config import Settings
from mgc.notifications.models import Event
from tests.conftest import running_app
from tests.fake_gateway import MG3_STATUS, FakeGateway
from tests.test_api import connect_account, login_live, run_command, services_of

REAL_KM = MG3_STATUS["mileage"] / 10
FALSE_KM = 90_000.0
FALSE_READING = {
    "mileage": 900_000,
    "fuelLevelPrc": 3,
    "lockStatus": 0,
    "frontLeftTyrePressure": 15,
}


class Car:
    """Avance l'horloge et lit le cache de MG, comme le fait la synchronisation régulière."""

    def __init__(self, client: httpx.AsyncClient, gateway: FakeGateway) -> None:
        self.client = client
        self._gateway = gateway
        self._vehicles = services_of(client).vehicles
        self._start = datetime.fromtimestamp(gateway.status_time, tz=UTC)

    async def poll(self, minute: float, *, captured: float | None = None, **raw: Any) -> None:
        """Passage à `minute`. `captured` : minute du relevé, si MG en répète un ancien."""
        now = self._start + timedelta(minutes=minute)
        at = now if captured is None else self._start + timedelta(minutes=captured)
        self._gateway.status = MG3_STATUS | raw
        self._gateway.status_time = int(at.timestamp())
        self._vehicles._clock = lambda: now
        self._vehicles.provider._clock = lambda: now  # type: ignore[union-attr]
        await self._vehicles.tick()

    async def shown(self) -> tuple[Any, ...]:
        values = (await self.client.get("/api/vehicle")).json()["vehicle"]["values"]
        fields = ("odometer_km", "fuel_pct", "locked", "tyre_front_left_bar")
        return tuple(values[field] for field in fields)

    async def alerts(self) -> list[str]:
        async with services_of(self.client).sessions() as db:
            return list(await db.scalars(select(Event.title).order_by(Event.id)))

    async def trips(self) -> list[float]:
        return [trip["distance_km"] for trip in (await self.client.get("/api/trips")).json()]


REAL = (REAL_KM, 76, True, 2.8)
FALSE = (FALSE_KM, 3, False, 0.6)


@pytest.fixture
async def client(live_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    # Sans réveil automatique : seul le cache est lu, à la date choisie par le test.
    settings = live_settings.model_copy(update={"saic_wake_hours": 0})
    async with running_app(settings) as client:
        await login_live(client, settings)
        yield client


@pytest.fixture
async def car(client: httpx.AsyncClient, gateway: FakeGateway) -> Car:
    await connect_account(client)
    return Car(client, gateway)


async def test_false_reading_raises_no_alert(car: Car) -> None:
    """Le 30 décembre 2026 : trois relevés faux en dix minutes, puis les vrais."""
    for minute in (5, 10, 15):
        await car.poll(minute, **FALSE_READING)
        assert await car.shown() == REAL
    for minute in (20, 25, 36):
        await car.poll(minute)
        assert await car.shown() == REAL
    assert await car.alerts() == []
    assert await car.trips() == []


async def test_false_reading_does_not_look_fresh(car: Car) -> None:
    before = (await car.client.get("/api/vehicle")).json()
    await car.poll(30, **FALSE_READING)
    after = (await car.client.get("/api/vehicle")).json()
    assert after["connection"]["captured_at"] == before["connection"]["captured_at"]
    assert after["vehicle"]["locked_observed_at"] == before["vehicle"]["locked_observed_at"]


async def test_same_reading_read_again_confirms_nothing(car: Car) -> None:
    """Voiture garée, MG rend le même relevé pendant des heures."""
    for minute in range(5, 300, 15):
        await car.poll(minute, captured=5, **FALSE_READING)
    assert await car.shown() == REAL
    assert await car.alerts() == []


async def test_spaced_readings_replace_a_false_reference(
    client: httpx.AsyncClient, gateway: FakeGateway
) -> None:
    """La toute première lecture était fausse : les suivantes doivent finir par l'emporter."""
    gateway.status = MG3_STATUS | FALSE_READING
    await connect_account(client)
    car = Car(client, gateway)
    # La voiture roule entre deux relevés : 90 km dans l'heure restent concordants.
    await car.poll(60, mileage=21_670)
    await car.poll(120, mileage=22_570)
    assert await car.shown() == FALSE
    await car.poll(180, mileage=23_470)
    assert await car.shown() == (2347.0, 76, True, 2.8)
    assert await car.trips() == [], "l'écart entre deux références n'est pas un trajet"

    # Une première lecture n'a rien prouvé : si elle revient, elle reste suspecte.
    await car.poll(200, **FALSE_READING)
    assert await car.shown() == (2347.0, 76, True, 2.8)


async def test_disagreeing_readings_confirm_nothing(car: Car) -> None:
    for minute, mileage in ((60, 900_000), (120, 400_000), (180, 700_000), (240, 300_000)):
        await car.poll(minute, **FALSE_READING | {"mileage": mileage})
    assert await car.shown() == REAL


async def test_true_reading_forgets_the_suspects(car: Car) -> None:
    for minute in (60, 120, 240, 300):
        await car.poll(minute, **FALSE_READING)
        await car.poll(minute + 30)
    await car.poll(360, **FALSE_READING)
    assert await car.shown() == REAL


async def test_old_reference_comes_back_at_once(car: Car) -> None:
    """Des relevés faux ont fini par convaincre. Le premier vrai suffit à en revenir."""
    await car.poll(10)  # deux relevés concordants : la référence est établie
    for minute in (60, 120, 180):
        await car.poll(minute, **FALSE_READING)
    assert await car.shown() == FALSE

    await car.poll(190, mileage=21_720)
    assert await car.shown() == (REAL_KM + 5, *REAL[1:])
    assert await car.trips() == [5.0], "le trajet fait entre-temps est compté"
    stats = (await car.client.get("/api/stats")).json()
    assert [point["km"] for point in stats["odometer"]] == [REAL_KM + 5]

    # Le relevé faux est de nouveau suspect.
    await car.poll(200, mileage=21_720, captured=200)
    await car.poll(210, **FALSE_READING)
    assert await car.shown() == (REAL_KM + 5, *REAL[1:])


async def test_false_reference_leaves_no_trace_in_the_history(car: Car) -> None:
    """Le relevé faux avance aussi : son trajet et son plein sont faux."""
    await car.poll(10)
    for minute in (60, 120, 180):
        await car.poll(minute, **FALSE_READING)
    await car.poll(200, **FALSE_READING | {"mileage": 900_640, "fuelLevelPrc": 70})
    assert await car.trips() == [64.0]
    assert "Plein détecté" in await car.alerts()

    await car.poll(210, mileage=22_670, fuelLevelPrc=66)
    assert await car.trips() == [100.0]
    assert "Plein détecté" not in await car.alerts()
    stats = (await car.client.get("/api/stats")).json()
    assert stats["consumption"]["value"] == 3.6  # 10 % de 36 L sur 100 km
    assert stats["consumption"]["litres"] == 3.6


async def test_refuel_is_seen_after_a_reading_without_gauge(car: Car) -> None:
    await car.poll(10, fuelLevelPrc=40)
    await car.poll(20, fuelLevelPrc=0)
    assert await car.alerts() == []
    await car.poll(30, fuelLevelPrc=100)
    assert await car.alerts() == ["Plein détecté"]


async def test_old_reference_does_not_come_back_days_later(car: Car) -> None:
    """La nouvelle référence a fait ses preuves : l'ancienne redevient suspecte."""
    await car.poll(10)
    for minute in (60, 120, 180):
        await car.poll(minute, **FALSE_READING)
    await car.poll(60 * 24 * 4)
    assert await car.shown() == FALSE


async def test_false_reply_does_not_confirm_a_command(car: Car, gateway: FakeGateway) -> None:
    """La voiture a répondu, mais ce relevé ne prouve pas qu'elle est déverrouillée."""
    services_of(car.client).commands._verify_delays = (0.0,)
    gateway.status["mileage"] = 900_000
    command = await run_command(car.client, "unlock")
    assert command["status"] == "received"
    assert await car.shown() == REAL
