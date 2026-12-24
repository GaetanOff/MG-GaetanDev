from __future__ import annotations

import base64
import json
import logging
import subprocess
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from mgc.auth.service import WeakPassword, hash_password
from mgc.core.config import AppMode, Settings, get_settings
from mgc.core.crypto import SecretBox, SecretDecryptionError, generate_master_key
from mgc.core.errors import TooManyRequests
from mgc.core.logging import JsonFormatter, configure_logging
from mgc.core.ratelimit import SlidingWindowLimiter
from mgc.notifications.service import is_allowed_push_endpoint
from mgc.services import Services, StartupError
from mgc.vehicle.alerts import evaluate
from tests.conftest import WRITE_HEADERS, running_app


def box() -> SecretBox:
    return SecretBox(base64.urlsafe_b64decode(generate_master_key()))


def test_secret_round_trip_is_never_deterministic() -> None:
    secrets = box()
    first = secrets.encrypt("motdepasse", context="a")
    assert first != secrets.encrypt("motdepasse", context="a")
    assert "motdepasse" not in first
    assert secrets.decrypt(first, context="a") == "motdepasse"


def test_secret_is_bound_to_key_and_usage() -> None:
    secrets = box()
    token = secrets.encrypt("motdepasse", context="saic.password")
    with pytest.raises(SecretDecryptionError):
        secrets.decrypt(token, context="saic.username")
    with pytest.raises(SecretDecryptionError):
        box().decrypt(token, context="saic.password")


def test_live_mode_requires_a_key_and_https() -> None:
    with pytest.raises(ValidationError, match="MASTER_KEY"):
        Settings(_env_file=None, app_mode=AppMode.LIVE)
    with pytest.raises(ValidationError, match="https"):
        Settings(
            _env_file=None,
            app_mode=AppMode.LIVE,
            master_key=generate_master_key(),  # type: ignore[arg-type]
            public_origin="http://mg.example.fr",
        )


def test_master_key_survives_a_lost_padding() -> None:
    key = generate_master_key()
    assert key.endswith("=")
    stripped = Settings(_env_file=None, master_key=key.rstrip("="))  # type: ignore[arg-type]
    assert stripped.master_key_bytes == base64.urlsafe_b64decode(key)


def test_configuration_errors_do_not_leak_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MASTER_KEY", "cle-trop-courte-mais-secrete")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://mgc:secret-de-base@db/x")
    get_settings.cache_clear()
    with pytest.raises(SystemExit) as caught:
        get_settings()
    get_settings.cache_clear()
    message = str(caught.value)
    assert "MASTER_KEY" in message
    assert "secret" not in message.replace("secrète", "")


def test_rate_limiter_releases_after_the_window() -> None:
    now = 0.0
    limiter = SlidingWindowLimiter(2, 60, clock=lambda: now)
    limiter.check("a")
    limiter.check("a")
    limiter.check("b")
    with pytest.raises(TooManyRequests):
        limiter.check("a")
    now = 61.0
    limiter.check("a")


def format_log(message: str, **extra: object) -> str:
    record = logging.LogRecord("test", logging.INFO, "", 0, message, (), None)
    vars(record).update(extra)
    return JsonFormatter().format(record)


@pytest.mark.parametrize(
    "secret",
    [
        "LSJWTESTMG3000001",
        "conducteur@example.com",
        "eyJhbGciOi.eyJzdWIiOi.abcdef123",
        '"access_token": "jeton-secret-1"',
        "password=MotDePasse2026",
        "blade-auth: jeton-secret-2",
        "lsjwtestmg3000001",
        "MASTER_KEY=clemaitresse",
        "POSTGRES_PASSWORD=motdebase",
        "Cookie: __Host-mgc_session=jeton",
        '"latitude": 44.8412',
    ],
)
def test_logs_hide_secrets(secret: str) -> None:
    value = secret.split(":")[-1].split("=")[-1].strip(' "')
    assert value not in format_log(f"échec avec {secret} fin")


def test_logs_hide_sensitive_fields() -> None:
    entry = json.loads(format_log("x", password="abc", latitude=44.8, status=200))
    assert entry["password"] == entry["latitude"] == "[masqué]"
    assert entry["status"] == 200


def test_logs_hide_nested_and_embedded_secrets() -> None:
    line = format_log(
        "postgresql://mgc:motdebase@db/x puis https://web.push.apple.com/abonnement-secret",
        payload={"password": "abc", "items": [{"vin": "x", "note": "LSJWTESTMG3000001"}]},
    )
    for secret in ("motdebase", "abonnement-secret", "abc", "LSJWTESTMG3000001"):
        assert secret not in line
    assert "0123456789abcdef0" not in format_log("0123456789abcdef0")


