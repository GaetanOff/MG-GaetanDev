"""Session SAIC unique.

MG n'accepte qu'une session par compte. Cette classe détient la seule, sérialise les appels et
laisse la main à l'application officielle quand elle se connecte.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx
from saic_ismart_client_ng import SaicApi
from saic_ismart_client_ng.exceptions import (
    SaicApiException,
    SaicApiRetryException,
    SaicLogoutException,
)
from saic_ismart_client_ng.listener import SaicApiListener
from saic_ismart_client_ng.model import MG_EU_BASE_URI, SaicApiConfiguration

from mgc.core.db import utcnow
from mgc.providers.base import (
    CommandBusy,
    CommandRejected,
    InvalidCredentials,
    ProviderError,
    ServerClockWrong,
    ServiceDown,
    SessionInfo,
    SessionState,
    SessionTakenOver,
    VehicleUnreachable,
)

logger = logging.getLogger(__name__)

_TOKEN_MARGIN = timedelta(seconds=60)
_CALL_TIMEOUT_SECONDS = 50
_MAX_UNCLEAR_LOGIN_FAILURES = 3
# Après un refus, un nouvel essai est fait plus tard, de plus en plus rarement : assez pour se
# rétablir seul, trop peu pour que MG bloque le compte.
_REJECTION_PAUSE = timedelta(hours=1)
_MAX_REJECTION_PAUSE = timedelta(hours=24)

_CODE_BUSY = 3
_CODE_UNREACHABLE = 4
_CODE_REJECTED = 8
_QUOTA_HINT = "Après environ trois climatisations à distance, MG exige de redémarrer la voiture."


@dataclass(frozen=True)
class SaicCredentials:
    username: str
    password: str
    username_is_email: bool = True
    phone_country_code: str | None = None


class ControlListener(SaicApiListener):
    """Signale que le serveur a pris une commande en charge.

    Les contenus ne sont ni conservés ni journalisés : la réponse de connexion contient le jeton.
    """

    def __init__(self) -> None:
        self.on_control_accepted: Callable[[], Awaitable[None]] | None = None
        # MG a pris en charge la commande de l'appel en cours : il ne faut plus la renvoyer.
        self.control_accepted = False

    async def on_response(
        self, path: str, body: str | None = None, headers: dict[str, str] | None = None
    ) -> None:
        if body is None or not path.startswith("/vehicle/control") or not _is_success(body):
            return
        self.control_accepted = True
        callback, self.on_control_accepted = self.on_control_accepted, None
        if callback is not None:
            await callback()


def _is_success(body: str) -> bool:
    try:
        reply = json.loads(body)
    except ValueError:
        return False
    return isinstance(reply, dict) and reply.get("code") == 0


class SaicSession:
    def __init__(
        self,
        credentials: SaicCredentials,
        *,
        base_uri: str | None = None,
        takeover_pause: timedelta = timedelta(seconds=900),
        poll_delay_seconds: float = 3.0,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.listener = ControlListener()
        self._api = SaicApi(
            SaicApiConfiguration.mg_eu(
                credentials.username,
                credentials.password,
                username_is_email=credentials.username_is_email,
                phone_country_code=credentials.phone_country_code,
                base_uri=base_uri or MG_EU_BASE_URI,
                sms_delivery_delay=poll_delay_seconds,
                read_timeout=15.0,
            ),
            listener=self.listener,
        )
        self._takeover_pause = takeover_pause
        self._clock = clock
        self._lock = asyncio.Lock()
        self._paused_until: datetime | None = None
        self._rejected_until: datetime | None = None
        self._rejections = 0
        self._unclear_failures = 0

    @property
    def info(self) -> SessionInfo:
        if self._rejected_until is not None:
            return SessionInfo(state=SessionState.INVALID_CREDENTIALS)
        if self._paused_until and self._paused_until > self._clock():
            return SessionInfo(state=SessionState.PAUSED, paused_until=self._paused_until)
        state = SessionState.ACTIVE if self._api.is_logged_in else SessionState.IDLE
        return SessionInfo(state=state)

    async def call[T](
        self, operation: Callable[[SaicApi], Awaitable[T]], *, user_initiated: bool
    ) -> T:
        """Exécute un appel avec une session valide.

        Une action de l'utilisateur reprend la session à l'application officielle. Une tâche de
        fond la lui laisse. Un appel refusé pour session perdue est relancé, sauf une commande
        que MG avait déjà prise en charge : la voiture l'a peut-être exécutée.
        """
        async with self._lock:
            await self._ensure_login(user_initiated=user_initiated)
            try:
                return await self._run(operation)
            except SaicLogoutException as exc:
                if _is_clock_refusal(exc):
                    raise ServerClockWrong from None
                if self.listener.control_accepted:
                    raise SessionTakenOver(outcome_unknown=True) from None
                if not user_initiated:
                    self._paused_until = self._clock() + self._takeover_pause
                    logger.info("saic_session_taken_over")
                    raise SessionTakenOver from None
                await self._login()
                try:
                    return await self._run(operation)
                except SaicLogoutException:
                    raise SessionTakenOver(outcome_unknown=self.listener.control_accepted) from None

    async def close(self) -> None:
        await self._api.close()

    async def _ensure_login(self, *, user_initiated: bool) -> None:
        if self._rejected_until is not None and self._rejected_until > self._clock():
            raise InvalidCredentials
        if not user_initiated and self._paused_until and self._paused_until > self._clock():
            raise SessionTakenOver
        expiration = self._api.token_expiration
        # Le client SAIC date l'expiration en heure locale sans fuseau.
        expiring = expiration is None or expiration - _TOKEN_MARGIN <= datetime.now()
        if not self._api.is_logged_in or expiring:
            await self._login()

    async def _login(self) -> None:
        try:
            async with asyncio.timeout(_CALL_TIMEOUT_SECONDS):
                await self._api.login()
        except SaicLogoutException as exc:
            if _is_clock_refusal(exc):
                raise ServerClockWrong from None
            self._suspend_logins()
            raise InvalidCredentials from None
        except SaicApiException as exc:
            if _is_outage(exc):
                raise ServiceDown from None
            # Refus au code inconnu : on s'arrête vite plutôt que de risquer le blocage du compte.
            self._unclear_failures += 1
            logger.warning("saic_login_failed", extra={"return_code": exc.return_code})
            if self._unclear_failures >= _MAX_UNCLEAR_LOGIN_FAILURES:
                self._suspend_logins()
            raise InvalidCredentials from None
        except TimeoutError:
            raise ServiceDown from None
        self._paused_until = None
        self._rejected_until = None
        self._rejections = 0
        self._unclear_failures = 0
        logger.info("saic_login_succeeded")

    def _suspend_logins(self) -> None:
        pause = min(_REJECTION_PAUSE * 2**self._rejections, _MAX_REJECTION_PAUSE)
        self._rejected_until = self._clock() + pause
        self._rejections = min(self._rejections + 1, 5)
        self._unclear_failures = 0

    async def _run[T](self, operation: Callable[[SaicApi], Awaitable[T]]) -> T:
        self.listener.control_accepted = False
        try:
            async with asyncio.timeout(_CALL_TIMEOUT_SECONDS):
                return await operation(self._api)
        except SaicLogoutException:
            raise
        except SaicApiException as exc:
            raise translate(exc) from None
        except TimeoutError:
            raise VehicleUnreachable(outcome_unknown=True) from None


def _is_network_failure(exc: SaicApiException) -> bool:
    return isinstance(exc.__cause__, httpx.HTTPError | OSError)


def _is_clock_refusal(exc: SaicApiException) -> bool:
    """MG refuse en 403 une requête datée d'une mauvaise heure, comme une session perdue."""
    return "time setting" in exc.saic_message.lower()


