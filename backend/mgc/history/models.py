from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, ForeignKey, Identity, Index
from sqlalchemy.orm import Mapped, mapped_column

from mgc.core.db import Base


class Trip(Base):
    """Trajet déduit des relevés. Les horaires sont des bornes, pas des mesures."""

    __tablename__ = "trips"
    __table_args__ = (Index("ix_trips_vehicle_ended", "vehicle_id", "ended_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    journey_id: Mapped[int | None] = mapped_column(BigInteger)
    # Dernier relevé à l'arrêt avant le départ, et premier relevé montrant la distance complète.
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    start_odometer_km: Mapped[float]
    end_odometer_km: Mapped[float]
    fuel_start_pct: Mapped[int | None]
    fuel_end_pct: Mapped[int | None]
    # Aucun relevé ni message ne date le départ : `started_at` ne sert alors qu'au tri.
    start_unknown: Mapped[bool] = mapped_column(default=False, server_default="false")
    refuelled: Mapped[bool] = mapped_column(default=False)
    is_open: Mapped[bool] = mapped_column(default=True)
    end_latitude: Mapped[float | None]
    end_longitude: Mapped[float | None]

    @property
    def distance_km(self) -> float:
        return round(self.end_odometer_km - self.start_odometer_km, 1)
