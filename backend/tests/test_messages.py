"""Messages de MG : démarrages et alertes."""

from __future__ import annotations

import asyncio
import re
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from saic_ismart_client_ng.api.message import MessageEntity
from sqlalchemy import func, select

from mgc.core.config import Settings
from mgc.notifications.models import Event
from mgc.providers.base import ServiceDown
from mgc.providers.saic.mapper import to_message
from mgc.providers.saic.provider import SaicVehicleProvider
from mgc.providers.saic.session import SaicCredentials, SaicSession
from mgc.vehicle.domain import MessageKind
from tests.conftest import running_app
from tests.fake_gateway import PASSWORD, USERNAME, FakeGateway
from tests.test_api import connect_account, login_live, send, services_of

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


async def notifications(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = (await client.get("/api/notifications")).json()["items"]
    return items


async def journal(client: httpx.AsyncClient, kind: str | None = None) -> list[dict[str, Any]]:
    params = {"kind": kind} if kind else {}
    entries: list[dict[str, Any]] = (await client.get("/api/history", params=params)).json()
    return entries


def test_server_time_is_central_european() -> None:
    """Exemple réel, relevé par les auteurs du client SAIC."""
    message = to_message(
        MessageEntity(
            messageId=22233425,
            messageType="323",
            messageTime="21-01-2024 17:42:14",
            title="Vehicle Start",
        ),
        now=NOW,
    )
    assert message is not None
    assert message.id == "22233425"
    assert message.kind is MessageKind.START
    assert message.sent_at == datetime(2024, 1, 21, 16, 42, 14, tzinfo=UTC)


@pytest.mark.parametrize("now_utc", ["00:21", "01:21"])
def test_repeated_hour_in_october(now_utc: str) -> None:
    """2 h 20 existe deux fois le 25 octobre 2026 : un démarrage récent doit rester récent."""
    now = datetime.fromisoformat(f"2026-10-25T{now_utc}:00+00:00")
    message = to_message(
        MessageEntity(messageId=1, messageType="323", messageTime="25-10-2026 02:20:00"), now=now
    )
    assert message is not None
    assert now - message.sent_at == timedelta(minutes=1)


def test_unknown_types_are_alerts_not_dropped() -> None:
    message = to_message(
        MessageEntity(messageId="x", messageType="801", title="Electric power steering warning"),
        now=NOW,
    )
    assert message is not None
    assert message.kind is MessageKind.ALARM
    assert message.sent_at == NOW
    assert to_message(MessageEntity(title="sans identifiant"), now=NOW) is None


def test_message_pace_is_bounded() -> None:
    assert Settings(_env_file=None, saic_message_poll_seconds=0).saic_message_poll_seconds == 0
    with pytest.raises(ValidationError):
        Settings(_env_file=None, saic_message_poll_seconds=5)


async def test_paging_stops_at_the_last_known_message(gateway: FakeGateway) -> None:
    session = SaicSession(SaicCredentials(USERNAME, PASSWORD), base_uri=gateway.base_uri)
    provider = SaicVehicleProvider(session)
    for index in range(14):
        gateway.post_message("801", f"Défaut {index}", minutes_ago=20 - index)
    assert len(await provider.read_messages(until_id=None)) == 10, "première relève : une page"

    gateway.message_reads = 0
    known = str(gateway.messages[12]["messageId"])
    found = await provider.read_messages(until_id=known)
    assert [m.title for m in found] == [f"Défaut {i}" for i in range(13, 1, -1)]
    assert gateway.message_reads == 2

    gateway.message_reads = 0
    newest = str(gateway.messages[0]["messageId"])
    assert await provider.read_messages(until_id=newest) == []
    assert gateway.message_reads == 1, "une seule requête quand rien n'est nouveau"
    await session.close()


async def test_old_messages_are_kept_without_notifying(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        gateway.post_message("801", "Tire pressure warning", minutes_ago=90)
        await login_live(client, live_settings)
        await connect_account(client)
        await services_of(client).messages.check()
        assert await notifications(client) == []
        (entry,) = await journal(client, "event")
        assert "Tire pressure warning" in entry["event"]["body"]


async def test_start_and_alarm_notify_once(live_settings: Settings, gateway: FakeGateway) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        watcher = services_of(client).messages
        await watcher.check()
        live_reads = gateway.live_reads

        gateway.post_message("323", "Vehicle Start")
        gateway.post_message("805", "Vehicle moved")
        for _ in range(3):
            await watcher.check()
        items = await notifications(client)
        assert [i["type"] for i in items] == ["alarm", "vehicle_start"]
        assert items[0]["body"] == "Signalé par MG : « Vehicle moved »."

        assert gateway.live_reads == live_reads, "la voiture n'est jamais réveillée"
        assert gateway.message_writes == 0, "les messages MG ne sont ni lus ni supprimés"


async def test_repeated_start_counts_once(live_settings: Settings, gateway: FakeGateway) -> None:
    """MG envoie parfois plusieurs messages, d'identifiants différents, pour un seul démarrage."""
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        watcher = services_of(client).messages
        await watcher.check()
        start = datetime.now(tz=UTC).replace(microsecond=0) - timedelta(minutes=5)

        async def starts() -> list[datetime]:
            await watcher.check()
            entries = [e for e in await journal(client, "event") if e["kind"] == "event"]
            assert len(await notifications(client)) == len(entries)
            return sorted(datetime.fromisoformat(e["at"]) for e in entries)

        for seconds in (0, 0, 3):
            gateway.post_message("323", "Vehicle Start", at=start + timedelta(seconds=seconds))
        assert await starts() == [start], "même lot"

        gateway.post_message("323", "Vehicle Start", at=start + timedelta(seconds=5))
        assert await starts() == [start], "lot suivant"
        async with services_of(client).sessions() as db:
            vehicle = await services_of(client).vehicles.require_vehicle(db)
            assert vehicle.last_message_id == str(gateway.messages[0]["messageId"])

        again = start + timedelta(minutes=1)
        gateway.post_message("323", "Vehicle Start", at=again)
        assert await starts() == [start, again], "deux vrais démarrages"


async def test_simultaneous_alarms_are_all_kept(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        watcher = services_of(client).messages
        await watcher.check()
        now = datetime.now(tz=UTC)
        gateway.post_message("323", "Vehicle Start", at=now)
        for title in ("Vehicle moved", "Vehicle moved", "Low battery"):
            gateway.post_message("805", title, at=now)
        await watcher.check()
        types = [i["type"] for i in await notifications(client)]
        assert sorted(types) == ["alarm", "alarm", "alarm", "vehicle_start"]


async def test_one_unreadable_message_does_not_hide_the_others(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        watcher = services_of(client).messages
        await watcher.check()
        gateway.post_message("805", "Vehicle moved")
        gateway.post_message("323", "Vehicle Start")
        gateway.messages[0]["messageType"] = 323  # en nombre, comme MG l'a déjà fait
        gateway.messages[0:0] = [{"messageId": ["?"], "title": 12}, "illisible", None]
        await watcher.check()
        types = {i["type"] for i in await notifications(client)}
        assert types == {"alarm", "vehicle_start"}


async def test_silent_mailbox_failure_is_reported_once(
    live_settings: Settings, gateway: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        provider = services_of(client).vehicles.provider

        async def broken(**_: Any) -> None:
            raise ServiceDown

        monkeypatch.setattr(provider, "read_messages", broken)
        for _ in range(40):
            await services_of(client).messages.check()
        (item,) = await notifications(client)
        assert item["title"] == "Alertes MG indisponibles"


async def test_long_interruption_loses_nothing(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        watcher = services_of(client).messages
        gateway.post_message("323", "Vehicle Start", minutes_ago=900)
        await watcher.check()
        gateway.post_message("805", "Alarme ancienne", minutes_ago=890)
        for index in range(60):
            gateway.post_message("323", "Vehicle Start", minutes_ago=800 - index)
        await watcher.check()
        (item,) = await notifications(client)
        assert "Alarme ancienne" in item["body"]
        async with services_of(client).sessions() as db:
            stored = await db.scalar(
                select(func.count()).select_from(Event).where(Event.external_id.is_not(None))
            )
        assert stored == 62

        gateway.message_reads = 0
        await watcher.check()
        assert gateway.message_reads == 1


async def test_deleted_marker_does_not_replay_old_alarms(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        for index in range(25):
            gateway.post_message("805", f"Ancienne {index}", minutes_ago=9000 - index * 100)
        await services_of(client).messages.check()
        del gateway.messages[0]
        await services_of(client).messages.check()
        assert await notifications(client) == []


async def test_preferences_silence_but_keep_history(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        await services_of(client).messages.check()
        await send(client, "PATCH", "/api/settings/preferences", {"notify_vehicle_start": False})
        gateway.post_message("323", "Vehicle Start")
        await services_of(client).messages.check()
        assert await notifications(client) == []
        assert [e["event"]["type"] for e in await journal(client, "event")] == ["vehicle_start"]


async def test_late_alarm_still_notifies_but_late_start_does_not(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    """Après une coupure, une alarme de la nuit compte encore. Un démarrage d'hier, non."""
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        await services_of(client).messages.check()
        gateway.post_message("323", "Vehicle Start", minutes_ago=200)
        gateway.post_message("805", "Vehicle moved", minutes_ago=190)
        await services_of(client).messages.check()
        (item,) = await notifications(client)
        assert item["type"] == "alarm"
        assert re.match(r"Signalé par MG à \d\d:\d\d : « Vehicle moved »", item["body"])


async def test_another_car_of_the_account_is_ignored(gateway: FakeGateway) -> None:
    session = SaicSession(SaicCredentials(USERNAME, PASSWORD), base_uri=gateway.base_uri)
    provider = SaicVehicleProvider(session)
    gateway.post_message("323", "Vehicle Start", vin="LSJWAUTREVOITURE1")
    gateway.post_message("323", "Vehicle Start")
    await provider.identify()
    provider._only_vehicle = False
    assert len(await provider.read_messages(until_id=None)) == 1
    await session.close()


async def test_official_app_keeps_the_session(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        gateway.official_app_logs_in()
        logins = gateway.logins
        for _ in range(3):
            await services_of(client).messages.check()
        assert gateway.logins == logins
        connection = (await client.get("/api/vehicle")).json()["connection"]
        assert connection["status"] == "paused"


async def test_start_message_gives_the_exact_departure(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        services = services_of(client)
        await login_live(client, live_settings)
        await connect_account(client)
        await services.messages.check()
        await asyncio.sleep(1.1)
        gateway.post_message("323", "Vehicle Start")
        departure = datetime.now(tz=UTC).replace(microsecond=0)
        await services.messages.check()
        await asyncio.sleep(1.1)
        gateway.status["mileage"] += 80
        gateway.status_time = int((datetime.now(tz=UTC)).timestamp())
        await services.vehicles.sync(live=False, user_initiated=False)

        (trip,) = (await client.get("/api/trips")).json()
        assert abs(datetime.fromisoformat(trip["started_at"]) - departure) <= timedelta(seconds=1)
        # Le trajet dit déjà que la voiture a démarré : le journal général ne le répète pas.
        assert [e["kind"] for e in await journal(client)] == ["trip"]
        assert [e["event"]["type"] for e in await journal(client, "event")] == ["vehicle_start"]


async def test_alarms_are_enabled_at_mg_and_read_back(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        before = (await client.get("/api/settings/alarms")).json()
        assert before == {"start": False, "fault": False, "motion": None}
        after = await send(client, "POST", "/api/settings/alarms")
        assert after.json() == {"start": True, "fault": True, "motion": None}
        zone = next(s for s in gateway.alarm_switches if s["alarmType"] == 2)
        assert zone["alarmSwitch"] == 1, "les réglages existants sont préservés"


async def test_demo_alarm(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        await services_of(client).messages.check()
        for scenario, type_ in (("started", "vehicle_start"), ("alarm", "alarm")):
            await send(client, "PUT", "/api/demo/scenario", {"scenario": scenario})
            assert (await notifications(client))[0]["type"] == type_
