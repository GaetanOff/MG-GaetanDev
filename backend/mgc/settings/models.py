from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from mgc.core.db import Base, utcnow


class SaicAccount(Base):
    """Compte MG, chiffré. Une seule ligne."""

    __tablename__ = "saic_account"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    username_encrypted: Mapped[str] = mapped_column(String(1024))
    password_encrypted: Mapped[str] = mapped_column(String(1024))
    username_is_email: Mapped[bool] = mapped_column(default=True)
    phone_country_code: Mapped[str | None] = mapped_column(String(6))
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)


class PreferencesRow(Base):
    """Préférences de l'application. Une seule ligne."""

    __tablename__ = "preferences"
    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
