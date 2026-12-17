from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select

from mgc.auth.deps import (
    CurrentAuth,
    CurrentUser,
    clear_session_cookie,
    client_ip,
    cookie_name,
    set_session_cookie,
)
from mgc.auth.models import User, UserSession
from mgc.auth.service import (
    authenticate,
    change_password,
    check_password,
    close_other_sessions,
    close_session,
    has_user,
    normalize_email,
    open_session,
)
from mgc.core.config import AppMode
from mgc.core.db import Db, utcnow
from mgc.core.errors import NotFound
from mgc.core.text import CleanSecret, CleanText
from mgc.notifications.models import PushSubscription
from mgc.services import AppServices

router = APIRouter(prefix="/api/auth", tags=["auth"])
CONFIRMATION_WINDOW = timedelta(minutes=5)

demo_router = APIRouter(prefix="/api/auth", tags=["auth"])

Password = Annotated[CleanSecret, Field(min_length=1, max_length=256)]


class TurnstileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turnstile_token: Annotated[str | None, Field(max_length=2048)] = None


class LoginIn(TurnstileIn):
    email: Annotated[CleanText, Field(min_length=3, max_length=254)]
    password: Password


class PasswordChangeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: Password
    new_password: Password


class UserOut(BaseModel):
    email: str
    mode: AppMode


class ChallengeOut(BaseModel):
    """Mot de passe juste : il reste à donner le code de l'application d'authentification."""

    totp_required: bool = True
    challenge: str


class StatusOut(BaseModel):
    mode: AppMode
    has_user: bool
    turnstile_site_key: str | None


@router.get("/status")
async def read_status(services: AppServices, db: Db) -> StatusOut:
    """Ce que l'écran de connexion doit savoir avant toute session."""
    return StatusOut(
        mode=services.settings.app_mode,
        has_user=await has_user(db),
        turnstile_site_key=services.settings.turnstile_site_key,
    )


@router.post("/login")
async def login(
    body: LoginIn, request: Request, response: Response, services: AppServices, db: Db
) -> UserOut | ChallengeOut:
    email = normalize_email(body.email)
    account_key = f"account:{client_ip(request)}:{email}"
    services.login_limiter_ip.check(client_ip(request))
    # Avant le compteur du compte : un robot ne doit pas pouvoir bloquer la connexion d'autrui.
    await services.turnstile.verify(body.turnstile_token)
    services.login_limiter_account.check(account_key)
    services.login_limiter_total.check(email)
    user = await authenticate(db, body.email, body.password.get_secret_value())
    services.login_limiter_account.reset(account_key)
    services.login_limiter_total.reset(email)
    if user.totp_enabled_at is not None:
        return ChallengeOut(challenge=services.login_challenges.open(user.id, utcnow()))
    token = await open_session(
        db, user, services.settings, utcnow(), user_agent=request.headers.get("user-agent")
    )
    set_session_cookie(response, token, services.settings)
    return UserOut(email=user.email, mode=services.settings.app_mode)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, services: AppServices, db: Db) -> None:
    token = request.cookies.get(cookie_name(services.settings))
    if token:
        await close_session(db, token)
    clear_session_cookie(response, services.settings)


@router.get("/me")
async def me(user: CurrentUser, services: AppServices) -> UserOut:
    return UserOut(email=user.email, mode=services.settings.app_mode)


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: Password


@router.post("/confirm", status_code=status.HTTP_204_NO_CONTENT)
async def confirm_password(
    body: PasswordIn, auth: CurrentAuth, services: AppServices, db: Db
) -> None:
    """Autorise les commandes sensibles pendant quelques minutes."""
    user, session = auth
    services.login_limiter_account.check(f"password:{user.id}")
    await check_password(user, body.password.get_secret_value())
    services.login_limiter_account.reset(f"password:{user.id}")
    session.confirmed_until = utcnow() + CONFIRMATION_WINDOW
    await db.commit()


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
async def update_password(
    body: PasswordChangeIn, auth: CurrentAuth, services: AppServices, db: Db
) -> None:
    user, session = auth
    services.login_limiter_account.check(f"password:{user.id}")
    await change_password(
        db,
        user,
        session,
        body.current_password.get_secret_value(),
        body.new_password.get_secret_value(),
    )


class SessionOut(BaseModel):
    id: uuid.UUID
    device: str
    created_at: datetime
    last_seen_at: datetime
    current: bool
    notifications: bool


@router.get("/sessions")
async def list_sessions(auth: CurrentAuth, db: Db) -> list[SessionOut]:
    """Appareils connectés, le plus récemment utilisé en premier."""
    user, current = auth
    subscribed = set(await db.scalars(select(PushSubscription.session_id)))
    sessions = await db.scalars(
        select(UserSession)
        .where(UserSession.user_id == user.id, UserSession.expires_at > utcnow())
        .order_by(UserSession.last_seen_at.desc())
        .limit(50)
    )
    return [
        SessionOut(
            id=session.id,
            device=session.device or "Appareil inconnu",
            created_at=session.created_at,
            last_seen_at=session.last_seen_at,
            current=session.id == current.id,
            notifications=session.id in subscribed,
        )
        for session in sessions
    ]


@router.delete("/sessions", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect_others(auth: CurrentAuth, db: Db) -> None:
    await close_other_sessions(db, auth[1])


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(session_id: uuid.UUID, auth: CurrentAuth, db: Db) -> None:
    await db.execute(
        delete(UserSession).where(UserSession.id == session_id, UserSession.user_id == auth[0].id)
    )
    await db.commit()


@demo_router.post("/demo")
async def demo_login(
    request: Request,
    response: Response,
    services: AppServices,
    db: Db,
    body: TurnstileIn | None = None,
) -> UserOut:
    """Ouvre la démonstration sans mot de passe. Route absente du mode live."""
    services.login_limiter_ip.check(client_ip(request))
    await services.turnstile.verify(body.turnstile_token if body else None)
    user = await db.scalar(select(User).order_by(User.created_at).limit(1))
    if user is None:
        raise NotFound
    token = await open_session(
        db, user, services.settings, utcnow(), user_agent=request.headers.get("user-agent")
    )
    set_session_cookie(response, token, services.settings)
    return UserOut(email=user.email, mode=services.settings.app_mode)
