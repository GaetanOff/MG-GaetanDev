"""Vérification Cloudflare Turnstile de la page de connexion.

Le widget du navigateur ne protège rien seul : c'est le serveur qui fait valider son jeton par
Cloudflare. Un jeton ne sert qu'une fois et expire après cinq minutes.
"""

from __future__ import annotations

import logging

import httpx

from mgc.core.config import Settings
from mgc.core.errors import AppError, ServiceUnavailable

logger = logging.getLogger(__name__)

_TIMEOUT_SECONDS = 8
_SECRET_ERRORS = frozenset({"missing-input-secret", "invalid-input-secret"})


class TurnstileRejected(AppError):
    status_code = 403
    code = "turnstile_rejected"
    message = "La vérification anti-robot a échoué. Réessayez."


class Turnstile:
    def __init__(self, settings: Settings) -> None:
        self._secret = settings.turnstile_secret_key
        self._url = settings.turnstile_verify_url
        self._client = httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) if self._secret else None

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def verify(self, token: str | None) -> None:
        """Lève une erreur si le visiteur n'est pas validé. Sans effet si Turnstile est désactivé.

        Si Cloudflare ne répond pas, la connexion est refusée : l'accepter reviendrait à lever la
        protection au moment où elle manque. Les sessions déjà ouvertes ne sont pas touchées.
        """
        if self._secret is None or self._client is None:
            return
        if not token:
            raise TurnstileRejected
        try:
            response = await self._client.post(
                self._url, json={"secret": self._secret.get_secret_value(), "response": token}
            )
            if response.is_server_error:
                raise httpx.HTTPError("erreur du serveur")
            result = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("turnstile_unreachable", extra={"reason": type(exc).__name__})
            raise ServiceUnavailable(
                "Cloudflare ne répond pas. Réessayez dans un instant.", code="turnstile_unavailable"
            ) from None
        if result.get("success") is True:
            return
        errors = [str(error) for error in result.get("error-codes", [])]
        logger.warning("turnstile_rejected", extra={"errors": errors})
        if _SECRET_ERRORS.intersection(errors):
            raise ServiceUnavailable(
                "La vérification anti-robot est mal configurée sur le serveur.",
                code="turnstile_misconfigured",
            )
        raise TurnstileRejected
