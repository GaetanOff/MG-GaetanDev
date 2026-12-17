"""Validation en deux étapes : activation, connexion par code, désactivation. En live seulement."""

from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from mgc.auth import totp
from mgc.auth.deps import CurrentAuth, CurrentUser, set_session_cookie
from mgc.auth.models import User
from mgc.auth.routes import Password, UserOut
from mgc.auth.service import check_password, close_other_sessions, open_session
from mgc.core.crypto import SecretBox, SecretDecryptionError
from mgc.core.db import Db, utcnow
from mgc.core.errors import AppError, Conflict, ServiceUnavailable
from mgc.core.text import CleanText
from mgc.services import AppServices, Services

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])

Code = Annotated[CleanText, Field(min_length=6, max_length=20)]


class WrongCode(AppError):
    """La session reste valable : ce n'est pas un 401, qui renverrait à la connexion."""

    status_code = 422
    code = "wrong_code"
    message = "Code incorrect. Vérifiez que l'heure de votre téléphone est juste, puis réessayez."


class LoginExpired(AppError):
    status_code = 401
    code = "login_expired"
    message = "La connexion a expiré. Recommencez avec votre mot de passe."


class AlreadyEnabled(Conflict):
    code = "totp_enabled"
    message = "La validation en deux étapes est déjà activée."


def _box(services: Services) -> SecretBox:
    if services.secret_box is None:
        raise ServiceUnavailable("MASTER_KEY n'est pas configurée sur le serveur.")
    return services.secret_box


class SecretUnreadable(ServiceUnavailable):
    code = "totp_unreadable"
    message = (
        "La validation en deux étapes ne correspond plus à la clé maîtresse du serveur. "
        "Désactivez-la avec la commande mgc disable-2fa, puis réactivez-la."
    )


def _context(user: User) -> str:
    """Attache le secret à son compte : copié sur un autre, il serait illisible."""
    return f"totp.secret:{user.id}"


def _secret(services: Services, user: User) -> str:
    if user.totp_secret is None:
        raise Conflict("Recommencez l'activation depuis le début.")
    try:
        return _box(services).decrypt(user.totp_secret, context=_context(user))
    except SecretDecryptionError:
        # MASTER_KEY a changé : sans ce message, le propriétaire ne pourrait plus entrer.
        logger.error("totp_secret_unreadable")
        raise SecretUnreadable from None


def _accept(services: Services, user: User, code: str) -> bool:
    """Code de l'application ou code de secours. Chacun ne sert qu'une fois."""
    fingerprint = totp.recovery_hash(code)
    if fingerprint in user.recovery_codes:
        user.recovery_codes = [kept for kept in user.recovery_codes if kept != fingerprint]
        return True
    secret = _secret(services, user)
    step = totp.matching_step(secret, code, utcnow(), after=user.totp_last_step)
    if step is None:
        return False
    user.totp_last_step = step
    return True


class ChallengeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    challenge: Annotated[str, Field(min_length=20, max_length=100)]
    code: Code


@router.post("/login/totp")
async def login_with_code(
    body: ChallengeIn, request: Request, response: Response, services: AppServices, db: Db
) -> UserOut:
    """Seconde étape de la connexion, après un mot de passe juste."""
    user_id = services.login_challenges.attempt(body.challenge, utcnow())
    user = await db.get(User, user_id) if user_id else None
    if user is None or user.totp_enabled_at is None:
        raise LoginExpired
    services.login_limiter_account.check(f"totp:{user.id}")
    if not _accept(services, user, body.code):
        raise WrongCode
    services.login_challenges.close(body.challenge)
    services.login_limiter_account.reset(f"totp:{user.id}")
    token = await open_session(
        db, user, services.settings, utcnow(), user_agent=request.headers.get("user-agent")
    )
    set_session_cookie(response, token, services.settings)
    return UserOut(email=user.email, mode=services.settings.app_mode)


class TotpStatusOut(BaseModel):
    enabled: bool
    recovery_codes_left: int


@router.get("/totp")
async def read_totp(user: CurrentUser) -> TotpStatusOut:
    enabled = user.totp_enabled_at is not None
    return TotpStatusOut(
        enabled=enabled, recovery_codes_left=len(user.recovery_codes) if enabled else 0
    )


class PasswordIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    password: Password


class TotpSetupOut(BaseModel):
    secret: str
    uri: str
    qr_code: str


async def _check_password(services: Services, user: User, password: str) -> None:
    services.login_limiter_account.check(f"password:{user.id}")
    await check_password(user, password)
    services.login_limiter_account.reset(f"password:{user.id}")


@router.post("/totp/setup")
async def start_setup(
    body: PasswordIn, user: CurrentUser, services: AppServices, db: Db
) -> TotpSetupOut:
    """Crée un secret, à confirmer par un premier code. Rien ne change avant."""
    if user.totp_enabled_at is not None:
        raise AlreadyEnabled
    await _check_password(services, user, body.password.get_secret_value())
    secret = totp.new_secret()
    user.totp_secret = _box(services).encrypt(secret, context=_context(user))
    user.totp_last_step = None
    await db.commit()
    uri = totp.provisioning_uri(secret, user.email)
    return TotpSetupOut(secret=secret, uri=uri, qr_code=totp.qr_code(uri))


class CodeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Code


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


@router.post("/totp/enable")
async def enable(
    body: CodeIn, auth: CurrentAuth, services: AppServices, db: Db
) -> RecoveryCodesOut:
    """Active la validation au premier code juste, et déconnecte les autres appareils."""
    user, session = auth
    if user.totp_enabled_at is not None:
        raise AlreadyEnabled
    services.login_limiter_account.check(f"totp:{user.id}")
    secret = _secret(services, user)
    step = totp.matching_step(secret, body.code, utcnow(), after=None)
    if step is None:
        raise WrongCode
    services.login_limiter_account.reset(f"totp:{user.id}")
    codes = totp.new_recovery_codes()
    user.totp_enabled_at = utcnow()
    user.totp_last_step = step
    user.recovery_codes = [totp.recovery_hash(code) for code in codes]
    await db.flush()
    # Un appareil ouvert avant l'activation n'a jamais donné de code.
    await close_other_sessions(db, session)
    return RecoveryCodesOut(recovery_codes=codes)


class DisableIn(PasswordIn):
    code: Code


@router.post("/totp/disable", status_code=status.HTTP_204_NO_CONTENT)
async def disable(body: DisableIn, user: CurrentUser, services: AppServices, db: Db) -> None:
    """Mot de passe et code : un téléphone resté ouvert ne suffit pas à retirer la protection."""
    if user.totp_enabled_at is None:
        return
    await _check_password(services, user, body.password.get_secret_value())
    services.login_limiter_account.check(f"totp:{user.id}")
    if not _accept(services, user, body.code):
        await db.commit()
        raise WrongCode
    services.login_limiter_account.reset(f"totp:{user.id}")
    clear(user)
    await db.commit()


def clear(user: User) -> None:
    user.totp_secret = None
    user.totp_enabled_at = None
    user.totp_last_step = None
    user.recovery_codes = []
