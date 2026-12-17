"""Chauffage programmé, sur la voiture de démonstration."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from mgc.commands.models import Command
from mgc.core.config import Settings
from mgc.core.db import utcnow
from mgc.notifications.models import Event
from mgc.schedules.service import ScheduleRunner
from mgc.schedules.weather import OpenMeteo
from tests.conftest import running_app
from tests.test_api import send, services_of

EVERY_DAY = list(range(7))


class FixedWeather:
    def __init__(self, value: float | None) -> None:
        self.value = value
        self.asked: list[tuple[float, float, datetime]] = []

    async def temperature_at(self, latitude: float, longitude: float, at: datetime) -> float | None:
        self.asked.append((latitude, longitude, at))
        return self.value


def runner(client: httpx.AsyncClient) -> ScheduleRunner:
    return services_of(client).schedules


async def schedule_in(
    client: httpx.AsyncClient, settings: Settings, delay: timedelta, **fields: Any
) -> tuple[dict[str, Any], datetime]:
    """Programme un chauffage `delay` après maintenant. Renvoie l'occurrence du jour."""
    at = (utcnow() + delay).astimezone(settings.tz).replace(second=0, microsecond=0)
    body = {"start_time": f"{at:%H:%M}", "weekdays": EVERY_DAY, "confirmed": True, **fields}
    response = await send(client, "POST", "/api/schedules", body)
    assert response.status_code == 201, response.text
    return response.json(), at


async def tick_at(client: httpx.AsyncClient, now: datetime) -> None:
    services = runner(client)
    services._clock = lambda: now
    await services.tick()


async def commands_of(client: httpx.AsyncClient) -> list[Command]:
    async with services_of(client).sessions() as db:
        # La démonstration a déjà son propre historique de commandes.
        rows = select(Command).where(Command.source == "schedule").order_by(Command.created_at)
        return list(await db.scalars(rows))


async def events_of(client: httpx.AsyncClient) -> list[Event]:
    async with services_of(client).sessions() as db:
        return list(await db.scalars(select(Event).where(Event.type == "schedule")))


