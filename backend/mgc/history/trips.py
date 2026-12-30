"""Détection des trajets et des pleins à partir des relevés.

L'API MG ne fournit pas de trajets. Un trajet est une hausse du kilométrage entre deux relevés ;
deux trajets courts entre deux lectures sont donc comptés ensemble.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from mgc.history.models import Trip
from mgc.vehicle.models import Snapshot

MIN_MOVE_KM = 0.1
REFUEL_STEP_PCT = 5
MAX_GAP = timedelta(minutes=30)


@dataclass(frozen=True)
class Reading:
    captured_at: datetime
    last_seen_at: datetime
    odometer_km: float
    fuel_pct: int | None = None
    journey_id: int | None = None
    engine_running: bool | None = None
    latitude: float | None = None
    longitude: float | None = None

    @classmethod
    def from_snapshot(cls, snapshot: Snapshot) -> Reading:
        return cls(
            captured_at=snapshot.captured_at,
            last_seen_at=snapshot.last_seen_at,
            odometer_km=snapshot.odometer_km,
            fuel_pct=snapshot.fuel_pct,
            journey_id=snapshot.journey_id,
            engine_running=snapshot.data.get("engine_running"),
            latitude=snapshot.data.get("latitude"),
            longitude=snapshot.data.get("longitude"),
        )


def refuelled_between(previous: Reading, current: Reading) -> bool:
    if previous.fuel_pct is None or current.fuel_pct is None:
        return False
    return current.fuel_pct - previous.fuel_pct >= REFUEL_STEP_PCT


def track(open_trip: Trip | None, previous: Reading, current: Reading) -> Trip | None:
    """Fait avancer le trajet en cours, ou en ouvre un. Renvoie un nouveau trajet à enregistrer."""
    if current.odometer_km - previous.odometer_km < MIN_MOVE_KM:
        if open_trip is not None and current.engine_running is not True:
            open_trip.is_open = False
        return None

    created: Trip | None = None
    # MG répète le relevé capté au démarrage tant que la voiture roule : sa date est le départ.
    left_at = previous.captured_at if previous.engine_running else previous.last_seen_at
    if open_trip is None or not _continues(open_trip, current):
        if open_trip is not None:
            open_trip.is_open = False
        open_trip = created = Trip(
            journey_id=current.journey_id,
            started_at=min(left_at, current.captured_at),
            start_odometer_km=previous.odometer_km,
            fuel_start_pct=previous.fuel_pct,
            refuelled=False,
        )

    open_trip.ended_at = current.captured_at
    open_trip.end_odometer_km = current.odometer_km
    open_trip.fuel_end_pct = current.fuel_pct
    open_trip.refuelled = open_trip.refuelled or refuelled_between(previous, current)
    open_trip.end_latitude = current.latitude
    open_trip.end_longitude = current.longitude
    open_trip.is_open = current.engine_running is not False
    return created


def _continues(trip: Trip, current: Reading) -> bool:
    if trip.journey_id is not None and current.journey_id is not None:
        return trip.journey_id == current.journey_id
    return current.captured_at - trip.ended_at <= MAX_GAP
