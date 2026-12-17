from __future__ import annotations

from ipaddress import IPv6Address, ip_address, ip_network
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse

from mgc.auth.models import User, UserSession
from mgc.auth.service import resolve_session
from mgc.core.config import Settings
from mgc.core.db import Db, utcnow
from mgc.core.errors import SHORTCUTS_PREFIX, AppError, Forbidden, Unauthorized

CSRF_HEADER = "x-mgc-request"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def cookie_name(settings: Settings) -> str:
    # `__Host-` impose Secure, Path=/ et l'absence de Domain.
    return "__Host-mgc_session" if settings.cookie_secure else "mgc_session"


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        cookie_name(settings),
        token,
        max_age=settings.session_max_days * 86400,
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        cookie_name(settings),
        path="/",
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )


class CsrfMiddleware(BaseHTTPMiddleware):
    """Refuse toute écriture qui ne vient pas de l'application elle-même."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        # Les raccourcis s'authentifient par l'en-tête Authorization, jamais par cookie : un autre
        # site ne peut pas ajouter cet en-tête sans l'accord du serveur, qu'il n'a pas.
        if (
            request.method not in _SAFE_METHODS
            and not request.url.path.startswith(SHORTCUTS_PREFIX)
            and not self._is_same_origin(request)
        ):
            error = Forbidden()
            return JSONResponse(
                {"error": {"code": error.code, "message": error.message}},
                status_code=error.status_code,
            )
        return await call_next(request)

    @staticmethod
    def _is_same_origin(request: Request) -> bool:
        settings: Settings = request.app.state.services.settings
        if request.headers.get(CSRF_HEADER) != "1":
            return False
        origin = request.headers.get("origin")
        if origin is None:
            return request.headers.get("sec-fetch-site", "same-origin") == "same-origin"
        return _origin(origin) == _origin(settings.public_origin)


def _origin(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    return parts.scheme, parts.netloc


async def _authenticate(request: Request, db: Db) -> tuple[User, UserSession]:
    settings: Settings = request.app.state.services.settings
    token = request.cookies.get(cookie_name(settings))
    resolved = await resolve_session(db, token, settings, utcnow()) if token else None
    if resolved is None:
        raise Unauthorized
    return resolved


CurrentAuth = Annotated[tuple[User, UserSession], Depends(_authenticate)]


async def require_user(auth: CurrentAuth) -> User:
    return auth[0]


CurrentUser = Annotated[User, Depends(require_user)]


class PasswordRequired(AppError):
    status_code = 403
    code = "password_required"
    message = "Confirmez avec votre mot de passe."


def require_recent_password(session: UserSession, *, enabled: bool) -> None:
    """Protège un téléphone laissé déverrouillé, si le propriétaire l'a demandé."""
    until = session.confirmed_until
    if enabled and (until is None or until <= utcnow()):
        raise PasswordRequired


def client_ip(request: Request) -> str:
    """Adresse du visiteur, ou son réseau /64 en IPv6 : un abonné y dispose de 2^64 adresses."""
    host = request.client.host if request.client else ""
    try:
        address = ip_address(host)
    except ValueError:
        return "unknown"
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ip_network((address.packed[:8] + bytes(8), 64)))
    return str(address)
