from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ColumnElement, delete, func, select, update

from mgc.auth.deps import CurrentAuth, CurrentUser, require_user
from mgc.core.db import Db, utcnow
from mgc.core.errors import AppError, ServiceUnavailable
from mgc.core.text import CleanText
from mgc.notifications.models import Event, PushSubscription
from mgc.notifications.service import is_allowed_push_endpoint
from mgc.services import AppServices

router = APIRouter(
    prefix="/api/notifications", tags=["notifications"], dependencies=[Depends(require_user)]
)


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: str
    title: str
    body: str
    occurred_at: datetime
    read_at: datetime | None


class NotificationsOut(BaseModel):
    unread: int
    items: list[NotificationOut]


class PushKeys(BaseModel):
    p256dh: Annotated[CleanText, Field(min_length=40, max_length=255)]
    auth: Annotated[CleanText, Field(min_length=10, max_length=255)]


class PushSubscriptionIn(BaseModel):
    endpoint: Annotated[CleanText, Field(max_length=1024)]
    keys: PushKeys


class PushUnsubscribeIn(BaseModel):
    endpoint: Annotated[CleanText, Field(max_length=1024)]


class PushTestOut(BaseModel):
    delivered: int


@router.get("")
async def list_notifications(services: AppServices, db: Db) -> NotificationsOut:
    vehicle = await services.vehicles.find_vehicle(db)
    if vehicle is None:
        return NotificationsOut(unread=0, items=[])
    mine = (Event.vehicle_id == vehicle.id, Event.notified)
    items = await db.scalars(
        select(Event).where(*mine).order_by(Event.occurred_at.desc(), Event.id.desc()).limit(50)
    )
    unread = await db.scalar(
        select(func.count()).select_from(Event).where(*mine, Event.read_at.is_(None))
    )
    return NotificationsOut(
        unread=unread or 0, items=[NotificationOut.model_validate(i) for i in items]
    )


@router.post("/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_all_read(db: Db) -> None:
    await db.execute(
        update(Event).where(Event.notified, Event.read_at.is_(None)).values(read_at=utcnow())
    )
    await db.commit()


async def _dismiss(services: AppServices, db: Db, *where: ColumnElement[bool]) -> None:
    """Retire des notifications. L'événement reste dans l'historique."""
    vehicle = await services.vehicles.find_vehicle(db)
    if vehicle is None:
        return
    await db.execute(
        update(Event)
        .where(Event.vehicle_id == vehicle.id, Event.notified, *where)
        .values(notified=False, read_at=func.coalesce(Event.read_at, utcnow()))
    )
    await db.commit()


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_all(services: AppServices, db: Db) -> None:
    await _dismiss(services, db)


@router.post("/push", status_code=status.HTTP_204_NO_CONTENT)
async def subscribe(
    body: PushSubscriptionIn, auth: CurrentAuth, services: AppServices, db: Db
) -> None:
    if not services.settings.push_enabled:
        raise ServiceUnavailable("Les notifications ne sont pas configurées sur le serveur.")
    if not is_allowed_push_endpoint(body.endpoint):
        raise AppError("Ce service de notification n'est pas pris en charge.")
    await db.execute(delete(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    db.add(
        PushSubscription(
            user_id=auth[0].id,
            session_id=auth[1].id,
            endpoint=body.endpoint,
            p256dh=body.keys.p256dh,
            auth=body.keys.auth,
        )
    )
    await db.commit()


@router.delete("/push", status_code=status.HTTP_204_NO_CONTENT)
async def unsubscribe(body: PushUnsubscribeIn, user: CurrentUser, db: Db) -> None:
    await db.execute(
        delete(PushSubscription).where(
            PushSubscription.endpoint == body.endpoint, PushSubscription.user_id == user.id
        )
    )
    await db.commit()


@router.post("/push/test")
async def send_test(user: CurrentUser, services: AppServices) -> PushTestOut:
    if not services.settings.push_enabled:
        raise ServiceUnavailable("Les notifications ne sont pas configurées sur le serveur.")
    services.account_limiter.check(f"push-test:{user.id}")
    delivered = await services.notifier.push(
        title="MG Companion", body="Les notifications fonctionnent.", url="/", tag="test"
    )
    return PushTestOut(delivered=delivered)


# Après les routes /push, que ce chemin variable capturerait sinon.
@router.delete("/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_one(notification_id: int, services: AppServices, db: Db) -> None:
    await _dismiss(services, db, Event.id == notification_id)
