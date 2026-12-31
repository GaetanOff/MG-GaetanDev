"""Relevés faux de MG : kilométrage impossible, et avec lui pneus, jauge et verrouillage faux."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select

from mgc.core.config import Settings
from mgc.notifications.models import Event, EventType
from mgc.vehicle.models import Snapshot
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
        self._messages = services_of(client).messages
        self._start = datetime.fromtimestamp(gateway.status_time, tz=UTC)

    def at(self, minute: float) -> datetime:
        return self._start + timedelta(minutes=minute)

    def _set_clock(self, minute: float) -> None:
        now = self.at(minute)
        self._vehicles._clock = self._messages._clock = lambda: now
        provider: Any = self._vehicles.provider
        provider._clock = provider._session._clock = lambda: now
        self._gateway.clock = now.timestamp

    async def poll(self, minute: float, *, captured: float | None = None, **raw: Any) -> timedelta:
        """Passage à `minute`. `captured` : minute du relevé, si MG en répète un ancien.

        Renvoie le délai avant le passage suivant.
        """
        self._set_clock(minute)
        self._gateway.status = MG3_STATUS | raw
        self._gateway.status_time = int(
            self.at(minute if captured is None else captured).timestamp()
        )
        return await self._vehicles.tick()

    def answers(self, **raw: Any) -> None:
        """Ce que la voiture répondra aux lectures directes, là où le cache se trompe."""
        self._gateway.stale_live = (0, raw)

    async def read_live(self, minute: float, **raw: Any) -> None:
        """Lecture directe à `minute`, demandée par l'utilisateur."""
        self._set_clock(minute)
        self.answers(**raw)
        await self._vehicles.sync(live=True, user_initiated=True)
        self._gateway.stale_live = None

    async def snapshots(self) -> int:
        async with services_of(self.client).sessions() as db:
            return await db.scalar(select(func.count()).select_from(Snapshot)) or 0

    async def start(self, *minutes: float, received: float | None = None) -> None:
        """MG signale des démarrages, lus ensemble à la minute `received`."""
        for minute in minutes:
            self._gateway.post_message("323", "Vehicle Start", at=self.at(minute))
        self._set_clock(max(minutes) if received is None else received)
        await self._messages.check()

    async def shown(self) -> tuple[Any, ...]:
        values = (await self.client.get("/api/vehicle")).json()["vehicle"]["values"]
        fields = ("odometer_km", "fuel_pct", "locked", "tyre_front_left_bar")
        return tuple(values[field] for field in fields)

    async def alerts(self) -> list[str]:
        async with services_of(self.client).sessions() as db:
            return list(await db.scalars(select(Event.title).order_by(Event.id)))

    async def refuels(self) -> list[str]:
        async with services_of(self.client).sessions() as db:
            query = select(Event.body).where(Event.type == EventType.REFUEL).order_by(Event.id)
            return list(await db.scalars(query))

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


async def test_true_low_levels_still_raise_alerts(car: Car) -> None:
    """Les mêmes valeurs, au bon kilométrage : ce n'est plus un relevé faux."""
    await car.poll(5, **FALSE_READING | {"mileage": MG3_STATUS["mileage"], "lockStatus": 1})
    assert await car.alerts() == ["Carburant bas", "Pression de pneu basse"]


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

    # Le lendemain : la courbe garde le dernier relevé de chaque jour, un faux y resterait visible.
    tomorrow = 24 * 60
    await car.poll(tomorrow + 190, mileage=21_720)
    assert await car.shown() == (REAL_KM + 5, *REAL[1:])
    assert await car.trips() == [5.0], "le trajet fait entre-temps est compté"
    stats = (await car.client.get("/api/stats")).json()
    assert {point["km"] for point in stats["odometer"]} == {REAL_KM, REAL_KM + 5}

    # Le relevé faux est de nouveau suspect.
    await car.poll(tomorrow + 200, mileage=21_720)
    await car.poll(tomorrow + 210, **FALSE_READING)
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


@pytest.mark.parametrize("silent", [[38], [38, 57]])
async def test_refuel_is_seen_across_readings_without_gauge(car: Car, silent: list[int]) -> None:
    """Le 29 décembre 2026 : 72 %, puis un relevé sans jauge à l'arrivée, puis 100 %."""
    await car.poll(10, fuelLevelPrc=72)
    for minute in silent:
        await car.poll(minute, mileage=22_000, fuelLevelPrc=0)
    await car.poll(76, mileage=22_000, fuelLevelPrc=100)
    await car.poll(90, mileage=22_000, fuelLevelPrc=100)
    # Sans moyenne connue, le carburant brûlé sur les 33 km manque.
    assert await car.refuels() == ["De 72 % à 100 %, soit au moins 10 L."]


async def test_missing_gauge_alone_is_not_a_refuel(car: Car) -> None:
    await car.poll(10, fuelLevelPrc=72)
    await car.poll(20, fuelLevelPrc=0)
    await car.poll(30, fuelLevelPrc=71)
    assert await car.refuels() == []


async def test_first_reading_without_gauge_is_not_a_refuel(
    client: httpx.AsyncClient, gateway: FakeGateway
) -> None:
    gateway.status = MG3_STATUS | {"fuelLevelPrc": 0}
    await connect_account(client)
    car = Car(client, gateway)
    await car.poll(10, fuelLevelPrc=100)
    assert (await car.shown())[1] == 100
    assert await car.refuels() == []


