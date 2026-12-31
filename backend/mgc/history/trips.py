"""Détection des trajets et des pleins à partir des relevés.

L'API MG ne fournit pas de trajets. Un trajet est une hausse du kilométrage entre deux relevés. MG
signale les démarrages à part : ils datent les départs et séparent deux trajets, à condition qu'un
relevé donne le kilométrage de l'arrêt. Sinon, les deux sont comptés ensemble.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from mgc.history.models import Trip
from mgc.vehicle.models import Snapshot

MIN_MOVE_KM = 0.1
REFUEL_STEP_PCT = 5
MAX_GAP = timedelta(minutes=30)
# MG date un démarrage et le relevé qu'il provoque à quelques secondes près.
START_TOLERANCE = timedelta(seconds=5)
# Au-delà, l'heure de départ est fausse : le compteur a été relevé en retard.
MAX_AVERAGE_KMH = 150
# Un relevé écarté aussi proche du départ ne le précise pas : MG décale souvent celui du démarrage.
_SETTLING = timedelta(minutes=1)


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


@dataclass(frozen=True)
class Bounds:
    """Ce que prouvent des relevés écartés, reçus entre deux relevés justes."""

    # La voiture n'était pas encore partie, puis elle était déjà arrivée.
    still_at: datetime | None = None
    arrived_at: datetime | None = None


def refuelled_between(previous: Reading, current: Reading) -> bool:
    if previous.fuel_pct is None or current.fuel_pct is None:
        return False
    return current.fuel_pct - previous.fuel_pct >= REFUEL_STEP_PCT


def track(
    open_trip: Trip | None,
    previous: Reading,
    current: Reading,
    starts: Sequence[datetime] = (),
    bounds: Bounds = Bounds(),
) -> Trip | None:
    """Fait avancer le trajet en cours, ou en ouvre un. Renvoie un nouveau trajet à enregistrer.

    `starts` : démarrages signalés par MG depuis la fin du dernier trajet, à 5 secondes près.
    `bounds` : resserre les horaires, si la vitesse qui en résulte reste possible.
    """
    if current.odometer_km - previous.odometer_km < MIN_MOVE_KM:
        if open_trip is not None and current.engine_running is not True:
            open_trip.is_open = False
        return None

    shortest = timedelta(hours=(current.odometer_km - previous.odometer_km) / MAX_AVERAGE_KMH)
    moving_since = previous.captured_at
    created: Trip | None = None
    restarted_at = _restart(open_trip, previous, current, starts) if open_trip else None
    if open_trip is None or restarted_at or not _continues(open_trip, current, starts):
        if open_trip is not None:
            open_trip.is_open = False
        started_at, start_unknown = _departure(previous, current, starts, restarted_at)
        latest = current.captured_at - shortest
        if bounds.still_at and started_at + _SETTLING < bounds.still_at <= latest:
            since, until = bounds.still_at - START_TOLERANCE, _restart_floor(current)
            reported = min((s for s in starts if since <= s < until and s <= latest), default=None)
            started_at = reported or bounds.still_at
            start_unknown = start_unknown and reported is None
        moving_since = started_at
        open_trip = created = Trip(
            journey_id=current.journey_id,
            started_at=started_at,
            start_unknown=start_unknown,
            start_odometer_km=previous.odometer_km,
            fuel_start_pct=previous.fuel_pct,
            refuelled=False,
        )

    open_trip.ended_at = current.captured_at
    if bounds.arrived_at and bounds.arrived_at >= moving_since + shortest:
        open_trip.ended_at = bounds.arrived_at
    open_trip.end_odometer_km = current.odometer_km
    open_trip.fuel_end_pct = current.fuel_pct
    open_trip.refuelled = open_trip.refuelled or refuelled_between(previous, current)
    open_trip.end_latitude = current.latitude
    open_trip.end_longitude = current.longitude
    open_trip.is_open = current.engine_running is not False
    return created


def _continues(trip: Trip, current: Reading, starts: Sequence[datetime]) -> bool:
    # Un relevé capté au redémarrage porte déjà le numéro du trajet suivant, mais son kilométrage
    # est celui de l'arrivée : il termine d'abord ce trajet.
    at_restart = any(start >= _restart_floor(current) for start in starts)
    if trip.journey_id is not None and current.journey_id is not None and not at_restart:
        return trip.journey_id == current.journey_id
    return current.captured_at - trip.ended_at <= MAX_GAP


def _restart(
    trip: Trip, previous: Reading, current: Reading, starts: Sequence[datetime]
) -> datetime | None:
    """Dernier démarrage signalé depuis la fin du trajet, avant que la voiture reparte.

    Un démarrage postérieur au dernier relevé de l'arrêt ne compte pas : la voiture a pu rouler
    entre les deux, le kilométrage de l'arrêt est inconnu.
    """
    since = trip.ended_at - START_TOLERANCE
    if not trip.start_unknown:
        # Le démarrage qui a ouvert le trajet ne le coupe pas.
        since = max(since, trip.started_at + START_TOLERANCE)
    until = min(previous.captured_at + START_TOLERANCE, current.captured_at)
    return max((start for start in starts if since <= start <= until), default=None)


def _restart_floor(current: Reading) -> datetime:
    """À partir de cette date, un démarrage est celui que `current` montre, pas un départ."""
    if current.engine_running is False:
        return current.captured_at
    return current.captured_at - START_TOLERANCE


def _departure(
    previous: Reading,
    current: Reading,
    starts: Sequence[datetime],
    restarted_at: datetime | None,
) -> tuple[datetime, bool]:
    """Date le départ. Renvoie aussi True si elle n'est qu'un ordre de grandeur."""
    since, until = previous.captured_at - START_TOLERANCE, _restart_floor(current)
    reported = restarted_at or min((s for s in starts if since <= s < until), default=None)
    if previous.engine_running is not True:
        # MG a pu répéter ce relevé après le départ : sa dernière lecture ne prouve rien.
        return reported or min(previous.last_seen_at, current.captured_at), reported is None

    # MG répète le relevé capté au démarrage tant que la voiture roule : sa date est le départ.
    started_at = reported or min(previous.captured_at, current.captured_at)
    distance = current.odometer_km - previous.odometer_km
    latest = current.captured_at - timedelta(hours=distance / MAX_AVERAGE_KMH)
    if started_at <= latest:
        return started_at, False
    earlier = max((start for start in starts if start <= latest), default=None)
    return earlier or started_at, earlier is None
