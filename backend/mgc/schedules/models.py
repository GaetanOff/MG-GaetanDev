from __future__ import annotations

from datetime import date, datetime, time

from sqlalchemy import BigInteger, ForeignKey, Identity
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mgc.core.db import Base, utcnow


class ClimateSchedule(Base):
    """Chauffage programmé. L'heure est celle du fuseau du serveur, jours numérotés de 0 (lundi)."""

    __tablename__ = "climate_schedules"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    enabled: Mapped[bool] = mapped_column(default=True)
    start_time: Mapped[time]
    weekdays: Mapped[list[int]] = mapped_column(JSONB)
    # Seulement si la prévision est sous ce seuil, en °C. None : chaque fois.
    below_c: Mapped[int | None]
    # Jour local du dernier passage : un redémarrage ne relance pas le chauffage du jour.
    last_run_on: Mapped[date | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    # Une occurrence antérieure à la dernière modification ne part jamais.
    updated_at: Mapped[datetime] = mapped_column(default=utcnow)
