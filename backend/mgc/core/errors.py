"""Erreurs applicatives et leur traduction HTTP.

Le client reçoit toujours `{"error": {"code", "message"}}`. Les détails techniques restent
dans les journaux.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from starlette.exceptions import HTTPException

logger = logging.getLogger(__name__)

# Routes de l'app Raccourcis : Siri lit la réponse, y compris l'erreur, telle quelle.
SHORTCUTS_PREFIX = "/api/shortcuts/"


class AppError(Exception):
    status_code = 400
    code = "bad_request"
    message = "La demande est invalide."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.message
        self.code = code or self.code
        self.headers = headers
        super().__init__(self.message)


class Unauthorized(AppError):
    status_code = 401
    code = "unauthorized"
    message = "Connectez-vous pour continuer."


class Forbidden(AppError):
    status_code = 403
    code = "forbidden"
    message = "Cette demande a été refusée."


class NotFound(AppError):
    status_code = 404
    code = "not_found"
    message = "Élément introuvable."


class Conflict(AppError):
    status_code = 409
    code = "conflict"
    message = "Une autre opération est en cours."


class TooManyRequests(AppError):
    status_code = 429
    code = "rate_limited"
    message = "Trop de demandes. Réessayez dans un instant."

    def __init__(self, retry_after: int, message: str | None = None) -> None:
        super().__init__(message, headers={"Retry-After": str(max(1, retry_after))})


class ServiceUnavailable(AppError):
    status_code = 503
    code = "unavailable"
    message = "Le service est momentanément indisponible."


def _payload(code: str, message: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message}}


def _reply(
    request: Request,
    code: str,
    message: str,
    status_code: int,
    headers: Mapping[str, str] | None = None,
) -> Response:
    if request.url.path.startswith(SHORTCUTS_PREFIX):
        return PlainTextResponse(message, status_code=status_code, headers=headers)
    return JSONResponse(_payload(code, message), status_code=status_code, headers=headers)


def install_error_handlers(app: FastAPI, headers: Mapping[str, str]) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> Response:
        return _reply(request, exc.code, exc.message, exc.status_code, exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> Response:
        # Les valeurs reçues ne sont ni renvoyées ni journalisées : ce peut être un mot de passe.
        fields = sorted({".".join(str(p) for p in e["loc"][1:]) for e in exc.errors()})
        logger.info("validation_failed", extra={"fields": fields})
        return _reply(request, "invalid_input", "Certains champs sont invalides.", 422)

    @app.exception_handler(HTTPException)
    async def _http(request: Request, exc: HTTPException) -> Response:
        messages = {404: "Élément introuvable.", 405: "Méthode non autorisée."}
        message = messages.get(exc.status_code, "La demande a échoué.")
        return _reply(request, "http_error", message, exc.status_code, exc.headers)

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> Response:
        logger.error("unhandled_error", exc_info=exc, extra={"path": request.url.path})
        message = "Une erreur inattendue est survenue."
        # Cette réponse part sans passer par les intergiciels, qui posent les autres.
        no_store = {**headers, "Cache-Control": "no-store"}
        return _reply(request, "internal_error", message, 500, no_store)
