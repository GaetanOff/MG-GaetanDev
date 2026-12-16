from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mgc.auth.deps import CurrentAuth, CurrentUser, require_recent_password, require_user
from mgc.core.crypto import SecretDecryptionError
from mgc.core.db import Db
from mgc.core.errors import AppError, ServiceUnavailable
from mgc.core.text import CleanSecret, CleanText
from mgc.providers.base import ProviderError, SessionState, VehicleProvider
from mgc.services import AppServices
from mgc.settings.models import SaicAccount
from mgc.settings.preferences import (
    Preferences,
    PreferencesPatch,
    load_preferences,
    save_preferences,
)
from mgc.vehicle.domain import AlarmSwitches

router = APIRouter(prefix="/api/settings", tags=["réglages"], dependencies=[Depends(require_user)])
saic_router = APIRouter(
    prefix="/api/settings/saic", tags=["réglages"], dependencies=[Depends(require_user)]
)


class AppConfigOut(BaseModel):
    map_style_url: str
    poll_minutes: int
    wake_hours: int
    tank_capacity_l: float
    push_public_key: str | None


@router.get("/app")
async def read_app_config(services: AppServices) -> AppConfigOut:
    settings = services.settings
    return AppConfigOut(
        map_style_url=settings.map_style_url,
        poll_minutes=settings.saic_poll_minutes,
        wake_hours=settings.saic_wake_hours,
        tank_capacity_l=settings.tank_capacity_l,
        push_public_key=settings.vapid_public_key if settings.push_enabled else None,
    )


@router.get("/preferences")
async def read_preferences(db: Db) -> Preferences:
    return await load_preferences(db)


@router.patch("/preferences")
async def update_preferences(
    patch: PreferencesPatch, auth: CurrentAuth, services: AppServices, db: Db
) -> Preferences:
    # Retirer la protection demande ce qu'elle protège.
    lifting = services.preferences.ask_password and patch.ask_password is False
    require_recent_password(auth[1], enabled=lifting)
    services.preferences = await save_preferences(db, patch)
    return services.preferences


@router.get("/alarms")
async def read_alarms(services: AppServices) -> AlarmSwitches:
    """Alertes activées chez MG."""
    return await _call_provider(services, lambda provider: provider.read_alarm_switches())


@router.post("/alarms")
async def enable_alarms(user: CurrentUser, services: AppServices) -> AlarmSwitches:
    services.account_limiter.check(f"alarms:{user.id}")
    return await _call_provider(services, lambda provider: provider.enable_alarms())


async def _call_provider(
    services: AppServices, operation: Callable[[VehicleProvider], Awaitable[AlarmSwitches]]
) -> AlarmSwitches:
    provider = services.vehicles.provider
    if provider is None:
        raise ServiceUnavailable("Le compte MG n'est pas configuré.", code="not_configured")
    try:
        return await operation(provider)
    except ProviderError as exc:
        raise ServiceUnavailable(exc.message, code=exc.code) from exc


class SaicAccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Annotated[CleanText, Field(min_length=3, max_length=254)]
    password: Annotated[CleanSecret, Field(min_length=1, max_length=128)]
    phone_country_code: Annotated[str | None, Field(pattern=r"^\d{1,4}$")] = None

    @model_validator(mode="after")
    def _phone_needs_country(self) -> SaicAccountIn:
        if "@" not in self.username and self.phone_country_code is None:
            raise ValueError("indicatif requis pour un numéro de téléphone")
        return self


class SaicAccountOut(BaseModel):
    configured: bool
    username: str | None = None
    updated_at: datetime | None = None
    session: SessionState = SessionState.NOT_CONFIGURED


class SaicConnectionFailed(AppError):
    status_code = 422
    code = "saic_connection_failed"


@saic_router.get("")
async def read_saic_account(services: AppServices, db: Db) -> SaicAccountOut:
    from mgc.settings.saic import load_credentials, mask_username, require_box

    account = await db.get(SaicAccount, 1)
    if account is None:
        return SaicAccountOut(configured=False)
    try:
        credentials = await load_credentials(db, require_box(services))
    except SecretDecryptionError:
        return SaicAccountOut(configured=False)
    provider = services.vehicles.provider
    return SaicAccountOut(
        configured=True,
        username=mask_username(credentials.username) if credentials else None,
        updated_at=account.updated_at,
        session=provider.session.state if provider else SessionState.NOT_CONFIGURED,
    )


@saic_router.put("")
async def connect_saic_account(
    body: SaicAccountIn, user: CurrentUser, services: AppServices, db: Db
) -> SaicAccountOut:
    """Vérifie les identifiants auprès de MG avant de les enregistrer."""
    from mgc.providers.saic.session import SaicCredentials
    from mgc.settings.saic import build_provider, mask_username, require_box, save_credentials

    services.account_limiter.check(str(user.id))
    box = require_box(services)
    username = body.username.strip()
    credentials = SaicCredentials(
        username=username,
        password=body.password.get_secret_value(),
        username_is_email="@" in username,
        phone_country_code=body.phone_country_code,
    )
    provider = build_provider(services, credentials)
    try:
        identity = await provider.connect()
    except ProviderError as exc:
        await provider.close()
        raise SaicConnectionFailed(exc.message) from exc
    await save_credentials(db, box, credentials)
    await services.vehicles.register(db, identity)
    await db.commit()
    await services.vehicles.set_provider(provider)
    await services.vehicles.request_refresh()
    return SaicAccountOut(
        configured=True, username=mask_username(username), session=provider.session.state
    )


@saic_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def forget_saic_account(auth: CurrentAuth, services: AppServices, db: Db) -> None:
    """Efface les identifiants. L'historique déjà collecté est conservé."""
    require_recent_password(auth[1], enabled=services.preferences.ask_password)
    account = await db.get(SaicAccount, 1)
    if account is not None:
        await db.delete(account)
        await db.commit()
    await services.vehicles.set_provider(None)
