from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from mgc.history.models import Trip
from mgc.history.stats import (
    FuelPoint,
    consumption_buckets,
    distance_buckets,
    period_consumption,
    trip_consumption,
)
from mgc.history.trips import Reading, track

START = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)
PARIS = ZoneInfo("Europe/Paris")
TANK = 36.0


def reading(
    minutes: float,
    km: float,
    fuel: int | None = 50,
    *,
    journey: int | None = None,
    running: bool | None = False,
    seen: float | None = None,
) -> Reading:
    at = START + timedelta(minutes=minutes)
    return Reading(
        captured_at=at,
        last_seen_at=at if seen is None else START + timedelta(minutes=seen),
        odometer_km=km,
        fuel_pct=fuel,
        journey_id=journey,
        engine_running=running,
    )


def test_parked_car_makes_no_trip() -> None:
    assert track(None, reading(0, 100), reading(15, 100)) is None


def test_trip_starts_at_last_known_parked_moment() -> None:
    """La voiture garée depuis la veille n'est pas partie la veille."""
    trip = track(None, reading(-900, 100, 50, seen=0), reading(22, 112.4, 48))
    assert trip is not None
    assert trip.started_at == START
    assert trip.ended_at == START + timedelta(minutes=22)
    assert trip.distance_km == 12.4
    assert trip.is_open is False


def test_trip_starts_when_the_engine_does() -> None:
    """MG capte un relevé au démarrage, puis le répète pendant tout le trajet."""
    trip = track(None, reading(0, 100, running=True, seen=50), reading(51, 145))
    assert trip is not None
    assert trip.started_at == START


def test_moving_readings_extend_the_same_trip() -> None:
    first = track(None, reading(0, 100), reading(5, 104, running=True))
    assert first is not None
    assert first.is_open
    assert track(first, reading(5, 104, running=True), reading(12, 109)) is None
    assert first.distance_km == 9.0
    assert first.is_open is False


def test_new_journey_id_starts_a_new_trip() -> None:
    first = track(None, reading(0, 100), reading(5, 104, journey=7, running=None))
    second = track(first, reading(5, 104, journey=7), reading(10, 106, journey=8, running=None))
    assert first is not None
    assert second is not None
    assert first.is_open is False
    assert first.distance_km == 4.0
    assert second.distance_km == 2.0


def test_refuel_during_trip_cancels_its_consumption() -> None:
    trip = track(None, reading(0, 100, 12), reading(60, 160, 90))
    assert trip is not None
    assert trip.refuelled
    assert trip_consumption(trip, TANK) is None


def make_trip(km: float, start: int, end: int) -> Trip:
    return Trip(
        started_at=START,
        ended_at=START + timedelta(hours=1),
        start_odometer_km=100,
        end_odometer_km=100 + km,
        fuel_start_pct=start,
        fuel_end_pct=end,
        refuelled=False,
    )


def test_trip_consumption_comes_with_its_margin() -> None:
    result = trip_consumption(make_trip(80, 60, 50), TANK)
    assert result is not None
    assert result.value == 4.5  # 10 % de 36 L sur 80 km
    assert result.margin == pytest.approx(0.5, abs=0.06)


def test_short_trip_has_no_consumption() -> None:
    assert trip_consumption(make_trip(12, 60, 58), TANK) is None


def test_trip_too_short_for_the_gauge_has_no_consumption() -> None:
    # 4 % sur 6 km donnerait 24 L/100 km ± 6 : un cran de jauge écrase le trajet.
    assert trip_consumption(make_trip(6, 60, 56), TANK) is None
    # 3 % sur 44 km reste lisible : ± 0,9.
    assert trip_consumption(make_trip(44, 60, 57), TANK) is not None


def point(hours: float, km: float, fuel: int) -> FuelPoint:
    return FuelPoint(at=START + timedelta(hours=hours), odometer_km=km, fuel_pct=fuel)


def test_period_consumption_ignores_refuels() -> None:
    points = [point(0, 0, 50), point(1, 400, 5), point(2, 400, 95), point(3, 800, 50)]
    result = period_consumption(points, TANK)
    assert result is not None
    assert result.litres == 32.4  # 45 % + 45 %
    assert result.value == pytest.approx(4.0, abs=0.1)


def test_gauge_noise_is_not_a_refuel() -> None:
    points = [point(0, 0, 50), point(1, 100, 45), point(2, 120, 46), point(3, 200, 40)]
    result = period_consumption(points, TANK)
    assert result is not None
    assert result.litres == 3.6


def test_no_data_gives_no_consumption() -> None:
    assert period_consumption([], TANK) is None
    assert period_consumption([point(0, 10, 50)], TANK) is None


def test_distance_is_grouped_by_local_day() -> None:
    """23 h 30 UTC est déjà le lendemain à Paris."""
    trip = make_trip(10, 50, 49)
    trip.ended_at = datetime(2026, 12, 15, 23, 30, tzinfo=UTC)
    buckets = distance_buckets([trip], date(2026, 12, 15), date(2026, 12, 16), "day", PARIS)
    assert [(b.start.day, b.distance_km, b.trips) for b in buckets] == [(15, 0.0, 0), (16, 10.0, 1)]


def test_empty_week_is_a_gap_not_a_zero() -> None:
    points = [point(0, 0, 60), point(5, 200, 35)]
    buckets = consumption_buckets(
        points, date(2026, 12, 7), date(2026, 12, 16), "week", PARIS, TANK
    )
    assert buckets[0].consumption is None
    assert buckets[1].consumption is not None
