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
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

logger = logging.getLogger(__name__)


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


def install_error_handlers(app: FastAPI, headers: Mapping[str, str]) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            _payload(exc.code, exc.message), status_code=exc.status_code, headers=exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        # Les valeurs reçues ne sont ni renvoyées ni journalisées : ce peut être un mot de passe.
        fields = sorted({".".join(str(p) for p in e["loc"][1:]) for e in exc.errors()})
        logger.info("validation_failed", extra={"fields": fields})
        return JSONResponse(
            _payload("invalid_input", "Certains champs sont invalides."), status_code=422
        )

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException) -> JSONResponse:
        messages = {404: "Élément introuvable.", 405: "Méthode non autorisée."}
        return JSONResponse(
            _payload("http_error", messages.get(exc.status_code, "La demande a échoué.")),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.error("unhandled_error", exc_info=exc, extra={"path": request.url.path})
        return JSONResponse(
            _payload("internal_error", "Une erreur inattendue est survenue."),
            status_code=500,
            # Cette réponse part sans passer par les intergiciels, qui posent les autres.
            headers={**headers, "Cache-Control": "no-store"},
        )
