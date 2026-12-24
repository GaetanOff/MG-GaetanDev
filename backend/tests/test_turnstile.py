"""Cloudflare Turnstile, contre un service de vérification simulé à jetons uniques."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from pydantic import ValidationError

from mgc.core.config import Settings
from tests.conftest import running_app
from tests.fake_gateway import TURNSTILE_SECRET, FakeGateway
from tests.test_api import OWNER, OWNER_PASSWORD, create_owner, send

SITE_KEY = "cle-publique"


@pytest.fixture
def protected_settings(live_settings: Settings, gateway: FakeGateway) -> Settings:
    return Settings(
        _env_file=None,
        **{
            **live_settings.model_dump(),
            "turnstile_site_key": SITE_KEY,
            "turnstile_secret_key": TURNSTILE_SECRET,
            "turnstile_verify_url": gateway.turnstile_url,
        },
    )


@pytest.fixture
async def client(protected_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    async with running_app(protected_settings) as client:
        await create_owner(protected_settings)
        yield client


async def login(
    client: httpx.AsyncClient, token: str | None = None, password: str = OWNER_PASSWORD
) -> httpx.Response:
    body: dict[str, str] = {"email": OWNER, "password": password}
    if token is not None:
        body["turnstile_token"] = token
    return await send(client, "POST", "/api/auth/login", body)


def error_code(response: httpx.Response) -> str:
    code: str = response.json()["error"]["code"]
    return code


def test_both_keys_are_required_together() -> None:
    for name in ("turnstile_site_key", "turnstile_secret_key"):
        with pytest.raises(ValidationError, match="TURNSTILE"):
            Settings(_env_file=None, **{name: "seule"})  # type: ignore[arg-type]


async def test_login_needs_a_valid_token(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/auth/status")).json()["turnstile_site_key"] == SITE_KEY
    for token in (None, "", "invente"):
        response = await login(client, token)
        assert (response.status_code, error_code(response)) == (403, "turnstile_rejected")
    assert (await login(client, "jeton-1")).status_code == 200


async def test_a_token_is_used_only_once(client: httpx.AsyncClient) -> None:
    assert (await login(client, "jeton-1", password="mauvais")).status_code == 401
    assert error_code(await login(client, "jeton-1")) == "turnstile_rejected"
    assert (await login(client, "jeton-2")).status_code == 200


async def test_robots_cannot_lock_the_owner_out(client: httpx.AsyncClient) -> None:
    """Sans jeton valide, les essais ne comptent pas contre le compte visé."""
    for _ in range(8):
        assert (await login(client, "invente", password="mauvais")).status_code == 403
    assert (await login(client, "jeton-1")).status_code == 200


async def test_login_is_refused_when_cloudflare_is_down(
    client: httpx.AsyncClient, gateway: FakeGateway
) -> None:
    gateway.turnstile_down = True
    response = await login(client, "jeton-1")
    assert (response.status_code, error_code(response)) == (503, "turnstile_unavailable")


async def test_wrong_secret_is_reported(protected_settings: Settings) -> None:
    settings = Settings(
        _env_file=None, **{**protected_settings.model_dump(), "turnstile_secret_key": "fausse"}
    )
    async with running_app(settings) as client:
        await create_owner(settings)
        assert error_code(await login(client, "jeton-1")) == "turnstile_misconfigured"


async def test_secrets_stay_on_the_server(
    protected_settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    async with running_app(protected_settings) as client:
        await create_owner(protected_settings)
        await login(client, "jeton-confidentiel", password="mauvais")
        await login(client, "invente-confidentiel")
        assert TURNSTILE_SECRET not in (await client.get("/api/auth/status")).text
    logs = capsys.readouterr().out
    assert "turnstile_rejected" in logs
    for secret in (TURNSTILE_SECRET, "confidentiel"):
        assert secret not in logs


async def test_cloudflare_is_allowed_when_enabled(client: httpx.AsyncClient) -> None:
    policy = (await client.get("/api/health")).headers["content-security-policy"]
    scripts = "https://static.cloudflareinsights.com https://challenges.cloudflare.com"
    assert f"script-src 'self' {scripts};" in policy
    assert "frame-src https://challenges.cloudflare.com" in policy


async def test_disabled_by_default(live_settings: Settings) -> None:
    async with running_app(live_settings) as client:
        await create_owner(live_settings)
        assert (await client.get("/api/auth/status")).json()["turnstile_site_key"] is None
        policy = (await client.get("/api/health")).headers["content-security-policy"]
        assert "challenges.cloudflare.com" not in policy
        assert (await login(client)).status_code == 200


async def test_demo_is_protected_too(demo_settings: Settings, gateway: FakeGateway) -> None:
    settings = Settings(
        _env_file=None,
        **{
            **demo_settings.model_dump(),
            "turnstile_site_key": SITE_KEY,
            "turnstile_secret_key": TURNSTILE_SECRET,
            "turnstile_verify_url": gateway.turnstile_url,
        },
    )
    async with running_app(settings) as client:
        assert (await send(client, "POST", "/api/auth/demo")).status_code == 403
        body = {"turnstile_token": "jeton-1"}
        assert (await send(client, "POST", "/api/auth/demo", body)).status_code == 200