async def test_refuel_during_a_trip_with_a_reading_without_gauge(car: Car) -> None:
    await car.poll(10, engineStatus=1, mileage=21_770, fuelLevelPrc=70)
    await car.poll(15, engineStatus=1, mileage=21_870, fuelLevelPrc=0)
    await car.poll(20, engineStatus=1, mileage=21_970, fuelLevelPrc=100)
    await car.poll(25, mileage=22_070, fuelLevelPrc=99)
    (trip,) = (await car.client.get("/api/trips")).json()
    assert (trip["distance_km"], trip["refuelled"], trip["consumption"]) == (40.0, True, None)
    assert await car.refuels() == ["De 70 % à 100 %, soit au moins 10 L."]


@pytest.mark.parametrize(
    ("fuel", "km", "silent", "litres"),
    [(22, 1, False, 28), (79, 190, False, 18), (72, 33, True, 12)],
    ids=["22/12", "27/12", "29/12"],
)
async def test_refuel_counts_the_fuel_burnt_since_the_last_level(
    car: Car, fuel: int, km: int, silent: bool, litres: int
) -> None:
    """La jauge ne montre pas ce qui a été brûlé puis remis entre deux relevés."""
    # 60 % de 36 L sur 400 km : 5,4 L/100 km, la moyenne de décembre 2026.
    await car.poll(600, mileage=25_670, fuelLevelPrc=16)
    await car.poll(610, mileage=25_670, fuelLevelPrc=fuel)
    arrival = 25_670 + 10 * km
    if silent:
        await car.poll(800, mileage=arrival, fuelLevelPrc=0)
    await car.poll(810, mileage=arrival, fuelLevelPrc=100)
    assert (await car.refuels())[-1] == f"De {fuel} % à 100 %, soit environ {litres} L."


async def test_refuel_never_exceeds_the_tank(car: Car) -> None:
    """600 km avec 20 % au départ : un plein est passé inaperçu, 32 L brûlés sont impossibles."""
    await car.poll(600, mileage=25_670, fuelLevelPrc=16)
    await car.poll(610, mileage=25_670, fuelLevelPrc=20)
    await car.poll(1200, mileage=31_670, fuelLevelPrc=100)
    assert (await car.refuels())[-1] == "De 20 % à 100 %, soit environ 36 L."


async def test_gauge_of_a_false_reference_is_forgotten(car: Car) -> None:
    await car.poll(10)
    for minute in (60, 120, 180):
        await car.poll(minute, **FALSE_READING)
    await car.poll(190, fuelLevelPrc=0)
    await car.poll(200)
    assert await car.shown() == REAL
    assert await car.refuels() == []


async def test_gauge_of_a_false_first_reading_is_forgotten(
    client: httpx.AsyncClient, gateway: FakeGateway
) -> None:
    """Rien ne l'a désignée comme fausse après coup : seul son kilométrage la trahit."""
    gateway.status = MG3_STATUS | FALSE_READING
    await connect_account(client)
    car = Car(client, gateway)
    for minute in (60, 120, 180):
        await car.poll(minute, fuelLevelPrc=0)
    await car.poll(190)
    assert await car.shown() == REAL
    assert await car.refuels() == []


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


# Lecture directe et cache datés de la même seconde


async def test_live_reading_wins_over_the_cache_of_the_same_second(car: Car) -> None:
    """Le 24 décembre 2026 : verrouillage confirmé à 14:46:55, effacé par le cache."""
    await car.poll(10, lockStatus=0)
    await car.read_live(20, lockStatus=1)
    assert (await car.shown())[2] is True
    for minute in (21, 26, 31, 36):
        await car.poll(minute, captured=20, lockStatus=0)
        assert (await car.shown())[2] is True

    # Un relevé plus récent, même d'une seconde, garde la main : le changement peut être vrai.
    await car.poll(40, captured=20 + 1 / 60, lockStatus=0)
    assert (await car.shown())[2] is False


async def test_cache_of_the_same_second_only_fills_the_gaps(car: Car) -> None:
    """La lecture directe n'avait pas la jauge. Le cache la donne, une seule fois."""
    await car.poll(10, fuelLevelPrc=40)
    await car.read_live(20, fuelLevelPrc=0, lockStatus=1)
    before = await car.snapshots()
    for minute in (21, 26, 31, 36):
        await car.poll(minute, captured=20, fuelLevelPrc=90, lockStatus=0)
        assert (await car.shown())[1:3] == (90, True)
    assert await car.snapshots() == before + 1, "relire le même relevé n'ajoute rien"
    assert len(await car.refuels()) == 1, "le plein est vu, et compté une fois"


async def test_false_cache_of_the_same_second_fills_nothing(car: Car) -> None:
    await car.read_live(20, fuelLevelPrc=0)
    await car.poll(21, captured=20, **FALSE_READING)
    assert await car.shown() == REAL


async def test_live_reading_replaces_the_cache_of_the_same_second(car: Car) -> None:
    """Dans l'autre sens, la lecture directe corrige le cache déjà lu."""
    await car.poll(20, lockStatus=0)
    await car.read_live(20, lockStatus=1)
    assert (await car.shown())[2] is True
