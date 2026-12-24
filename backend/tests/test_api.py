"""Parcours complets par l'API HTTP, sur PostgreSQL."""

from __future__ import annotations

import asyncio
import time
import uuid
from types import NoneType, SimpleNamespace
from typing import Any, get_type_hints

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from pydantic import SecretStr
from sqlalchemy import select, text

from mgc.auth import service as auth_service
from mgc.cli import _create_user
from mgc.commands.models import Command
from mgc.core import config
from mgc.core.config import Settings
from mgc.core.crypto import generate_master_key, sha256_hex
from mgc.history.models import Trip
from mgc.notifications.models import Event, PushSubscription
from mgc.services import Services
from mgc.vehicle.models import Vehicle
from tests.conftest import ORIGIN, WRITE_HEADERS, running_app
from tests.fake_gateway import PASSWORD, USERNAME, VIN, FakeGateway

OWNER = "proprietaire@example.com"
OWNER_PASSWORD = "un-mot-de-passe-solide"


async def send(
    client: httpx.AsyncClient, method: str, url: str, json: Any = None
) -> httpx.Response:
    return await client.request(method, url, json=json, headers=WRITE_HEADERS)


def services_of(client: httpx.AsyncClient) -> Services:
    services: Services = client.app.state.services  # type: ignore[attr-defined]
    return services


async def run_command(
    client: httpx.AsyncClient, type_: str, *, confirmed: bool = True, **params: Any
) -> dict[str, Any]:
    response = await send(
        client,
        "POST",
        "/api/commands",
        {
            "type": type_,
            "params": params,
            "confirmed": confirmed,
            "idempotency_key": uuid.uuid4().hex,
        },
    )
    assert response.status_code == 202, response.text
    command: dict[str, Any] = response.json()
    for _ in range(400):
        command = (await client.get(f"/api/commands/{command['id']}")).json()
        if command["finished_at"]:
            return command
        await asyncio.sleep(0.05)
    raise AssertionError(f"commande sans fin : {command}")


async def wait_until_synced(client: httpx.AsyncClient) -> dict[str, Any]:
    for _ in range(400):
        dashboard: dict[str, Any] = (await client.get("/api/vehicle")).json()
        if dashboard["connection"]["status"] != "syncing":
            return dashboard
        await asyncio.sleep(0.05)
    raise AssertionError("synchronisation sans fin")


PROTECTED = [
    ("GET", "/api/vehicle"),
    ("POST", "/api/vehicle/refresh"),
    ("POST", "/api/commands"),
    ("GET", f"/api/commands/{uuid.uuid4()}"),
    ("GET", "/api/stats"),
    ("GET", "/api/trips"),
    ("GET", "/api/history"),
    ("GET", "/api/notifications"),
    ("POST", "/api/notifications/push"),
    ("POST", "/api/notifications/push/test"),
    ("GET", "/api/settings/app"),
    ("GET", "/api/settings/preferences"),
    ("GET", "/api/settings/alarms"),
    ("POST", "/api/settings/alarms"),
    ("PATCH", "/api/settings/preferences"),
    ("GET", "/api/auth/me"),
    ("GET", "/api/auth/sessions"),
    ("DELETE", "/api/auth/sessions"),
    ("DELETE", f"/api/auth/sessions/{uuid.uuid4()}"),
    ("POST", "/api/auth/password"),
    ("POST", "/api/auth/confirm"),
    ("PUT", "/api/demo/scenario"),
    ("GET", "/api/schedules"),
    ("POST", "/api/schedules"),
    ("PATCH", "/api/schedules/1"),
    ("DELETE", "/api/schedules/1"),
]


