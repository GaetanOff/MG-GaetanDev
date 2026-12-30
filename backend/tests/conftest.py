from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager

import httpx
import pytest
import tenacity
from alembic import command as alembic
from sqlalchemy import text
from sqlalchemy.engine import make_url

from mgc.auth import service as auth_service
from mgc.cli import alembic_config
from mgc.core import config
from mgc.core.config import AppMode, Settings
from mgc.core.crypto import generate_master_key
from mgc.core.db import build_engine
from mgc.main import create_app
from mgc.providers.demo.provider import DemoVehicleProvider
from tests.fake_gateway import FakeGateway

TEST_SERVER = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://mgc:mgc@127.0.0.1:5544/postgres"
)
ORIGIN = "http://localhost:8080"
WRITE_HEADERS = {"X-MGC-Request": "1", "Origin": ORIGIN}


async def _recreate_database(name: str) -> str:
    engine = build_engine(TEST_SERVER)
    async with engine.connect() as connection:
        await connection.execution_options(isolation_level="AUTOCOMMIT")
        await connection.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
        await connection.execute(text(f"CREATE DATABASE {name}"))
    await engine.dispose()
    return make_url(TEST_SERVER).set(database=name).render_as_string(hide_password=False)


async def fresh_database(name: str, revision: str = "head") -> str:
    """Base vide, construite par les migrations : elles sont donc testées à chaque passage."""
    import asyncio

    url = await _recreate_database(name)
    config.get_settings.cache_clear()
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    try:
        await asyncio.to_thread(alembic.upgrade, alembic_config(), revision)
    finally:
        config.get_settings.cache_clear()
        if previous is None:
            del os.environ["DATABASE_URL"]
        else:
            os.environ["DATABASE_URL"] = previous
    return url


@asynccontextmanager
async def running_app(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
            client.app = app  # type: ignore[attr-defined]
            yield client


@pytest.fixture(autouse=True)
def _no_real_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Les pauses ménagent la vraie voiture et les serveurs MG. Ici, tout est simulé.

    Le client SAIC attend 1 à 3 s avant de redemander une réponse, et la démo imite ce délai.
    Une connexion refusée attend aussi, contre la force brute : ce délai est testé à part.
    """
    monkeypatch.setattr(auth_service, "FAILURE_DELAY_SECONDS", (0.0, 0.0))
    wait_fixed = tenacity.wait_fixed
    monkeypatch.setattr(tenacity, "wait_fixed", lambda wait: wait_fixed(min(wait, 0.01)))
    defaults = DemoVehicleProvider.__init__.__kwdefaults__
    monkeypatch.setitem(defaults, "latency_seconds", 0.4)


@pytest.fixture
async def demo_settings() -> Settings:
    url = await fresh_database("mgc_test_demo")
    return Settings(_env_file=None, app_mode=AppMode.DEMO, database_url=url)


@pytest.fixture(scope="session")
def gateway_server() -> Iterator[FakeGateway]:
    server = FakeGateway()
    server.start()
    yield server
    server.stop()


@pytest.fixture
def gateway(gateway_server: FakeGateway) -> FakeGateway:
    gateway_server.reset()
    return gateway_server


@pytest.fixture
async def live_settings(gateway: FakeGateway) -> Settings:
    url = await fresh_database("mgc_test_live")
    return Settings(
        _env_file=None,
        app_mode=AppMode.LIVE,
        database_url=url,
        master_key=generate_master_key(),  # type: ignore[arg-type]
        saic_base_uri=gateway.base_uri,
    )