async def test_heats_once_at_its_time(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        weather = FixedWeather(-1.4)
        runner(client).weather = weather
        schedule, at = await schedule_in(client, demo_settings, timedelta(hours=3), below_c=3)
        assert datetime.fromisoformat(schedule["next_run_at"]) == at

        await tick_at(client, at - timedelta(minutes=1))
        assert await commands_of(client) == []

        await tick_at(client, at + timedelta(seconds=30))
        await tick_at(client, at + timedelta(minutes=1))
        [command] = await commands_of(client)
        assert (command.type, command.params, command.source) == (
            "climate_start",
            {"mode": "heat"},
            "schedule",
        )
        assert command.status == "confirmed"
        assert weather.asked[0][2] == at
        [event] = await events_of(client)
        assert (event.title, event.body, event.notified) == (
            "Chauffage programmé lancé",
            f"Programmé à {at:%H:%M}, −1 °C prévus.",
            True,
        )
        listed = (await client.get("/api/schedules")).json()
        assert datetime.fromisoformat(listed[0]["next_run_at"]) == at + timedelta(days=1)


async def test_warm_morning_stays_in_the_history(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        runner(client).weather = FixedWeather(8.2)
        _, at = await schedule_in(client, demo_settings, timedelta(hours=3), below_c=3)
        await tick_at(client, at)
        assert await commands_of(client) == []
        [event] = await events_of(client)
        assert (event.body, event.notified) == ("8 °C prévus, seuil à 3 °C.", False)


async def test_unreadable_forecast_is_notified(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        runner(client).weather = FixedWeather(None)
        _, at = await schedule_in(client, demo_settings, timedelta(hours=3), below_c=3)
        await tick_at(client, at)
        assert await commands_of(client) == []
        [event] = await events_of(client)
        assert (event.title, event.notified) == ("Chauffage programmé non lancé", True)


async def test_without_threshold_no_forecast_is_asked(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        weather = FixedWeather(None)
        runner(client).weather = weather
        _, at = await schedule_in(client, demo_settings, timedelta(hours=3))
        await tick_at(client, at)
        assert [c.source for c in await commands_of(client)] == ["schedule"]
        assert weather.asked == []


async def test_late_or_past_occurrences_never_start(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        _, late = await schedule_in(client, demo_settings, timedelta(hours=3))
        # Serveur arrêté à l'heure prévue : le chauffage ne part pas onze minutes après.
        await tick_at(client, late + timedelta(minutes=11))
        # Programmé pour une heure déjà passée : rien avant demain.
        _, past = await schedule_in(client, demo_settings, timedelta(minutes=-2))
        await tick_at(client, past + timedelta(minutes=3))
        assert await commands_of(client) == []


async def test_moving_the_time_later_counts_today(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        schedule, at = await schedule_in(client, demo_settings, timedelta(hours=3))
        await tick_at(client, at)
        later = at + timedelta(hours=1)
        moved = await send(
            client, "PATCH", f"/api/schedules/{schedule['id']}", {"start_time": f"{later:%H:%M}"}
        )
        assert moved.status_code == 200
        await tick_at(client, at + timedelta(minutes=1))
        await tick_at(client, later)
        assert len(await commands_of(client)) == 2


async def test_refusal_names_the_schedule(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        await send(client, "PUT", "/api/demo/scenario", {"scenario": "command_fails"})
        _, at = await schedule_in(client, demo_settings, timedelta(hours=3))
        await tick_at(client, at)
        notifications = (await client.get("/api/notifications")).json()["items"]
        assert notifications[0]["title"] == "Chauffage programmé : refusé"
        assert await events_of(client) == []


async def test_activation_must_be_confirmed(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        body = {"start_time": "07:40", "weekdays": [0, 1, 2, 3, 4], "below_c": 3}
        refused = await send(client, "POST", "/api/schedules", body)
        assert refused.json()["error"]["code"] == "confirmation_required"

        created = await send(client, "POST", "/api/schedules", {**body, "enabled": False})
        assert created.status_code == 201
        schedule = created.json()
        assert (schedule["start_time"], schedule["next_run_at"]) == ("07:40", None)
        url = f"/api/schedules/{schedule['id']}"
        refused = await send(client, "PATCH", url, {"enabled": True})
        assert refused.json()["error"]["code"] == "confirmation_required"
        enabled = await send(client, "PATCH", url, {"enabled": True, "confirmed": True})
        assert enabled.json()["next_run_at"] is not None
        # Désactiver, modifier ou supprimer ne démarre rien : pas de confirmation.
        cleared = await send(client, "PATCH", url, {"clear_below": True, "enabled": False})
        assert cleared.json()["below_c"] is None
        assert (await send(client, "DELETE", url)).status_code == 204
        assert (await client.get("/api/schedules")).json() == []


async def test_schedules_are_validated(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        base = {"start_time": "07:40", "weekdays": [0], "confirmed": True}
        for wrong in (
            {"weekdays": []},
            {"weekdays": [7]},
            {"start_time": "25:00"},
            {"start_time": "07:40+02:00"},
            {"below_c": 40},
            {"extra": True},
        ):
            response = await send(client, "POST", "/api/schedules", {**base, **wrong})
            assert response.status_code == 422, wrong
        duplicate = await send(client, "POST", "/api/schedules", {**base, "weekdays": [2, 2, 1]})
        assert duplicate.json()["weekdays"] == [1, 2]
        for _ in range(5):
            await send(client, "POST", "/api/schedules", base)
        too_many = await send(client, "POST", "/api/schedules", base)
        assert too_many.json()["error"]["code"] == "too_many_schedules"
        assert (await send(client, "DELETE", "/api/schedules/999")).status_code == 404


async def test_open_meteo_gets_a_rounded_position() -> None:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        hourly = {"time": ["2026-12-18T06:00", "2026-12-18T07:00"], "temperature_2m": [2.0, 4.0]}
        return httpx.Response(200, json={"hourly": hourly})

    weather = OpenMeteo("https://meteo.test/v1/forecast", transport=httpx.MockTransport(answer))
    at = datetime(2026, 12, 18, 6, 45, tzinfo=UTC)
    assert await weather.temperature_at(48.856613, 2.352222, at) == pytest.approx(3.5)
    params = seen[0].url.params
    assert (params["latitude"], params["longitude"]) == ("48.86", "2.35")
    assert (params["start_hour"], params["end_hour"]) == ("2026-12-18T06:00", "2026-12-18T07:00")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json={"hourly": {"time": [], "temperature_2m": []}}),
        httpx.Response(
            200,
            json={
                "hourly": {
                    "time": ["2026-12-18T06:00", "2026-12-18T07:00"],
                    "temperature_2m": [None, 1.0],
                }
            },
        ),
    ],
)
async def test_open_meteo_failure_gives_no_forecast(response: httpx.Response) -> None:
    weather = OpenMeteo("https://meteo.test/v1", transport=httpx.MockTransport(lambda _: response))
    at = datetime(2026, 12, 18, 6, 45, tzinfo=UTC)
    assert await weather.temperature_at(48.85, 2.35, at) is None
