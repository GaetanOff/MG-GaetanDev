from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Identity, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from mgc.core.db import Base, utcnow


class AppMeta(Base):
    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(255))


class Vehicle(Base):
    __tablename__ = "vehicles"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    vin_hash: Mapped[str] = mapped_column(String(64), unique=True)
    vin_suffix: Mapped[str] = mapped_column(String(6))
    name: Mapped[str] = mapped_column(String(80))
    model_year: Mapped[str | None] = mapped_column(String(16))
    series: Mapped[str | None] = mapped_column(String(40))
    color: Mapped[str | None] = mapped_column(String(60))
    commands: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)

    # État consolidé : {champ: {"v": valeur, "at": date d'observation}}
    state: Mapped[dict[str, Any]] = mapped_column(default=dict)
    captured_at: Mapped[datetime | None]
    # Kilométrage de la dernière position mesurée : au-delà, la voiture a roulé sans GPS.
    position_odometer_km: Mapped[float | None]
    # Kilométrage auquel l'autonomie affichée a été donnée pour la première fois.
    range_odometer_km: Mapped[float | None]

    last_attempt_at: Mapped[datetime | None]
    last_success_at: Mapped[datetime | None]
    last_live_at: Mapped[datetime | None]
    last_error_code: Mapped[str | None] = mapped_column(String(40))
    last_error_at: Mapped[datetime | None]
    unlocked_since: Mapped[datetime | None]
    unlocked_alert_sent: Mapped[bool] = mapped_column(default=False)
    # Lecture directe faite avant l'alerte, même sans réponse : une seule par arrêt.
    lock_checked_at: Mapped[datetime | None]
    active_alerts: Mapped[list[str]] = mapped_column(JSONB, default=list)
    # Kilométrage invraisemblable en attente de confirmation, date du dernier relevé compté et
    # nombre de relevés concordants.
    suspect_odometer_km: Mapped[float | None]
    suspect_captured_at: Mapped[datetime | None]
    suspect_readings: Mapped[int] = mapped_column(default=0, server_default="0")
    # Dernier relevé de la référence remplacée. Sans clé étrangère : `snapshots` dépend déjà d'ici.
    former_snapshot_id: Mapped[int | None] = mapped_column(BigInteger)
    last_message_id: Mapped[str | None] = mapped_column(String(64))
    messages_checked_at: Mapped[datetime | None]


class Snapshot(Base):
    """Relevé tel que reçu. Un relevé identique au précédent prolonge seulement `last_seen_at`."""

    __tablename__ = "snapshots"
    __table_args__ = (Index("ix_snapshots_vehicle_captured", "vehicle_id", "captured_at"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    vehicle_id: Mapped[int] = mapped_column(ForeignKey("vehicles.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(8))
    captured_at: Mapped[datetime]
    last_seen_at: Mapped[datetime]
    odometer_km: Mapped[float]
    fuel_pct: Mapped[int | None]
    fuel_range_km: Mapped[float | None]
    journey_id: Mapped[int | None] = mapped_column(BigInteger)
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    # Relevé reconnu faux après coup : gardé tel que reçu, mais ignoré partout.
    discarded: Mapped[bool] = mapped_column(default=False, server_default="false")
