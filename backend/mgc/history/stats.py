"""Statistiques dérivées. Toute consommation est une estimation, donnée avec son incertitude."""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from itertools import pairwise
from zoneinfo import ZoneInfo

from pydantic import BaseModel

from mgc.history.models import Trip
from mgc.history.trips import REFUEL_STEP_PCT

# La jauge est au pas de 1 %. Entre deux lectures arrondies, l'erreur atteint 1 point.
GAUGE_ERROR_PCT = 1.0
MIN_USED_PCT = 3
# Incertitude maximale d'un trajet, en L/100 km. Sur 6 km, 1 % de 36 L fait déjà 6 L/100 km :
# la baisse de jauge se répartit mal entre trajets courts et proches, la valeur n'aurait aucun sens.
MAX_TRIP_MARGIN = 1.5


class Consumption(BaseModel):
    """Consommation estimée en L/100 km, à plus ou moins `margin`."""

    value: float
    margin: float
    litres: float


def _estimate(
    used_pct: float, segments: int, distance_km: float, tank_l: float
) -> Consumption | None:
    if used_pct < MIN_USED_PCT or distance_km <= 0:
        return None
    litres = used_pct * tank_l / 100
    margin_l = segments * GAUGE_ERROR_PCT * tank_l / 100
    return Consumption(
        value=round(litres / distance_km * 100, 1),
        margin=math.ceil(margin_l / distance_km * 1000) / 10,
        litres=round(litres, 1),
    )


def trip_consumption(trip: Trip, tank_l: float) -> Consumption | None:
    if trip.refuelled or trip.fuel_start_pct is None or trip.fuel_end_pct is None:
        return None
    result = _estimate(trip.fuel_start_pct - trip.fuel_end_pct, 1, trip.distance_km, tank_l)
    if result is None or result.margin > MAX_TRIP_MARGIN:
        return None
    return result


@dataclass(frozen=True)
class FuelPoint:
    at: datetime
    odometer_km: float
    fuel_pct: int


def _split_at_refuels(points: Sequence[FuelPoint]) -> list[list[FuelPoint]]:
    if not points:
        return []
    segments = [[points[0]]]
    for previous, current in pairwise(points):
        if current.fuel_pct - previous.fuel_pct >= REFUEL_STEP_PCT:
            segments.append([])
        segments[-1].append(current)
    return segments


def period_consumption(points: Sequence[FuelPoint], tank_l: float) -> Consumption | None:
    """Additionne les baisses de jauge entre deux pleins."""
    used = distance = 0.0
    counted = 0
    for segment in _split_at_refuels(points):
        driven = segment[-1].odometer_km - segment[0].odometer_km
        if driven > 0:
            used += segment[0].fuel_pct - segment[-1].fuel_pct
            distance += driven
            counted += 1
    return _estimate(used, counted, distance, tank_l)


class StatsRange(StrEnum):
    MONTH = "30d"
    QUARTER = "90d"
    YEAR = "1y"

    @property
    def days(self) -> int:
        return {"30d": 30, "90d": 90, "1y": 365}[self.value]


class DistanceBucket(BaseModel):
    start: date
    distance_km: float
    trips: int


class ConsumptionBucket(BaseModel):
    start: date
    consumption: Consumption | None


class OdometerPoint(BaseModel):
    at: datetime
    km: float


def _bucket_start(day: date, unit: str) -> date:
    if unit == "week":
        return day - timedelta(days=day.weekday())
    if unit == "month":
        return day.replace(day=1)
    return day


def _next_bucket(start: date, unit: str) -> date:
    if unit == "week":
        return start + timedelta(days=7)
    if unit == "month":
        return (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return start + timedelta(days=1)


def _bucket_starts(first: date, last: date, unit: str) -> Iterable[date]:
    current = _bucket_start(first, unit)
    while current <= last:
        yield current
        current = _next_bucket(current, unit)


def distance_buckets(
    trips: Sequence[Trip], first: date, last: date, unit: str, tz: ZoneInfo
) -> list[DistanceBucket]:
    distances = dict.fromkeys(_bucket_starts(first, last, unit), 0.0)
    counts = dict.fromkeys(distances, 0)
    for trip in trips:
        start = _bucket_start(trip.ended_at.astimezone(tz).date(), unit)
        if start in distances:
            distances[start] += trip.distance_km
            counts[start] += 1
    return [
        DistanceBucket(start=start, distance_km=round(distance, 1), trips=counts[start])
        for start, distance in distances.items()
    ]


def consumption_buckets(
    points: Sequence[FuelPoint], first: date, last: date, unit: str, tz: ZoneInfo, tank_l: float
) -> list[ConsumptionBucket]:
    result = []
    for start in _bucket_starts(first, last, unit):
        end = _next_bucket(start, unit)
        inside = [p for p in points if start <= p.at.astimezone(tz).date() < end]
        before = [p for p in points if p.at.astimezone(tz).date() < start]
        # Le dernier point d'avant sert de départ, sinon le premier trajet serait perdu.
        window = [*before[-1:], *inside] if inside else []
        result.append(
            ConsumptionBucket(start=start, consumption=period_consumption(window, tank_l))
        )
    return result
