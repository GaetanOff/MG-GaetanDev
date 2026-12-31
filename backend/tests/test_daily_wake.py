"""Lecture directe quotidienne : un essai raté ne doit pas attendre le lendemain."""

from __future__ import annotations

import pytest

from tests.fake_gateway import FakeGateway
from tests.test_api import services_of
from tests.test_driving import PARKED
from tests.test_false_readings import Car
from tests.test_lock_check import car, client

__all__ = ["car", "client"]

DAY = 24 * 60


async def attempts(car: Car, gateway: FakeGateway, minutes: list[int]) -> list[int]:
    """Minutes où la voiture a été appelée."""
    called = []
    for minute in minutes:
        before = gateway.live_reads
        await car.poll(minute, **PARKED)
        if gateway.live_reads > before:
            called.append(minute - DAY)
    return called


async def test_failed_wake_is_retried_twice(car: Car, gateway: FakeGateway) -> None:
    """Du 27 au 29 décembre 2026 : 48 h sans lecture directe après un seul essai raté."""
    gateway.refuse_code = 4
    minutes = [DAY + m for m in (-10, 1, 16, 115, 122, 137, 236, 243, 258, 364, 600, 1400)]
    assert await attempts(car, gateway, minutes) == [1, 122, 243]
    # Puis le rythme normal, avec de nouveau deux essais de plus.
    minutes = [DAY + m for m in (1600, 1684, 1700, 1805, 1926, 2050, 3000)]
    assert await attempts(car, gateway, minutes) == [1684, 1805, 1926]


async def test_answered_retry_restores_the_daily_pace(car: Car, gateway: FakeGateway) -> None:
    gateway.refuse_code = 4
    assert await attempts(car, gateway, [DAY + 1]) == [1]
    gateway.refuse_code = None
    minutes = [DAY + m for m in (122, 243, 364, 1500, 1563)]
    assert await attempts(car, gateway, minutes) == [122, 1563]


async def test_answer_to_the_user_forgets_the_failures(car: Car, gateway: FakeGateway) -> None:
    gateway.refuse_code = 4
    assert await attempts(car, gateway, [DAY + 1, DAY + 122]) == [1, 122]
    gateway.refuse_code = None
    await car.read_live(DAY + 130)
    gateway.refuse_code = 4
    minutes = [DAY + m for m in (243, 1500, 1571, 1692, 1813, 1934)]
    assert await attempts(car, gateway, minutes) == [1571, 1692, 1813]


async def test_retries_spare_a_weak_battery(car: Car, gateway: FakeGateway) -> None:
    gateway.refuse_code = 4
    assert await attempts(car, gateway, [DAY + 1]) == [1]
    async with services_of(car.client).sessions() as db:
        vehicle = await services_of(car.client).vehicles.require_vehicle(db)
        vehicle.state = vehicle.state | {
            "aux_battery_v": vehicle.state["aux_battery_v"] | {"v": 12.1}
        }
        await db.commit()
    assert await attempts(car, gateway, [DAY + 122, DAY + 243]) == []


@pytest.mark.parametrize("known", [True, False], ids=["pause en cours", "découverte à l'appel"])
async def test_paused_session_is_not_a_failed_wake(
    car: Car, gateway: FakeGateway, known: bool
) -> None:
    """L'application officielle tient la session : la voiture n'a pas été appelée."""
    gateway.official_app_logs_in()
    logins = gateway.logins
    minutes = [DAY - 5, DAY + 1, DAY + 9] if known else [DAY + 1, DAY + 6]
    assert await attempts(car, gateway, minutes) == []
    assert gateway.logins == logins
    assert await attempts(car, gateway, [DAY + 17, DAY + 32]) == [17]
