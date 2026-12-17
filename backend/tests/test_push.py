"""Envoi d'une notification chiffrée vers un service push simulé."""

from __future__ import annotations

import asyncio
import base64
import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import http_ece
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from sqlalchemy import text

from mgc.cli import gen_keys
from mgc.core.config import Settings
from mgc.core.db import utcnow
from mgc.core.logging import configure_logging
from mgc.notifications.models import EventType, PushSubscription
from mgc.notifications.service import Notifier, is_allowed_push_endpoint
from tests.conftest import running_app
from tests.test_api import send, services_of


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class PushService:
    def __init__(self) -> None:
        self.status = 201
        self.headers: dict[str, str] = {}
        self.body = b""
        self.location: str | None = None
        self.paths: list[str] = []
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                service.headers = {k.lower(): v for k, v in self.headers.items()}
                service.body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                service.paths.append(self.path)
                self.send_response(service.status)
                if service.location:
                    self.send_header("Location", service.location)
                self.end_headers()

            do_GET = do_POST

            def log_message(self, *_: object) -> None:
                return None

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/abonnement"


@pytest.fixture
def push_service() -> Iterator[PushService]:
    service = PushService()
    thread = threading.Thread(target=service.server.serve_forever, daemon=True)
    thread.start()
    yield service
    service.server.shutdown()


@pytest.fixture
def notifier(capsys: pytest.CaptureFixture[str]) -> Notifier:
    """Les clés viennent de `mgc gen-keys`, comme dans une vraie installation."""
    gen_keys()
    keys = dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())
    settings = Settings(
        _env_file=None,
        vapid_public_key=keys["VAPID_PUBLIC_KEY"],
        vapid_private_key=keys["VAPID_PRIVATE_KEY"],  # type: ignore[arg-type]
        vapid_subject="mailto:contact@example.com",
    )
    assert settings.push_enabled
    return Notifier(None, settings)  # type: ignore[arg-type]


def test_phone_can_read_the_notification(push_service: PushService, notifier: Notifier) -> None:
    phone, secret = ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef"
    public = phone.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    subscription = PushSubscription(endpoint=push_service.url, p256dh=b64(public), auth=b64(secret))
    assert notifier._send(subscription, "Voiture déverrouillée") == 201
    assert push_service.headers["authorization"].startswith("vapid t=")
    assert int(push_service.headers["ttl"]) > 0
    assert b"Voiture" not in push_service.body
    clear = http_ece.decrypt(push_service.body, private_key=phone, auth_secret=secret)
    assert clear.decode() == "Voiture déverrouillée"


def test_redirection_is_not_followed(push_service: PushService, notifier: Notifier) -> None:
    phone = ec.generate_private_key(ec.SECP256R1())
    public = phone.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    subscription = PushSubscription(
        endpoint=push_service.url, p256dh=b64(public), auth=b64(b"0" * 16)
    )
    for status in (302, 307):
        push_service.status = status
        push_service.location = push_service.url.replace("/abonnement", "/interne")
        push_service.paths.clear()
        assert notifier._send(subscription, "x") == status
        assert push_service.paths == ["/abonnement"]


def test_unreachable_service_does_not_log_the_address(
    notifier: Notifier, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("DEBUG")
    phone = ec.generate_private_key(ec.SECP256R1())
    public = phone.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    subscription = PushSubscription(
        endpoint="http://127.0.0.1:9/adresse-secrete", p256dh=b64(public), auth=b64(b"0" * 16)
    )
    assert notifier._send(subscription, "x") is None
    logs = capsys.readouterr().out
    assert "push_failed" in logs
    assert "adresse-secrete" not in logs


def test_expired_subscription_is_reported(push_service: PushService, notifier: Notifier) -> None:
    phone = ec.generate_private_key(ec.SECP256R1())
    public = phone.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    push_service.status = 410
    subscription = PushSubscription(
        endpoint=push_service.url, p256dh=b64(public), auth=b64(b"0" * 16)
    )
    assert notifier._send(subscription, "x") == 410


@pytest.mark.parametrize(
    ("endpoint", "allowed"),
    [
        ("https://fcm.googleapis.com/fcm/send/abc", True),
        ("https://web.push.apple.com/QGx", True),
        ("https://wns2-par02p.notify.windows.com/w/?token=x", True),
        ("http://fcm.googleapis.com/fcm/send/abc", False),
        ("https://fcm.googleapis.com:8443/fcm/send/abc", False),
        ("https://evil.example/fcm.googleapis.com", False),
        ("https://fcm.googleapis.com.evil.example/x", False),
        ("https://user@fcm.googleapis.com/x", False),
        # Octet nul ou encodé : getaddrinfo de Python 3.15.3 lirait un autre nom (CVE-2026-116566).
        ("https://evil.example\x00.push.apple.com/x", False),
        ("https://evil.example%00.push.apple.com/x", False),
        ("https://evil.example\\.push.apple.com/x", False),
    ],
)
def test_only_push_services_are_called(endpoint: str, allowed: bool) -> None:
    assert is_allowed_push_endpoint(endpoint) is allowed


async def test_each_push_carries_the_unread_count(
    demo_settings: Settings, notifier: Notifier, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La pastille de l'icône compte les notifications non lues, la nouvelle comprise."""
    keys = notifier._settings
    settings = demo_settings.model_copy(
        update={
            "vapid_public_key": keys.vapid_public_key,
            "vapid_private_key": keys.vapid_private_key,
            "vapid_subject": keys.vapid_subject,
        }
    )
    async with running_app(settings) as client:
        await send(client, "POST", "/api/auth/demo")
        await send(client, "POST", "/api/notifications/read")
        services = services_of(client)
        sent: list[dict[str, object]] = []
        monkeypatch.setattr(
            services.notifier,
            "_send",
            lambda _s, payload, _u=False: sent.append(json.loads(payload)) or 201,
        )
        async with services.sessions() as db:
            user_id = await db.scalar(text("SELECT id FROM users"))
            endpoint = "https://web.push.apple.com/pastille"
            db.add(PushSubscription(user_id=user_id, endpoint=endpoint, p256dh="a", auth="b"))
            await db.commit()

        async def alert() -> None:
            vehicle = services.vehicles.vehicle_id
            assert vehicle is not None
            async with services.sessions() as db:
                await services.notifier.notify(
                    db,
                    vehicle_id=vehicle,
                    type=EventType.VEHICLE_INFO,
                    title="Carburant bas",
                    body="Il reste 9 %.",
                    occurred_at=utcnow(),
                )
                await db.commit()
            await asyncio.gather(*services.notifier._tasks)

        await alert()
        await alert()
        await send(client, "POST", "/api/notifications/read")
        await alert()
        assert [payload["badge"] for payload in sent] == [1, 2, 1]
