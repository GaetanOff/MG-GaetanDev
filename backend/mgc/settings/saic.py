"""Compte MG : stockage chiffré et création du fournisseur réel. Chargé en mode live seulement."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from mgc.core.crypto import SecretBox, SecretDecryptionError
from mgc.core.errors import ServiceUnavailable
from mgc.providers.saic.provider import SaicVehicleProvider
from mgc.providers.saic.session import SaicCredentials, SaicSession
from mgc.settings.models import SaicAccount

if TYPE_CHECKING:
    from mgc.services import Services

logger = logging.getLogger(__name__)

_USERNAME = "saic.username"
_PASSWORD = "saic.password"  # noqa: S105


def require_box(services: Services) -> SecretBox:
    if services.secret_box is None:
        raise ServiceUnavailable("MASTER_KEY n'est pas configurée sur le serveur.")
    return services.secret_box


def build_provider(services: Services, credentials: SaicCredentials) -> SaicVehicleProvider:
    settings = services.settings
    return SaicVehicleProvider(
        SaicSession(
            credentials,
            base_uri=settings.saic_base_uri,
            takeover_pause=timedelta(seconds=settings.saic_takeover_pause_seconds),
        ),
        fan_before_climate=lambda: services.preferences.fan_before_climate,
        tyre_bar_per_unit=settings.tyre_bar_per_unit,
    )


async def load_credentials(db: AsyncSession, box: SecretBox) -> SaicCredentials | None:
    account = await db.get(SaicAccount, 1)
    if account is None:
        return None
    return SaicCredentials(
        username=box.decrypt(account.username_encrypted, context=_USERNAME),
        password=box.decrypt(account.password_encrypted, context=_PASSWORD),
        username_is_email=account.username_is_email,
        phone_country_code=account.phone_country_code,
    )


async def save_credentials(db: AsyncSession, box: SecretBox, credentials: SaicCredentials) -> None:
    account = await db.get(SaicAccount, 1)
    if account is None:
        account = SaicAccount(id=1)
        db.add(account)
    account.username_encrypted = box.encrypt(credentials.username, context=_USERNAME)
    account.password_encrypted = box.encrypt(credentials.password, context=_PASSWORD)
    account.username_is_email = credentials.username_is_email
    account.phone_country_code = credentials.phone_country_code
    await db.flush()


async def load_provider(services: Services) -> SaicVehicleProvider | None:
    async with services.sessions() as db:
        try:
            credentials = await load_credentials(db, require_box(services))
        except SecretDecryptionError:
            logger.error("saic_credentials_unreadable")
            return None
    return build_provider(services, credentials) if credentials else None


def mask_username(username: str) -> str:
    name, separator, domain = username.partition("@")
    return f"{name[:2]}•••{separator}{domain}" if separator else f"•••{username[-3:]}"
