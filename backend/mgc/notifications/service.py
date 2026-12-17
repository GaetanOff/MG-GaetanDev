"""Notifications : journal, centre de notifications et Web Push."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime

import requests
from pywebpush import WebPushException, webpush
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from urllib3.exceptions import LocationParseError
from urllib3.util import parse_url

from mgc.core.config import Settings
from mgc.core.db import SessionFactory
from mgc.notifications.models import Event, EventType, PushSubscription
from mgc.settings.preferences import load_preferences

logger = logging.getLogger(__name__)

_PUSH_HOSTS = (
    "web.push.apple.com",
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
)
_PUSH_SUFFIXES = (".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
_PLAIN_HOST = re.compile(r"[a-z0-9.-]+")
_PUSH_TTL_SECONDS = 6 * 3600


def is_allowed_push_endpoint(endpoint: str) -> bool:
    """Empêche de faire appeler une adresse quelconque par le serveur."""
    try:
        # Le même analyseur que pour l'envoi : deux lectures différentes ouvriraient une brèche.
        parts = parse_url(endpoint)
    except LocationParseError:
        return False
    host = (parts.host or "").lower()
    if parts.scheme != "https" or parts.port not in (None, 443) or parts.auth:
        return False
    # Antislash, espace ou caractère encodé : l'adresse n'est pas celle qu'elle paraît.
    if not _PLAIN_HOST.fullmatch(host) or not endpoint.lower().startswith(f"https://{host}"):
        return False
    return host in _PUSH_HOSTS or host.endswith(_PUSH_SUFFIXES)


class _NoRedirect(requests.Session):
    """Un service push ne redirige pas. Suivre une redirection mènerait n'importe où."""

    def get_redirect_target(self, resp: requests.Response) -> None:
        return None


class Notifier:
    def __init__(self, sessions: SessionFactory, settings: Settings) -> None:
        self._sessions = sessions
        self._settings = settings
        self._tasks: set[asyncio.Task[int]] = set()
        self._sending = asyncio.Lock()

    async def notify(
        self,
        db: AsyncSession,
        *,
        vehicle_id: int,
        type: EventType,
        title: str,
        body: str,
        occurred_at: datetime,
        url: str = "/",
        external_id: str | None = None,
        allowed: bool = True,
        urgent: bool = False,
    ) -> None:
        """Ajoute un événement au journal, et le notifie si les préférences l'autorisent.

        `allowed` à False le range dans l'historique sans prévenir personne.
        """
        preferences = await load_preferences(db)
        enabled = allowed and bool(getattr(preferences, f"notify_{type.value}", False))
        db.add(
            Event(
                vehicle_id=vehicle_id,
                type=type,
                title=title,
                body=body,
                occurred_at=occurred_at,
                notified=enabled,
                external_id=external_id,
            )
        )
        await db.flush()
        if enabled and self._settings.push_enabled:
            # Une étiquette identique remplace la notification précédente : chaque message MG a la
            # sienne, pour qu'une seconde alerte n'efface pas la première.
            tag = f"{type.value}-{external_id}" if external_id else type.value
            # Pastille de l'icône : les notifications non lues, celle-ci comprise.
            unread = await db.scalar(
                select(func.count())
                .select_from(Event)
                .where(Event.vehicle_id == vehicle_id, Event.notified, Event.read_at.is_(None))
            )
            task = asyncio.create_task(
                self.push(
                    title=title, body=body, url=url, tag=tag, urgent=urgent, badge=unread or 0
                )
            )
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def push(
        self,
        *,
        title: str,
        body: str,
        url: str,
        tag: str,
        urgent: bool = False,
        badge: int | None = None,
    ) -> int:
        """Envoie à tous les appareils abonnés. Renvoie le nombre d'envois acceptés.

        `badge` : nombre affiché sur l'icône de l'application. None le laisse tel quel.
        """
        content: dict[str, str | int] = {"title": title, "body": body, "url": url, "tag": tag}
        if badge is not None:
            content["badge"] = badge
        payload = json.dumps(content)
        expired = []
        accepted = 0
        # Un envoi à la fois, sans connexion à la base : un service lent ne doit rien bloquer.
        async with self._sending:
            async with self._sessions() as db:
                subscriptions = (await db.scalars(select(PushSubscription))).all()
            for subscription in subscriptions:
                if not is_allowed_push_endpoint(subscription.endpoint):
                    expired.append(subscription.id)
                    continue
                status = await asyncio.to_thread(self._send, subscription, payload, urgent)
                if status in (404, 410):
                    expired.append(subscription.id)
                elif status is not None and status < 300:
                    accepted += 1
        if expired:
            async with self._sessions() as db:
                await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(expired)))
                await db.commit()
        return accepted

    def _send(
        self, subscription: PushSubscription, payload: str, urgent: bool = False
    ) -> int | None:
        """Envoie une notification. Renvoie le statut du service push, ou None sans réponse."""
        key = self._settings.vapid_private_key
        if key is None:
            return None
        try:
            response = webpush(
                subscription_info={
                    "endpoint": subscription.endpoint,
                    "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
                },
                data=payload,
                vapid_private_key=key.get_secret_value(),
                vapid_claims={"sub": self._settings.vapid_subject or ""},
                ttl=_PUSH_TTL_SECONDS,
                headers={"Urgency": "high" if urgent else "normal"},
                timeout=10,
                requests_session=_NoRedirect(),
            )
            return int(response.status_code)
        except WebPushException as exc:
            status = exc.response.status_code if exc.response is not None else None
            logger.warning("push_failed", extra={"status": status})
            return status
        except Exception as exc:
            # Le texte de l'erreur contient l'adresse de l'abonnement, qui vaut un secret.
            logger.warning("push_failed", extra={"reason": type(exc).__name__})
            return None