def test_saic_client_never_logs() -> None:
    configure_logging("DEBUG")
    logger = logging.getLogger("saic_ismart_client_ng.api.base")
    assert not logger.isEnabledFor(logging.CRITICAL)


@pytest.mark.parametrize(
    ("endpoint", "allowed"),
    [
        ("https://web.push.apple.com/abc", True),
        ("https://fcm.googleapis.com/fcm/send/abc", True),
        ("https://wns2-par02p.notify.windows.com/w/?token=a", True),
        ("http://web.push.apple.com/abc", False),
        ("https://web.push.apple.com.evil.test/abc", False),
        ("https://evil.test/web.push.apple.com", False),
        ("https://169.254.169.254/latest", False),
        ("https://web.push.apple.com:8443/abc", False),
        ("https://user@web.push.apple.com/abc", False),
        ("https://[invalide", False),
        ("https://127.0.0.1\\.push.apple.com/x", False),
        ("https://127.0.0.1%2f.push.apple.com/x", False),
        ("https://127.0.0.1#.push.apple.com/x", False),
        ("https://127.0.0.1 .push.apple.com/x", False),
        ("https:///web.push.apple.com/x", False),
    ],
)
def test_push_endpoints(endpoint: str, allowed: bool) -> None:
    assert is_allowed_push_endpoint(endpoint) is allowed


def test_demo_never_loads_the_saic_client() -> None:
    code = (
        "import sys\n"
        "from mgc.core.config import Settings\n"
        "from mgc.main import create_app\n"
        "import mgc.providers.demo.provider, mgc.providers.demo.seed\n"
        "create_app(Settings(_env_file=None))\n"
        "assert not [m for m in sys.modules if m.startswith('saic_ismart')]\n"
        "assert 'mgc.providers.saic.provider' not in sys.modules\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


async def test_database_belongs_to_one_mode(
    demo_settings: Settings, live_settings: Settings
) -> None:
    services = Services(demo_settings)
    await services.start()
    await services.stop()
    crossed = live_settings.model_copy(update={"database_url": demo_settings.database_url})
    intruder = Services(crossed)
    with pytest.raises(StartupError, match="appartient au mode demo"):
        await intruder.start()
    await intruder.stop()


async def test_second_instance_is_refused(
    demo_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("mgc.services._INSTANCE_LOCK_WAIT_SECONDS", 1)
    first, second = Services(demo_settings), Services(demo_settings)
    await first.start()
    with pytest.raises(StartupError, match="autre instance"):
        await second.start()
    await second.stop()
    await first.stop()


def test_alerts_do_not_repeat() -> None:
    raised, active = evaluate({"fuel_pct": 9}, [])
    assert [title for title, _ in raised] == ["Carburant bas"]
    assert evaluate({"fuel_pct": 8}, active) == ([], active)
    assert evaluate({"fuel_pct": 12}, active) == ([], active)
    assert evaluate({"fuel_pct": 90}, active) == ([], [])
    assert evaluate({}, active) == ([], active)


async def test_interface_and_headers(demo_settings: Settings, tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "icons").mkdir()
    (tmp_path / "index.html").write_text("<title>MG Companion</title>")
    (tmp_path / "sw.js").write_text("// worker")
    (tmp_path / "assets" / "app-1a2b.js").write_text("export {}")
    settings = demo_settings.model_copy(update={"static_dir": tmp_path})
    async with running_app(settings) as client:
        page = await client.get("/commandes")
        assert "MG Companion" in page.text
        assert page.headers["cache-control"] == "no-cache"
        policy = page.headers["content-security-policy"]
        assert "script-src 'self' https://static.cloudflareinsights.com;" in policy
        assert (
            "connect-src 'self' https://tiles.openfreemap.org https://cloudflareinsights.com;"
            in policy
        )
        assert (await client.get("/sw.js")).text == "// worker"

        asset = await client.get("/assets/app-1a2b.js")
        assert "immutable" in asset.headers["cache-control"]
        assert asset.headers["content-type"].startswith("text/javascript")
        assert (await client.get("/sw.js")).headers["content-type"].startswith("text/javascript")
        missing = await client.get("/assets/disparu.js")
        assert missing.status_code == 404
        assert "immutable" not in missing.headers["cache-control"]

        assert (await client.get("/api/inconnu")).status_code == 404
        assert (await client.get("/api/health")).headers["cache-control"] == "no-store"
        for path in ("/../pyproject.toml", "/%2e%2e/pyproject.toml", "/assets/%2e%2e/%2e%2e/x"):
            assert "[project]" not in (await client.get(path)).text

        huge = await client.post("/api/auth/login", content=b"x" * 70_000, headers=WRITE_HEADERS)
        assert huge.status_code == 413


async def test_instance_lock_is_taken_back(
    demo_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PostgreSQL redémarre : le verrou est repris, sauf si une autre instance l'a déjà."""
    monkeypatch.setattr("mgc.services._INSTANCE_LOCK_WAIT_SECONDS", 1)

    async def cut(services: Services) -> None:
        async with services.engine.connect() as connection:
            await connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_locks "
                    "WHERE locktype = 'advisory' AND pid <> pg_backend_pid()"
                )
            )

    first, second = Services(demo_settings), Services(demo_settings)
    await first.start()
    await cut(first)
    assert await first.check_lock() is True
    with pytest.raises(StartupError, match="autre instance"):
        await second.start()
    await cut(first)
    assert await second._try_lock() is True
    assert await first.check_lock() is False
    await second.stop()
    await first.stop()


async def test_body_is_measured_not_trusted(demo_settings: Settings) -> None:
    """Un en-tête qui annonce 5 octets, suivi de 300 Ko."""
    async with running_app(demo_settings) as client:
        read = 0

        async def chunks() -> AsyncIterator[bytes]:
            nonlocal read
            for _ in range(300):
                read += 1024
                yield b"x" * 1024

        headers = {**WRITE_HEADERS, "Content-Length": "5", "Content-Type": "application/json"}
        response = await client.post("/api/auth/login", content=chunks(), headers=headers)
        assert response.status_code == 413
        assert read < 80 * 1024


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("https://MG.exemple.fr/", "https://mg.exemple.fr"),
        ("https://mg.exemple.fr:443", "https://mg.exemple.fr"),
        ("https://mg.exemple.fr:8443", "https://mg.exemple.fr:8443"),
        ("http://localhost:8080", "http://localhost:8080"),
    ],
)
def test_public_origin_is_normalized(typed: str, expected: str) -> None:
    assert Settings(_env_file=None, public_origin=typed).public_origin == expected


