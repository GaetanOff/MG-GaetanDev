from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, ForeignKey, Identity, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mgc.core.db import Base, utcnow


class EventType(StrEnum):
    UNLOCKED = "unlocked"
    SYNC_ERROR = "sync_error"
    COMMAND_FAILED = "command_failed"
    VEHICLE_INFO = "vehicle_info"
    REFUEL = "refuel"
    ALARM = "alarm"
    VEHICLE_START = "vehicle_start"
    SCHEDULE = "schedule"


class Event(Base):
    """Fait daté du journal. `notified` : il apparaît aussi dans les notifications."""

    __tablename__ = "events"
    __table_args__ = (
        Index("ix_events_vehicle_occurred", "vehicle_id", "occurred_at"),
        UniqueConstraint("vehicle_id", "external_id", name="uq_events_vehicle_external"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(24))
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(400), default="")
    occurred_at: Mapped[datetime] = mapped_column(default=utcnow)
    notified: Mapped[bool] = mapped_column(default=False)
    read_at: Mapped[datetime | None]
    # Identifiant du message MG à l'origine de l'événement.
    external_id: Mapped[str | None] = mapped_column(String(64))


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # L'abonnement disparaît avec la session de l'appareil : déconnecter un téléphone perdu
    # coupe aussi ses alertes.
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("user_sessions.id", ondelete="CASCADE")
    )
    endpoint: Mapped[str] = mapped_column(String(1024), unique=True)
    p256dh: Mapped[str] = mapped_column(String(255))
    auth: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
