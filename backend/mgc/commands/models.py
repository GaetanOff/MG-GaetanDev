from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from mgc.core.db import Base, utcnow


class CommandStatus(StrEnum):
    QUEUED = "queued"
    SENT = "sent"
    PROCESSING = "processing"
    CONFIRMED = "confirmed"
    RECEIVED = "received"
    UNCONFIRMED = "unconfirmed"
    FAILED = "failed"


ACTIVE_STATUSES = (CommandStatus.QUEUED, CommandStatus.SENT, CommandStatus.PROCESSING)


class CommandSource(StrEnum):
    """Qui a demandé la commande."""

    APP = "app"
    SCHEDULE = "schedule"
    SHORTCUT = "shortcut"


class Command(Base):
    __tablename__ = "commands"
    __table_args__ = (
        Index("ix_commands_vehicle_created", "vehicle_id", "created_at"),
        UniqueConstraint("user_id", "idempotency_key", name="uq_commands_user_idempotency"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    type: Mapped[str] = mapped_column(String(24))
    params: Mapped[dict[str, Any]] = mapped_column(default=dict)
    source: Mapped[str] = mapped_column(
        String(16), default=CommandSource.APP, server_default=CommandSource.APP
    )
    status: Mapped[str] = mapped_column(String(16), default=CommandStatus.QUEUED)
    error_code: Mapped[str | None] = mapped_column(String(40))
    detail: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    sent_at: Mapped[datetime | None]
    accepted_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