async def test_everything_is_protected(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        for method, url in PROTECTED:
            response = await send(client, method, url, {} if method != "GET" else None)
            assert response.status_code == 401, f"{method} {url}"


async def test_empty_answers_say_so(demo_settings: Settings) -> None:
    """Sans contenu, la réponse est un 204 : l'app prend tout autre corps vide pour une panne."""
    async with running_app(demo_settings) as client:
        app: FastAPI = client.app  # type: ignore[attr-defined]
        routes = [context.original_route for context in iter_route_contexts(app.routes)]
        silent = [
            route
            for route in routes
            if isinstance(route, APIRoute) and get_type_hints(route.endpoint)["return"] is NoneType
        ]
        assert len(silent) > 5
        assert [route.path for route in silent if route.status_code != 204] == []

        await send(client, "POST", "/api/auth/demo")
        response = await send(client, "POST", "/api/vehicle/refresh")
        assert (response.status_code, response.content) == (204, b"")


async def test_csrf(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        attempts: list[dict[str, str]] = [
            {},
            {"Origin": "http://localhost:8080"},
            {"X-MGC-Request": "1", "Origin": "https://evil.test"},
            {"X-MGC-Request": "1", "Sec-Fetch-Site": "cross-site"},
        ]
        for headers in attempts:
            response = await client.post("/api/auth/demo", headers=headers)
            assert response.status_code == 403
        assert (await send(client, "POST", "/api/auth/demo")).status_code == 200


async def test_demo_journey(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        dashboard = (await client.get("/api/vehicle")).json()
        assert dashboard["connection"]["status"] == "online"
        assert dashboard["vehicle"]["name"] == "MG3 Hybrid+"
        assert dashboard["vehicle"]["values"]["locked"] is True

        stats = (await client.get("/api/stats?range=90d")).json()
        assert stats["trip_count"] > 50
        assert 3.5 < stats["consumption"]["value"] < 6.5
        assert stats["distance_km"] == pytest.approx(
            sum(b["distance_km"] for b in stats["distance"]), abs=1
        )

        page = (await client.get("/api/history?limit=10")).json()
        older = (await client.get("/api/history", params={"before": page[-1]["cursor"]})).json()
        assert older
        assert not {e["id"] for e in page} & {e["id"] for e in older}

        unconfirmed = await send(
            client, "POST", "/api/commands", {"type": "unlock", "idempotency_key": "cle-de-test"}
        )
        assert unconfirmed.json()["error"]["code"] == "confirmation_required"

        command = await run_command(client, "unlock")
        assert command["status"] == "confirmed"
        assert (await client.get("/api/vehicle")).json()["vehicle"]["values"]["locked"] is False

        assert (await send(client, "POST", "/api/auth/logout")).status_code == 204
        assert (await client.get("/api/vehicle")).status_code == 401


@pytest.mark.parametrize("size", [1, 2, 3, 7])
async def test_journal_pages_lose_nothing(demo_settings: Settings, size: int) -> None:
    """Un plein porte la date exacte du trajet où il est détecté."""
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        async with services_of(client).sessions() as db:
            trips = list(await db.scalars(select(Trip).order_by(Trip.ended_at.desc()).limit(6)))
            for trip in trips:
                db.add_all(
                    Event(
                        vehicle_id=trip.vehicle_id,
                        type="refuel",
                        title="Plein",
                        occurred_at=trip.ended_at,
                    )
                    for _ in range(2)
                )
            await db.commit()
        whole = [e["id"] for e in (await client.get("/api/history?limit=40")).json()]
        seen: list[str] = []
        params: dict[str, Any] = {"limit": size}
        while len(seen) < 40:
            entries = (await client.get("/api/history", params=params)).json()
            seen += [e["id"] for e in entries]
            params["before"] = entries[-1]["cursor"]
        assert seen[:40] == whole
        for wrong in ("x", "2026-01-01~trip~1", "2026-01-01T00:00:00+00:00~command~1"):
            response = await client.get("/api/history", params={"before": wrong})
            assert response.status_code == 422


async def test_demo_has_no_saic_routes(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        assert (await client.get("/api/settings/saic")).status_code == 404


async def test_demo_scenarios(demo_settings: Settings) -> None:
    expected = {
        "unreachable": "unavailable",
        "server_error": "error",
        "stale": "stale",
        "paused": "paused",
        "open": "online",
        "normal": "online",
    }
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        for scenario, status in expected.items():
            await send(client, "PUT", "/api/demo/scenario", {"scenario": scenario})
            connection = (await client.get("/api/vehicle")).json()["connection"]
            assert connection["status"] == status, scenario
        await send(client, "PUT", "/api/demo/scenario", {"scenario": "command_fails"})
        failed = await run_command(client, "lock")
        assert failed["status"] == "failed"
        notifications = (await client.get("/api/notifications")).json()
        assert notifications["items"][0]["type"] == "command_failed"


async def test_dismissed_notifications_stay_in_history(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        await send(client, "PUT", "/api/demo/scenario", {"scenario": "alarm"})
        items = (await client.get("/api/notifications")).json()["items"]
        assert len(items) >= 2
        first, *rest = items
        await send(client, "DELETE", f"/api/notifications/{first['id']}")
        remaining = (await client.get("/api/notifications")).json()
        assert [i["id"] for i in remaining["items"]] == [i["id"] for i in rest]
        await send(client, "DELETE", "/api/notifications")
        assert (await client.get("/api/notifications")).json() == {"unread": 0, "items": []}
        journal = (await client.get("/api/history?kind=event")).json()
        assert f"event-{first['id']}" in [e["id"] for e in journal]


async def test_same_key_sends_once_and_parallel_is_refused(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        body = {"type": "lock", "idempotency_key": "cle-identique"}
        first, second = await asyncio.gather(
            send(client, "POST", "/api/commands", body),
            send(client, "POST", "/api/commands", body),
        )
        assert first.json()["id"] == second.json()["id"]
        other = await send(
            client, "POST", "/api/commands", {"type": "lock", "idempotency_key": "autre-cle"}
        )
        assert other.status_code == 409
        reused = await send(client, "POST", "/api/commands", {**body, "type": "climate_stop"})
        assert reused.json()["error"]["code"] == "idempotency_key_reused"
        found = (await client.get("/api/commands/by-key/cle-identique")).json()
        assert found["id"] == first.json()["id"]
        assert (await client.get("/api/commands/by-key/jamais-recue")).status_code == 404


async def test_incomplete_command_is_refused(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        for body in (
            {"type": "climate_start", "confirmed": True, "idempotency_key": "incomplete-1"},
            {"type": "seat_heat", "params": {"left": True}, "idempotency_key": "incomplete-2"},
        ):
            response = await send(client, "POST", "/api/commands", body)
            assert response.json()["error"]["code"] == "invalid_input"


# Mode réel, contre la passerelle simulée


async def login_live(client: httpx.AsyncClient, settings: Settings) -> None:
    await create_owner(settings)
    response = await send(
        client, "POST", "/api/auth/login", {"email": OWNER, "password": OWNER_PASSWORD}
    )
    assert response.status_code == 200, response.text


async def create_owner(settings: Settings) -> None:
    original = config.get_settings
    import mgc.cli

    mgc.cli.get_settings = lambda: settings  # type: ignore[assignment]
    try:
        await _create_user(OWNER, OWNER_PASSWORD)
    finally:
        mgc.cli.get_settings = original


async def connect_account(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await send(
        client, "PUT", "/api/settings/saic", {"username": USERNAME, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return await wait_until_synced(client)


async def test_live_login(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        assert (await client.get("/api/auth/status")).json() == {
            "mode": "live",
            "has_user": False,
            "turnstile_site_key": None,
        }
        assert (await send(client, "POST", "/api/auth/demo")).status_code == 404
        await login_live(client, live_settings)
        assert (await client.get("/api/vehicle")).json()["connection"]["status"] == "not_configured"
        cookie = client.cookies.jar
        assert all(c.has_nonstandard_attr("HttpOnly") for c in cookie)


async def test_brute_force_is_slowed(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await create_owner(live_settings)
        body = {"email": OWNER, "password": "mauvais-mot-de-passe"}
        codes = [
            (await send(client, "POST", "/api/auth/login", body)).status_code for _ in range(7)
        ]
        assert codes[:5] == [401] * 5
        assert codes[5:] == [429] * 2


def from_address(client: httpx.AsyncClient, address: str) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=client.app, client=(address, 1234))  # type: ignore[attr-defined]
    return httpx.AsyncClient(transport=transport, base_url=ORIGIN)


async def test_a_stranger_cannot_lock_the_owner_out(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await create_owner(live_settings)
        wrong = {"email": OWNER, "password": "mauvais-mot-de-passe"}
        async with from_address(client, "203.0.113.50") as stranger:
            for _ in range(8):
                last = await send(stranger, "POST", "/api/auth/login", wrong)
            assert last.status_code == 429
        async with from_address(client, "198.51.100.7") as owner:
            right = {"email": OWNER, "password": OWNER_PASSWORD}
            assert (await send(owner, "POST", "/api/auth/login", right)).status_code == 200


async def test_failed_logins_wait_without_blocking_the_owner(
    live_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plus d'échecs en attente que de connexions à la base : le propriétaire entre quand même."""
    delay = 2.0
    monkeypatch.setattr(auth_service, "FAILURE_DELAY_SECONDS", (delay, delay))
    async with running_app(live_settings) as client:
        await create_owner(live_settings)
        loop = asyncio.get_running_loop()

        async def attempt(address: str, email: str, password: str) -> tuple[int, float]:
            async with from_address(client, address) as visitor:
                started = loop.time()
                body = {"email": email, "password": password}
                response = await send(visitor, "POST", "/api/auth/login", body)
                return response.status_code, loop.time() - started

        *failures, success = await asyncio.gather(
            attempt("203.0.113.1", OWNER, "mauvais-mot-de-passe"),
            *(attempt(f"203.0.113.{n}", f"inconnu{n}@example.com", "z" * 12) for n in range(2, 13)),
            attempt("198.51.100.7", OWNER, OWNER_PASSWORD),
        )
    assert [code for code, _ in failures] == [401] * 12
    assert min(seconds for _, seconds in failures) >= delay
    assert success[0] == 200
    assert success[1] < delay


async def test_login_burst_is_bounded_and_does_not_freeze(live_settings: Settings) -> None:
    """Un seul abonné IPv6 change d'adresse à chaque essai."""
    async with running_app(live_settings) as client:

        async def attempt(index: int) -> int:
            async with from_address(client, f"2001:db8:1:1::{index:x}") as visitor:
                body = {"email": f"inconnu{index}@example.com", "password": "z" * 12}
                return (await send(visitor, "POST", "/api/auth/login", body)).status_code

        burst = [asyncio.create_task(attempt(index)) for index in range(1, 41)]
        loop = asyncio.get_running_loop()
        worst = 0.0
        while not all(task.done() for task in burst):
            started = loop.time()
            await asyncio.sleep(0.005)
            worst = max(worst, loop.time() - started)
        codes = [task.result() for task in burst]
        assert codes.count(401) <= 20
        assert codes.count(429) >= 20
        assert worst < 0.5, "la boucle d'événements reste disponible"


async def test_database_errors_do_not_log_values(
    demo_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    async with running_app(demo_settings) as client:
        async with services_of(client).engine.begin() as connection:
            await connection.execute(text("ALTER TABLE snapshots RENAME TO ailleurs"))
        await send(client, "POST", "/api/auth/demo")
        provider = services_of(client).vehicles.provider
        assert provider is not None
        await services_of(client).vehicles.sync(live=False, user_initiated=False)
        position = (await provider.read_cached()).latitude
    logs = capsys.readouterr().out
    assert "sync_failed" in logs
    assert str(position) not in logs


async def test_lost_phone_receives_nothing_more(live_settings: Settings) -> None:
    settings = live_settings.model_copy(
        update={
            "vapid_public_key": "x",
            "vapid_private_key": SecretStr("y"),
            "vapid_subject": "mailto:a@example.com",
        }
    )

    async def devices(client: httpx.AsyncClient) -> list[tuple[str, bool, bool]]:
        sessions = (await client.get("/api/auth/sessions")).json()
        return [(s["device"], s["current"], s["notifications"]) for s in sessions]

    async with running_app(settings) as client:
        await create_owner(settings)
        body = {"email": OWNER, "password": OWNER_PASSWORD}

        async def sign_in(name: str) -> httpx.AsyncClient:
            phone = from_address(client, "198.51.100.7")
            phone.headers["user-agent"] = f"Mozilla/5.0 ({name}; CPU)"
            assert (await send(phone, "POST", "/api/auth/login", body)).status_code == 200
            keys = {"p256dh": "a" * 80, "auth": "b" * 20}
            endpoint = f"https://web.push.apple.com/{name}-{id(phone)}"
            subscribed = await send(
                phone, "POST", "/api/notifications/push", {"endpoint": endpoint, "keys": keys}
            )
            assert subscribed.status_code == 204
            return phone

        lost, kept = await sign_in("iPhone"), await sign_in("Windows")
        assert set(await devices(kept)) == {("iPhone", False, True), ("Windows", True, True)}
        change = {"current_password": OWNER_PASSWORD, "new_password": "une-autre-phrase-secrete"}
        assert (await send(kept, "POST", "/api/auth/password", change)).status_code == 204
        assert await devices(kept) == [("Windows", True, True)]
        assert (await lost.get("/api/auth/me")).status_code == 401

        body["password"] = "une-autre-phrase-secrete"
        other = await sign_in("Android")
        (target,) = (
            s["id"] for s in (await kept.get("/api/auth/sessions")).json() if not s["current"]
        )
        assert (await send(kept, "DELETE", f"/api/auth/sessions/{target}")).status_code == 204
        assert (await other.get("/api/auth/me")).status_code == 401
        async with services_of(client).sessions() as db:
            left = list(await db.scalars(select(PushSubscription.endpoint)))
        assert len(left) == 1
        await sign_in("iPad")
        await create_owner(settings)
        async with services_of(client).sessions() as db:
            assert list(await db.scalars(select(PushSubscription.endpoint))) == []
        for opened in (lost, kept, other):
            await opened.aclose()


async def test_live_journey(
    live_settings: Settings, gateway: FakeGateway, capsys: pytest.CaptureFixture[str]
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        dashboard = await connect_account(client)
        values = dashboard["vehicle"]["values"]
        assert dashboard["connection"]["status"] == "online"
        assert values["fuel_pct"] == 76
        assert values["fuel_range_km"] == 643.0
        assert "bonnet" not in values
        assert dashboard["vehicle"]["vin_suffix"] == VIN[-6:]

        account = (await client.get("/api/settings/saic")).json()
        assert account["username"] == "co•••@example.com"
        assert PASSWORD not in str(account)

        command = await run_command(client, "unlock")
        assert command["status"] == "confirmed"
        assert command["accepted_at"] is not None
        assert gateway.commands[-1]["type"] == "2"

        async with services_of(client).engine.connect() as connection:
            for table in ("saic_account", "vehicles", "snapshots", "commands", "user_sessions"):
                content = str((await connection.execute(text(f"SELECT * FROM {table}"))).all())
                for secret in (PASSWORD, USERNAME, VIN, OWNER_PASSWORD, "jeton-secret"):
                    assert secret not in content, f"{secret} en clair dans {table}"

    logs = capsys.readouterr().out
    assert "started" in logs
    for secret in (PASSWORD, USERNAME, VIN, OWNER, OWNER_PASSWORD, "jeton-secret", "44.8412"):
        assert secret not in logs


async def test_wrong_saic_password_is_not_saved(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        response = await send(
            client, "PUT", "/api/settings/saic", {"username": USERNAME, "password": "mauvais"}
        )
        assert response.status_code == 422
        assert (await client.get("/api/settings/saic")).json()["configured"] is False


async def test_ignored_command_is_not_called_a_success(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    """MG répond « succès » mais la voiture ne bouge pas : surtout ne pas confirmer."""
    async with running_app(live_settings) as client:
        services_of(client).commands._verify_delays = (0.0, 0.0)
        await login_live(client, live_settings)
        await connect_account(client)
        gateway.ignore_commands = True
        command = await run_command(client, "unlock")
        assert command["status"] == "unconfirmed"
        assert len(gateway.commands) == 1, "jamais de second envoi"


async def test_command_is_never_sent_twice(live_settings: Settings, gateway: FakeGateway) -> None:
    """L'application officielle reprend la session alors que MG a déjà accepté la commande."""
    async with running_app(live_settings) as client:
        services_of(client).commands._verify_delays = (0.0,)
        await login_live(client, live_settings)
        await connect_account(client)
        gateway.takeover_after_control = True
        horn = await run_command(client, "find_car", horn=True)
        assert len(gateway.commands) == 1, "un seul coup de klaxon"
        assert horn["status"] == "unconfirmed", "son effet n'est pas observable"

        gateway.takeover_after_control = True
        unlock = await run_command(client, "unlock")
        assert len(gateway.commands) == 2
        assert unlock["status"] == "confirmed", "l'état relu le prouve"


@pytest.mark.parametrize("age", [120, 7200])
async def test_old_state_confirms_nothing(
    live_settings: Settings, gateway: FakeGateway, age: int
) -> None:
    """L'ordre se perd et MG rend un état d'avant, où la voiture était verrouillée."""
    async with running_app(live_settings) as client:
        services_of(client).commands._verify_delays = (0.0, 0.0)
        await login_live(client, live_settings)
        gateway.status["lockStatus"] = 0
        await connect_account(client)
        gateway.ignore_commands = gateway.control_reply_empty = True
        gateway.stale_live = (age, {"lockStatus": 1})
        command = await run_command(client, "lock")
        assert command["status"] != "confirmed"
        values = (await client.get("/api/vehicle")).json()["vehicle"]["values"]
        assert values["locked"] is False


async def test_database_outage_does_not_block_the_next_commands(
    live_settings: Settings, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        commands = services_of(client).commands
        working = commands._sessions
        uses = 0

        def broken() -> Any:
            nonlocal uses
            uses += 1
            if uses > 1:  # la base tombe juste après « envoyée »
                raise ConnectionError("base coupée")
            return working()

        monkeypatch.setattr(commands, "_sessions", broken)
        body = {"type": "lock", "confirmed": True, "idempotency_key": "base-coupee"}
        lost = (await send(client, "POST", "/api/commands", body)).json()
        task = next(iter(commands._tasks.values()))
        assert task is not None
        await task
        monkeypatch.setattr(commands, "_sessions", working)

        assert (await run_command(client, "lock"))["status"] == "confirmed"
        command = (await client.get(f"/api/commands/{lost['id']}")).json()
        assert command["status"] == "unconfirmed"


async def test_mg3_does_not_offer_front_defrost(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        dashboard = await connect_account(client)
        (climate,) = (c for c in dashboard["vehicle"]["commands"] if c["type"] == "climate_start")
        assert climate["modes"] == ["heat", "cool", "fan"]
        body = {
            "type": "climate_start",
            "params": {"mode": "defrost"},
            "confirmed": True,
            "idempotency_key": "degivrage",
        }
        response = await send(client, "POST", "/api/commands", body)
        assert response.json()["error"]["code"] == "command_unavailable"
        assert gateway.commands == []


async def test_refused_command_fails(live_settings: Settings, gateway: FakeGateway) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        gateway.refuse_code = 8
        gateway.refuse_message = "The vehicle is not locked"
        command = await run_command(client, "climate_start", mode="fan")
        assert command["status"] == "failed"
        assert "verrouillée" in command["detail"]


async def test_find_car_is_received_not_confirmed(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        command = await run_command(client, "find_car", horn=False)
        assert command["status"] == "received"


async def test_partial_cache_keeps_known_doors(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    """Le cache ignore les portes : leur dernier état connu reste, avec sa date."""
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        before = await connect_account(client)
        gateway.status["mileage"] += 124
        gateway.status["fuelLevelPrc"] = 74
        gateway.status_time += 1
        await asyncio.sleep(1.1)
        await services_of(client).vehicles.sync(live=False, user_initiated=False)
        after = (await client.get("/api/vehicle")).json()["vehicle"]
        assert after["values"]["odometer_km"] == 2179.4
        assert after["values"]["door_driver"] is False
        assert after["doors_observed_at"] == before["vehicle"]["doors_observed_at"]
        trips = (await client.get("/api/trips")).json()
        assert [t["distance_km"] for t in trips] == [12.4]
        assert trips[0]["consumption"] is None


async def read_again(client: httpx.AsyncClient) -> dict[str, Any]:
    await asyncio.sleep(1.05)  # MG date à la seconde
    await services_of(client).vehicles.sync(live=True, user_initiated=True)
    vehicle: dict[str, Any] = (await client.get("/api/vehicle")).json()["vehicle"]["values"]
    return vehicle


@pytest.mark.parametrize("wrong", [65535, 999_990])
async def test_one_wrong_odometer_does_not_freeze_the_car(
    live_settings: Settings, gateway: FakeGateway, wrong: int
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        real = gateway.status["mileage"]
        gateway.status |= {"mileage": wrong, "fuelLevelPrc": 0}
        values = await read_again(client)
        assert (values["odometer_km"], values["fuel_pct"]) == (real / 10, 76)

        gateway.status |= {"mileage": real + 50, "fuelLevelPrc": 75, "lockStatus": 0}
        values = await read_again(client)
        assert values["odometer_km"] == (real + 50) / 10
        assert values["locked"] is False
        trips = (await client.get("/api/trips")).json()
        assert [t["distance_km"] for t in trips] == [5.0], "aucun trajet fantôme"


async def test_repeated_odometer_becomes_the_reference(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    """La toute première lecture était fausse : les suivantes doivent finir par l'emporter."""
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        real = gateway.status["mileage"]
        gateway.status["mileage"] = 900_000
        await connect_account(client)
        gateway.status |= {"mileage": real, "lockStatus": 0}
        values = await read_again(client)
        assert values["locked"] is False, "l'état suit déjà"
        for _ in range(2):
            values = await read_again(client)
        assert values["odometer_km"] == real / 10
        assert (await client.get("/api/trips")).json() == []


async def test_simultaneous_readings_make_one_trip(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        vehicles = services_of(client).vehicles
        assert vehicles.provider is not None
        await asyncio.sleep(1.05)
        gateway.status["mileage"] += 80
        status = await vehicles.provider.read_live(user_initiated=True)
        await asyncio.gather(*(vehicles.record_status(status) for _ in range(5)))
        trips = (await client.get("/api/trips")).json()
        assert [t["distance_km"] for t in trips] == [8.0]


async def test_a_withdrawn_command_stays_in_the_history(demo_settings: Settings) -> None:
    """Le dégivrage arrière a été retiré : il ne part plus, mais ses essais restent lisibles."""
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        body = {"type": "rear_window_heat", "params": {"on": True}, "idempotency_key": "ancienne"}
        assert (await send(client, "POST", "/api/commands", body)).status_code == 422

        async with services_of(client).sessions() as db:
            vehicle = await services_of(client).vehicles.require_vehicle(db)
            user_id = await db.scalar(text("SELECT id FROM users"))
            db.add(
                Command(
                    vehicle_id=vehicle.id,
                    user_id=user_id,
                    idempotency_key="ancienne",
                    type="rear_window_heat",
                    params={"on": True},
                    status="unconfirmed",
                )
            )
            await db.commit()
        latest = (await client.get("/api/history?kind=command&limit=1")).json()[0]["command"]
        assert (latest["type"], latest["params"]) == ("rear_window_heat", {"on": True})


async def test_restart_keeps_account_and_closes_pending_commands(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        async with services_of(client).sessions() as db:
            vehicle = await services_of(client).vehicles.require_vehicle(db)
            user_id = await db.scalar(text("SELECT id FROM users"))
            db.add(
                Command(
                    vehicle_id=vehicle.id,
                    user_id=user_id,
                    idempotency_key="interrompue",
                    type="unlock",
                    status="sent",
                )
            )
            await db.commit()

    async with running_app(live_settings) as client:
        services = services_of(client)
        assert services.vehicles.provider is not None
        async with services.sessions() as db:
            row = await db.scalar(select(Command).where(Command.idempotency_key == "interrompue"))
            assert row is not None
            assert row.status == "unconfirmed"


async def test_unlocked_car_raises_one_alert(live_settings: Settings, gateway: FakeGateway) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        gateway.status["lockStatus"] = 0
        await connect_account(client)
        vehicles = services_of(client).vehicles
        real_clock = vehicles._clock
        from datetime import timedelta

        vehicles._clock = lambda: real_clock() + timedelta(minutes=18)
        for _ in range(3):
            await vehicles.tick()
        items = (await client.get("/api/notifications")).json()["items"]
        assert [i["type"] for i in items] == ["unlocked"]


async def test_daily_wake_spares_a_weak_battery(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        vehicles = services_of(client).vehicles
        async with services_of(client).sessions() as db:
            vehicle = await vehicles.require_vehicle(db)
            assert vehicles._should_wake(vehicle) is False, "déjà réveillée aujourd'hui"
            vehicle.last_live_at = None
            vehicles._last_wake_attempt = None
            assert vehicles._should_wake(vehicle) is True
            vehicle.state = {**vehicle.state, "aux_battery_v": {"v": 12.0, "at": "x"}}
            assert vehicles._should_wake(vehicle) is False


async def test_health_sees_a_stopped_loop(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        services = services_of(client)
        assert (await client.get("/api/health")).json() == {"status": "ok", "mode": "demo"}
        assert (await client.head("/api/health")).status_code == 200
        await services.scheduler.stop()
        stopped = await client.get("/api/health")
        assert (stopped.status_code, stopped.json()["status"]) == (503, "background_stopped")
        services.scheduler.start()
        await asyncio.sleep(0)
        assert (await client.get("/api/health")).status_code == 200

        def unreachable() -> None:
            raise OSError("base coupée")

        services.engine = SimpleNamespace(connect=unreachable, dispose=services.engine.dispose)  # type: ignore[assignment]
        broken = await client.get("/api/health")
        assert (broken.status_code, broken.json()["status"]) == (503, "database_unavailable")


async def test_slow_push_service_does_not_slow_the_api(
    demo_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        notifier = services_of(client).notifier
        async with services_of(client).sessions() as db:
            user_id = await db.scalar(text("SELECT id FROM users"))
            endpoint = "https://web.push.apple.com/lent"
            db.add(PushSubscription(user_id=user_id, endpoint=endpoint, p256dh="a", auth="b"))
            await db.commit()
        monkeypatch.setattr(notifier, "_send", lambda *_: time.sleep(0.2) or 201)
        burst = [
            asyncio.create_task(notifier.push(title="a", body="b", url="/", tag="t"))
            for _ in range(12)
        ]
        await asyncio.sleep(0.1)
        started = time.perf_counter()
        for _ in range(5):
            assert (await client.get("/api/vehicle")).status_code == 200
        assert time.perf_counter() - started < 1
        assert await asyncio.gather(*burst) == [1] * 12


async def test_stopping_waits_for_the_command(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        body = {"type": "lock", "idempotency_key": "avant-arret"}
        await send(client, "POST", "/api/commands", body)
        services = services_of(client)
        await services.commands.shutdown()
        async with services.sessions() as db:
            row = await db.scalar(
                select(Command.status).where(Command.idempotency_key == "avant-arret")
            )
        assert row == "confirmed"


async def test_unstorable_text_is_refused_cleanly(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        wrong = b'"a\\u0000b@example.com"'
        half = b'"motdepasse\\ud800long"'
        for url, body in (
            ("/api/auth/login", b'{"email":' + wrong + b',"password":"x"}'),
            ("/api/auth/login", b'{"email":"a@example.com","password":' + half + b"}"),
            ("/api/auth/password", b'{"current_password":' + half + b',"new_password":"x"}'),
        ):
            headers = {**WRITE_HEADERS, "Content-Type": "application/json"}
            response = await client.post(url, content=body, headers=headers)
            assert response.status_code == 422, (url, response.text)
        assert (await client.get("/api/commands/by-key/a%00bcdefgh")).status_code == 422


async def test_crash_keeps_security_headers(
    demo_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        monkeypatch.setattr(services_of(client).vehicles, "connection", None)
        transport = httpx.ASGITransport(app=client.app, raise_app_exceptions=False)  # type: ignore[attr-defined]
        async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as raw:
            response = await raw.get("/api/vehicle", cookies=dict(client.cookies))
        assert response.status_code == 500
        assert response.headers["cache-control"] == "no-store"
        assert "default-src 'self'" in response.headers["content-security-policy"]


async def test_vin_fingerprint_is_keyed_and_survives_a_new_key(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async def fingerprints(client: httpx.AsyncClient) -> list[tuple[int, str]]:
        async with services_of(client).sessions() as db:
            rows = await db.execute(select(Vehicle.id, Vehicle.vin_hash))
            return [(row.id, row.vin_hash) for row in rows]

    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        ((vehicle_id, first),) = await fingerprints(client)
        assert first != sha256_hex(VIN)
        assert (await send(client, "DELETE", "/api/settings/saic")).status_code == 204
    changed = live_settings.model_copy(update={"master_key": SecretStr(generate_master_key())})
    async with running_app(changed) as client:
        body = {"email": OWNER, "password": OWNER_PASSWORD}
        await send(client, "POST", "/api/auth/login", body)
        await connect_account(client)
        ((same_id, second),) = await fingerprints(client)
        assert same_id == vehicle_id, "l'historique reste attaché à la même voiture"
        assert second != first


async def test_password_can_protect_unlocking(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        preferences = "/api/settings/preferences"
        await send(client, "PATCH", preferences, {"ask_password": True})

        async def unlock() -> httpx.Response:
            body = {"type": "unlock", "confirmed": True, "idempotency_key": uuid.uuid4().hex}
            return await send(client, "POST", "/api/commands", body)

        assert (await unlock()).json()["error"]["code"] == "password_required"
        for method, url, body in (
            ("PATCH", preferences, {"ask_password": False}),
            ("DELETE", "/api/settings/saic", None),
        ):
            refused = await send(client, method, url, body)
            assert refused.json()["error"]["code"] == "password_required"
        assert gateway.commands == []
        assert (await run_command(client, "lock"))["status"] == "confirmed", "jamais protégé"

        wrong = await send(client, "POST", "/api/auth/confirm", {"password": "mauvais"})
        assert (wrong.status_code, wrong.json()["error"]["code"]) == (422, "wrong_password")
        right = await send(client, "POST", "/api/auth/confirm", {"password": OWNER_PASSWORD})
        assert right.status_code == 204
        assert (await unlock()).status_code == 202