def _is_outage(exc: SaicApiException) -> bool:
    """Panne de MG, et non refus : réseau, erreur 5xx ou réponse illisible.

    Le client SAIC chaîne l'erreur d'origine dès que la réponse n'est pas du JSON exploitable.
    """
    code = exc.return_code
    return exc.__cause__ is not None or code is None or code < 0 or code >= 500 or code in (4, 6)


def translate(exc: SaicApiException) -> ProviderError:
    """Traduit une erreur du client SAIC."""
    details: dict[str, object] = {"return_code": exc.return_code}
    if not _is_outage(exc):
        # Le motif donné par MG, sans donnée personnelle. Une panne, elle, renvoie n'importe quoi.
        details["reason"] = " ".join(exc.saic_message.split())[:160]
    logger.info("saic_call_failed", extra=details)
    if isinstance(exc, SaicApiRetryException):
        # La voiture n'a pas répondu dans les 30 s : la demande a pu aboutir quand même.
        return VehicleUnreachable(outcome_unknown=True)
    if exc.return_code == _CODE_BUSY:
        return CommandBusy()
    if exc.return_code == _CODE_UNREACHABLE:
        return VehicleUnreachable()
    if exc.return_code == _CODE_REJECTED:
        if exc.is_vehicle_not_locked:
            return CommandRejected("La voiture doit être verrouillée pour cette commande.")
        return CommandRejected(f"La voiture a refusé la commande. {_quote(exc)} {_QUOTA_HINT}")
    if _is_network_failure(exc):
        never_sent = isinstance(exc.__cause__, httpx.ConnectError | httpx.ConnectTimeout)
        return ServiceDown(outcome_unknown=not never_sent)
    if _is_outage(exc):
        return ServiceDown(outcome_unknown=True)
    # Tout autre code vient de MG, avant toute transmission à la voiture : le refus est certain.
    return CommandRejected(f"MG a refusé la demande. {_quote(exc)}")


def _quote(exc: SaicApiException) -> str:
    """Message de MG, en anglais, cité tel quel."""
    text = " ".join(exc.saic_message.split())[:100]
    return f"Message de MG : « {text} »."
