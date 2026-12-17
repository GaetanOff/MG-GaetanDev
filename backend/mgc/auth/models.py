from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mgc.core.db import Base, utcnow


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    # Validation en deux étapes. Le secret est chiffré par la clé maîtresse. Tant que
    # `totp_enabled_at` est vide, il attend d'être confirmé par un premier code.
    totp_secret: Mapped[str | None] = mapped_column(Text)
    totp_enabled_at: Mapped[datetime | None]
    # Dernière période acceptée : un code intercepté ne resservira pas.
    totp_last_step: Mapped[int | None] = mapped_column(BigInteger)
    # Empreintes des codes de secours encore inutilisés.
    recovery_codes: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow)
    expires_at: Mapped[datetime]
    # Mot de passe ressaisi : les commandes sensibles sont permises jusqu'à cette heure.
    confirmed_until: Mapped[datetime | None]
    # Type d'appareil, pour que le propriétaire reconnaisse les siens.
    device: Mapped[str] = mapped_column(String(40), default="", server_default="")
