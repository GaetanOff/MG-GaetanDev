"""Raccourcis Siri, contre la passerelle MG simulée."""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy import text

from mgc.core.config import Settings
from tests.conftest import running_app
from tests.fake_gateway import FakeGateway
from tests.test_api import OWNER_PASSWORD, connect_account, login_live, send, services_of

KEYS = "/api/settings/shortcuts"


async def create_key(
    client: httpx.AsyncClient, actions: list[str], password: str = OWNER_PASSWORD
) -> httpx.Response:
    body = {"name": "iPhone", "actions": actions, "password": password}
    return await send(client, "POST", KEYS, body)


async def new_key(client: httpx.AsyncClient, *actions: str) -> str:
    response = await create_key(client, list(actions))
    assert response.status_code == 201, response.text
    token: str = response.json()["token"]
    return token


def siri(token: str) -> dict[str, str]:
    """Ce qu'envoie l'app Raccourcis : la clé, ni cookie, ni en-tête de l'application."""
    return {"Authorization": f"Bearer {token}"}


async def shortcut(
    client: httpx.AsyncClient, method: str, path: str, token: str | None
) -> httpx.Response:
    headers = siri(token) if token else {}
    # Un autre client : le cookie de session de l'application ne doit rien ouvrir ici.
    async with httpx.AsyncClient(
        transport=client._transport,
        base_url=str(client.base_url),
    ) as bare:
        return await bare.request(method, f"/api/shortcuts{path}", headers=headers)


async def test_a_key_is_shown_once_and_stored_as_a_fingerprint(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        wrong = await create_key(client, ["read"], password="mauvais")
        assert wrong.json()["error"]["code"] == "wrong_password"

        response = await create_key(client, ["lock", "read", "read"])
        created: dict[str, Any] = response.json()
        token = created["token"]
        assert token.startswith("mgc_") and len(token) >= 46
        assert created["key"]["actions"] == ["read", "lock"]
        listed = (await client.get(KEYS)).json()
        assert [k["id"] for k in listed] == [created["key"]["id"]]
        assert token not in str(listed)
        async with services_of(client).engine.connect() as connection:
            stored = str((await connection.execute(text("SELECT * FROM shortcut_keys"))).all())
        assert token not in stored

        for wrong_body in ({"actions": []}, {"actions": ["drive"]}, {"name": ""}):
            body = {"name": "iPhone", "actions": ["read"], "password": OWNER_PASSWORD}
            assert (await send(client, "POST", KEYS, {**body, **wrong_body})).status_code == 422


async def test_siri_reads_the_car_aloud(live_settings: Settings, gateway: FakeGateway) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        token = await new_key(client, "read")

        status = await shortcut(client, "GET", "/status", token)
        assert status.status_code == 200
        assert status.headers["content-type"].startswith("text/plain")
        spoken = "La voiture est verrouillée. Carburant : 76 %, environ 643 km d'autonomie."
        assert status.text.startswith(spoken)
        assert "Relevé" in status.text

        location = await shortcut(client, "GET", "/location", token)
        assert location.text.startswith("https://maps.apple.com/?ll=")

        last_used = (await client.get(KEYS)).json()[0]["last_used_at"]
        assert last_used is not None


async def test_a_key_does_only_what_it_was_given(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        token = await new_key(client, "read", "lock")

        locked = await shortcut(client, "POST", "/commands/lock", token)
        assert (locked.status_code, locked.text) == (200, "La voiture est verrouillée.")
        history = (await client.get("/api/history?kind=command")).json()
        assert history[0]["command"]["source"] == "shortcut"

        for name in ("unlock", "heat", "horn"):
            refused = await shortcut(client, "POST", f"/commands/{name}", token)
            assert (refused.status_code, refused.text) == (
                403,
                "Cette clé ne permet pas cette action.",
            ), name
        unknown = await shortcut(client, "POST", "/commands/drive", token)
        assert (unknown.status_code, unknown.text) == (404, "Commande inconnue.")
        assert [c["type"] for c in gateway.commands] == ["1"]


async def test_password_protection_covers_shortcuts(
    live_settings: Settings, gateway: FakeGateway
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        token = await new_key(client, "unlock")
        await send(client, "PATCH", "/api/settings/preferences", {"ask_password": True})
        refused = await shortcut(client, "POST", "/commands/unlock", token)
        assert refused.status_code == 403
        assert "mot de passe" in refused.text
        assert gateway.commands == []


async def test_only_a_valid_key_opens_the_shortcuts(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        # Le cookie de l'application, même avec ses en-têtes, ne remplace pas la clé.
        with_cookie = await client.get("/api/shortcuts/status")
        assert with_cookie.status_code == 401
        assert with_cookie.headers["content-type"].startswith("text/plain")
        for token in (None, "mgc_inventee", "autre-chose", "mgc_" + "x" * 200):
            assert (await shortcut(client, "GET", "/status", token)).status_code == 401

        token = await new_key(client, "read")
        key_id = (await client.get(KEYS)).json()[0]["id"]
        assert (await send(client, "DELETE", f"{KEYS}/{key_id}")).status_code == 204
        revoked = await shortcut(client, "GET", "/status", token)
        assert revoked.status_code == 401
        assert "réglages" in revoked.text


async def test_changing_the_password_removes_the_keys(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await connect_account(client)
        token = await new_key(client, "read")
        body = {"current_password": OWNER_PASSWORD, "new_password": "un-autre-mot-de-passe-long"}
        assert (await send(client, "POST", "/api/auth/password", body)).status_code == 204
        assert (await client.get(KEYS)).json() == []
        assert (await shortcut(client, "GET", "/status", token)).status_code == 401


async def test_guessing_keys_is_capped(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        statuses = [
            (await shortcut(client, "GET", "/status", f"mgc_essai{n}")).status_code
            for n in range(25)
        ]
        assert statuses[:20] == [401] * 20
        assert statuses[-1] == 429


async def test_shortcut_routes_exist_only_with_a_real_car(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        assert (await client.get(KEYS)).status_code == 404
        assert (await shortcut(client, "GET", "/status", "mgc_x")).status_code == 404
