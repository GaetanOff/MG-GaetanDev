"""Validation en deux étapes par application d'authentification."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

import mgc.cli
from mgc.auth import totp
from mgc.core.config import Settings
from mgc.core.crypto import generate_master_key
from tests.conftest import running_app
from tests.test_api import OWNER, OWNER_PASSWORD, login_live, send

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize(
    ("seconds", "code"),
    [(59, "287082"), (1111111109, "081804"), (1234567890, "005924"), (2000000000, "279037")],
)
def test_codes_follow_the_standard(seconds: int, code: str) -> None:
    """Valeurs de référence de la RFC 6238 : toute application donnera les mêmes."""
    at = datetime.fromtimestamp(seconds, tz=UTC)
    assert totp.matching_step(RFC_SECRET, code, at, after=None) == seconds // 30


def test_a_code_is_accepted_once_and_tolerates_a_slow_phone() -> None:
    now = datetime(2026, 12, 17, 12, 0, 10, tzinfo=UTC)
    step = totp.current_step(now)
    previous = totp._code(RFC_SECRET, step - 1)
    assert totp.matching_step(RFC_SECRET, previous, now, after=None) == step - 1
    assert totp.matching_step(RFC_SECRET, previous, now, after=step - 1) is None, "rejoué"
    stale = totp._code(RFC_SECRET, step - 3)
    assert totp.matching_step(RFC_SECRET, stale, now, after=None) is None
    assert totp.matching_step(RFC_SECRET, "12 34 5", now, after=None) is None


def test_qr_code_carries_what_the_apps_expect() -> None:
    uri = totp.provisioning_uri("ABC", "vous@exemple.fr")
    assert uri.startswith("otpauth://totp/MG%20Companion:vous@exemple.fr?secret=ABC&")
    assert "issuer=MG+Companion" in uri and "digits=6" in uri and "period=30" in uri
    assert totp.qr_code(uri).startswith("data:image/svg+xml")


def code_for(setup: dict[str, Any], shift: int = 0) -> str:
    now = datetime.now(tz=UTC) + timedelta(seconds=30 * shift)
    return totp._code(setup["secret"], totp.current_step(now))


async def enable_totp(client: httpx.AsyncClient) -> tuple[dict[str, Any], list[str]]:
    setup = (
        await send(client, "POST", "/api/auth/totp/setup", {"password": OWNER_PASSWORD})
    ).json()
    assert setup["uri"].startswith("otpauth://totp/")
    enabled = await send(client, "POST", "/api/auth/totp/enable", {"code": code_for(setup)})
    assert enabled.status_code == 200, enabled.text
    codes: list[str] = enabled.json()["recovery_codes"]
    return setup, codes


async def password_step(client: httpx.AsyncClient) -> str:
    reply = await send(
        client, "POST", "/api/auth/login", {"email": OWNER, "password": OWNER_PASSWORD}
    )
    assert reply.status_code == 200
    body = reply.json()
    assert body["totp_required"] is True and "email" not in body
    assert "mgc_session" not in reply.headers.get("set-cookie", ""), "pas encore de session"
    challenge: str = body["challenge"]
    return challenge


async def test_login_asks_for_the_code_once_enabled(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        assert (await client.get("/api/auth/totp")).json() == {
            "enabled": False,
            "recovery_codes_left": 0,
        }
        setup, codes = await enable_totp(client)
        assert len(codes) == 10 and len(set(codes)) == 10
        assert (await client.get("/api/auth/totp")).json()["enabled"] is True
        # Le secret est chiffré, jamais en clair dans la base.
        async with client.app.state.services.sessions() as db:  # type: ignore[attr-defined]
            from sqlalchemy import text

            stored = str((await db.execute(text("SELECT * FROM users"))).all())
            assert setup["secret"] not in stored
            assert codes[0] not in stored

        await send(client, "POST", "/api/auth/logout")
        challenge = await password_step(client)
        assert (await client.get("/api/auth/me")).status_code == 401
        wrong = await send(
            client, "POST", "/api/auth/login/totp", {"challenge": challenge, "code": "000000"}
        )
        assert wrong.json()["error"]["code"] == "wrong_code"
        right = {"challenge": challenge, "code": code_for(setup, 1)}
        assert (await send(client, "POST", "/api/auth/login/totp", right)).status_code == 200
        assert (await client.get("/api/auth/me")).json()["email"] == OWNER

        # Le même code ne rouvre pas une seconde session.
        await send(client, "POST", "/api/auth/logout")
        challenge = await password_step(client)
        replay = await send(
            client, "POST", "/api/auth/login/totp", {**right, "challenge": challenge}
        )
        assert replay.json()["error"]["code"] == "wrong_code"


async def test_recovery_code_works_once(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        _, codes = await enable_totp(client)
        await send(client, "POST", "/api/auth/logout")
        spoken = codes[0].upper().replace("-", " ")
        challenge = await password_step(client)
        body = {"challenge": challenge, "code": spoken}
        assert (await send(client, "POST", "/api/auth/login/totp", body)).status_code == 200
        assert (await client.get("/api/auth/totp")).json()["recovery_codes_left"] == 9

        await send(client, "POST", "/api/auth/logout")
        challenge = await password_step(client)
        again = await send(
            client, "POST", "/api/auth/login/totp", {"challenge": challenge, "code": codes[0]}
        )
        assert again.json()["error"]["code"] == "wrong_code"


async def test_guessing_the_code_is_cut_short(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        setup, _ = await enable_totp(client)
        await send(client, "POST", "/api/auth/logout")
        challenge = await password_step(client)
        replies = [
            await send(
                client, "POST", "/api/auth/login/totp", {"challenge": challenge, "code": f"{n:06d}"}
            )
            for n in range(7)
        ]
        assert [r.status_code for r in replies[:5]] == [422] * 5
        assert replies[5].status_code in (401, 429)
        late = {"challenge": challenge, "code": code_for(setup)}
        assert (await send(client, "POST", "/api/auth/login/totp", late)).status_code != 200


async def test_enabling_needs_a_right_code_and_closes_other_devices(
    live_settings: Settings,
) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        other = httpx.AsyncClient(transport=client._transport, base_url=str(client.base_url))
        await send(other, "POST", "/api/auth/login", {"email": OWNER, "password": OWNER_PASSWORD})
        assert (await other.get("/api/auth/me")).status_code == 200

        wrong = await send(client, "POST", "/api/auth/totp/setup", {"password": "mauvais"})
        assert wrong.json()["error"]["code"] == "wrong_password"
        setup = (
            await send(client, "POST", "/api/auth/totp/setup", {"password": OWNER_PASSWORD})
        ).json()
        refused = await send(client, "POST", "/api/auth/totp/enable", {"code": "000000"})
        assert refused.json()["error"]["code"] == "wrong_code"
        assert (await client.get("/api/auth/totp")).json()["enabled"] is False
        await send(client, "POST", "/api/auth/totp/enable", {"code": code_for(setup)})
        assert (await other.get("/api/auth/me")).status_code == 401
        assert (await client.get("/api/auth/me")).status_code == 200
        await other.aclose()


async def test_disabling_needs_password_and_code(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        setup, codes = await enable_totp(client)
        no_code = {"password": OWNER_PASSWORD, "code": "000000"}
        assert (await send(client, "POST", "/api/auth/totp/disable", no_code)).status_code == 422
        bad_password = {"password": "mauvais", "code": codes[1]}
        assert (
            await send(client, "POST", "/api/auth/totp/disable", bad_password)
        ).status_code == 422
        right = {"password": OWNER_PASSWORD, "code": code_for(setup, 1)}
        assert (await send(client, "POST", "/api/auth/totp/disable", right)).status_code == 204
        assert (await client.get("/api/auth/totp")).json()["enabled"] is False
        await send(client, "POST", "/api/auth/logout")
        direct = {"email": OWNER, "password": OWNER_PASSWORD}
        assert "email" in (await send(client, "POST", "/api/auth/login", direct)).json()


async def test_lost_phone_is_unlocked_from_the_server(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        await enable_totp(client)
        original = mgc.cli.get_settings
        mgc.cli.get_settings = lambda: live_settings  # type: ignore[assignment]
        try:
            await mgc.cli._disable_2fa(OWNER)
        finally:
            mgc.cli.get_settings = original
        await send(client, "POST", "/api/auth/logout")
        direct = {"email": OWNER, "password": OWNER_PASSWORD}
        assert "email" in (await send(client, "POST", "/api/auth/login", direct)).json()


async def test_demo_has_no_second_factor(demo_settings: Settings) -> None:
    async with running_app(demo_settings) as client:
        await send(client, "POST", "/api/auth/demo")
        assert (await client.get("/api/auth/totp")).status_code == 404


async def test_a_new_master_key_leaves_a_way_in(live_settings: Settings) -> None:
    """Clé changée sans désactiver : un code de secours ouvre encore, et le message guide."""
    async with running_app(live_settings) as client:
        await login_live(client, live_settings)
        setup, codes = await enable_totp(client)
    changed = live_settings.model_copy(update={"master_key": SecretStr(generate_master_key())})
    async with running_app(changed) as client:
        challenge = await password_step(client)
        body = {"challenge": challenge, "code": code_for(setup)}
        refused = await send(client, "POST", "/api/auth/login/totp", body)
        assert refused.status_code == 503
        assert "mgc disable-2fa" in refused.json()["error"]["message"]
        rescue = {"challenge": challenge, "code": codes[0]}
        assert (await send(client, "POST", "/api/auth/login/totp", rescue)).status_code == 200