@pytest.mark.parametrize("wrong", ["https://mg.exemple.fr/app", "mg.exemple.fr", "ftp://x", ""])
def test_unusable_public_origin_is_refused(wrong: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, public_origin=wrong)


def test_only_this_machine_is_local() -> None:
    for host in ("localhost.evil.example", "127.0.0.1.nip.io"):
        with pytest.raises(ValidationError, match="https"):
            Settings(
                _env_file=None,
                app_mode=AppMode.LIVE,
                master_key=generate_master_key(),  # type: ignore[arg-type]
                public_origin=f"http://{host}",
            )


@pytest.mark.parametrize("damage", [lambda t: t[:-3], lambda t: t[:8], lambda t: "é" + t])
def test_damaged_secret_is_unreadable_not_fatal(damage: Callable[[str], str]) -> None:
    """L'application doit démarrer, pour qu'on puisse ressaisir le compte MG."""
    secrets = box()
    with pytest.raises(SecretDecryptionError):
        secrets.decrypt(damage(secrets.encrypt("motdepasse", context="a")), context="a")


@pytest.mark.parametrize(
    ("password", "accepted"),
    [
        ("aaaaaaaaaaaa", False),
        ("121212121212", False),
        ("Password123456!", False),
        ("motdepasse2026", False),
        ("azertyazerty12", False),
        ("MGCompanion2026", False),
        ("un-mot-de-passe-solide", True),
        ("tortue violette garage", True),
        ("k9#vRz2!pQ7w", True),
    ],
)
def test_guessable_passwords_are_refused(password: str, accepted: bool) -> None:
    if accepted:
        assert hash_password(password)
    else:
        with pytest.raises(WeakPassword):
            hash_password(password)


def test_secrets_come_from_files_and_stay_out_of_repr(tmp_path: Path) -> None:
    key = generate_master_key()
    (tmp_path / "master_key").write_text(key)
    (tmp_path / "database_password").write_text("secret-de-base")
    settings = Settings(
        _env_file=None,
        _secrets_dir=str(tmp_path),
        database_url="postgresql+asyncpg://mgc_app@db:5432/mgc_live",
    )
    assert settings.master_key_bytes == base64.urlsafe_b64decode(key)
    assert settings.database_url == "postgresql+asyncpg://mgc_app:secret-de-base@db:5432/mgc_live"
    assert "secret-de-base" not in repr(settings)
    assert key not in repr(settings)


def test_clear_text_gateway_and_unknown_timezone_are_refused() -> None:
    with pytest.raises(ValidationError, match="https"):
        Settings(_env_file=None, saic_base_uri="http://gateway.example/")
    with pytest.raises(ValidationError, match="fuseau"):
        Settings(_env_file=None, timezone="Europe/Pariss")
