"""Réparation, à la mise à jour, des trajets regroupés, des départs et des fausses alertes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from alembic import command as alembic
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from mgc.cli import alembic_config
from mgc.core import config
from mgc.core.db import build_engine
from tests.conftest import fresh_database


def at(moment: str) -> datetime:
    """« 30 14:24:49 » : jour de décembre 2026 et heure UTC."""
    return datetime.strptime(f"2026-12-{moment}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)


# (relevé, dernière lecture, km, jauge, moteur, trajet MG)
SNAPSHOTS = [
    # Un plein pendant l'arrêt, connu seulement au redémarrage.
    ("29 08:00:00", "29 08:18:00", 1567, 22, True, 30),
    ("29 08:20:00", "29 08:28:00", 1579, 100, True, 31),
    ("29 08:30:00", "29 08:50:00", 1585, 99, False, 32),
    # 25 km en 3 minutes : MG répétait le relevé d'avant le départ.
    ("29 09:00:00", "29 11:57:00", 1585, 99, False, None),
    ("29 12:00:00", "29 12:30:00", 1610, 96, False, None),
    # Redémarrage à 13 h 30, sans relevé.
    ("29 13:00:00", "29 13:15:00", 1610, 96, True, None),
    ("29 13:20:00", "29 13:45:00", 1620, 95, True, None),
    ("29 13:50:00", "29 14:00:00", 1632, 94, False, None),
    # 2 km en 17 secondes : la voiture roulait depuis 10:04:49.
    ("30 10:10:23", "30 10:10:23", 2532, 41, True, None),
    ("30 10:10:40", "30 13:50:00", 2534, 40, False, None),
    # Deux redémarrages pendant le même arrêt.
    ("30 13:56:43", "30 14:20:00", 2534, 40, True, None),
    ("30 14:24:49", "30 14:29:00", 2540, 38, True, None),
    ("30 14:30:28", "30 14:45:00", 2540, 38, True, None),
    ("30 14:47:22", "30 14:58:00", 2544, 37, False, None),
    # Toujours en route au moment de la mise à jour.
    ("30 15:00:00", "30 15:15:00", 2544, 37, True, None),
    ("30 15:20:00", "30 15:24:00", 2550, 36, True, None),
    ("30 15:25:00", "30 15:35:00", 2550, 36, True, None),
    ("30 15:40:00", "30 15:45:00", 2556, 35, True, None),
]
# Relevé faux, déjà écarté, au moment exact du redémarrage sans relevé.
DISCARDED = ("29 13:30:00", "29 13:30:00", 1625, 3, True, None)
# (départ, arrivée, km de départ, km d'arrivée, jauge de départ, jauge d'arrivée, plein, trajet MG,
# en cours)
TRIPS = [
    ("29 08:00:00", "29 08:30:00", 1567, 1585, 22, 99, True, 31, False),
    ("29 11:57:00", "29 12:00:00", 1585, 1610, 99, 96, False, None, False),
    ("29 13:00:00", "29 13:50:00", 1610, 1632, 96, 94, False, None, False),
    ("30 10:10:23", "30 10:10:40", 2532, 2534, 41, 40, False, None, False),
    ("30 13:56:43", "30 14:47:22", 2534, 2544, 40, 37, False, None, False),
    ("30 15:00:00", "30 15:40:00", 2544, 2556, 37, 35, False, None, True),
]
STARTS = [
    *("28 11:16:37", "28 11:16:40"),
    *("29 08:00:00", "29 08:20:01", "29 13:00:00", "29 13:30:00"),
    *("30 10:04:49", "30 13:56:43", "30 14:24:50", "30 14:24:50", "30 14:24:50", "30 14:30:28"),
    *("30 15:00:00", "30 15:25:00"),
]
ALERTS_WHILE_DRIVING = ["29 13:21:00", "30 10:08:00", "30 14:17:00", "30 15:25:00"]
ALERTS_WHILE_PARKED = ["29 12:40:00", "30 14:47:22", "30 16:00:00"]


async def _add(db: AsyncConnection, table: str, **values: Any) -> None:
    names = ", ".join(values)
    marks = ", ".join(f"CAST(:{n} AS jsonb)" if n == "data" else f":{n}" for n in values)
    await db.execute(text(f"INSERT INTO {table} ({names}) VALUES ({marks})"), values)


async def _add_snapshot(db: AsyncConnection, row: tuple[Any, ...], *, discarded: bool) -> None:
    captured, seen, km, fuel, running, journey = row
    data = {"engine_running": running, "latitude": km / 100, "longitude": -km / 1000}
    await _add(
        db,
        "snapshots",
        vehicle_id=1,
        source="cache",
        captured_at=at(captured),
        last_seen_at=at(seen),
        odometer_km=km,
        fuel_pct=fuel,
        journey_id=journey,
        data=json.dumps(data),
        discarded=discarded,
    )


async def _fill(engine: AsyncEngine) -> None:
    async with engine.begin() as db:
        await db.execute(
            text(
                "INSERT INTO vehicles (vin_hash, vin_suffix, name, commands, created_at, state,"
                " unlocked_alert_sent, active_alerts)"
                " VALUES ('h', '000001', 'MG3', '[]', now(), '{}', false, '[]')"
            )
        )
        for row in SNAPSHOTS:
            await _add_snapshot(db, row, discarded=False)
        await _add_snapshot(db, DISCARDED, discarded=True)
        for start, end, from_km, to_km, fuel, fuel_end, refuelled, journey, is_open in TRIPS:
            await _add(
                db,
                "trips",
                vehicle_id=1,
                journey_id=journey,
                started_at=at(start),
                ended_at=at(end),
                start_odometer_km=from_km,
                end_odometer_km=to_km,
                fuel_start_pct=fuel,
                fuel_end_pct=fuel_end,
                refuelled=refuelled,
                is_open=is_open,
                end_latitude=to_km / 100,
                end_longitude=-to_km / 1000,
            )
        events = [("vehicle_start", moment) for moment in STARTS]
        events += [("unlocked", m) for m in ALERTS_WHILE_DRIVING + ALERTS_WHILE_PARKED]
        events += [("alarm", "30 14:17:00"), ("alarm", "30 14:17:02")]
        for index, (type_, moment) in enumerate(events):
            await _add(
                db,
                "events",
                vehicle_id=1,
                type=type_,
                title=type_,
                body="",
                occurred_at=at(moment),
                notified=True,
                external_id=str(index),
            )


@pytest.fixture
async def repaired(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncEngine]:
    url = await fresh_database("mgc_test_repair_trips", "0010")
    engine = build_engine(url)
    await _fill(engine)
    monkeypatch.setenv("DATABASE_URL", url)
    config.get_settings.cache_clear()
    await asyncio.to_thread(alembic.upgrade, alembic_config(), "0011")
    yield engine
    await engine.dispose()
    config.get_settings.cache_clear()


async def _rows(engine: AsyncEngine, query: str) -> list[tuple[Any, ...]]:
    async with engine.connect() as db:
        return [tuple(row) for row in await db.execute(text(query))]


async def _trips(engine: AsyncEngine, columns: str) -> list[tuple[Any, ...]]:
    return await _rows(engine, f"SELECT {columns} FROM trips ORDER BY ended_at")


async def _events(engine: AsyncEngine, type_: str) -> list[datetime]:
    query = f"SELECT occurred_at FROM events WHERE type = '{type_}' ORDER BY occurred_at, id"
    return [row[0] for row in await _rows(engine, query)]


async def test_trips_are_split_and_departures_corrected(repaired: AsyncEngine) -> None:
    columns = "start_odometer_km, end_odometer_km, started_at, ended_at, start_unknown, is_open"
    assert await _trips(repaired, columns) == [
        (1567, 1579, at("29 08:00:00"), at("29 08:20:00"), False, False),
        (1579, 1585, at("29 08:20:01"), at("29 08:30:00"), False, False),
        (1585, 1610, at("29 11:57:00"), at("29 12:00:00"), True, False),
        (1610, 1632, at("29 13:00:00"), at("29 13:50:00"), False, False),
        (2532, 2534, at("30 10:04:49"), at("30 10:10:40"), False, False),
        (2534, 2540, at("30 13:56:43"), at("30 14:24:49"), False, False),
        (2540, 2544, at("30 14:30:28"), at("30 14:47:22"), False, False),
        (2544, 2550, at("30 15:00:00"), at("30 15:20:00"), False, False),
        (2550, 2556, at("30 15:25:00"), at("30 15:40:00"), False, True),
    ]


async def test_each_part_has_its_own_gauge_and_position(repaired: AsyncEngine) -> None:
    rows = await _trips(repaired, "fuel_start_pct, fuel_end_pct, refuelled, journey_id")
    assert rows[:2] == [(22, 100, True, 31), (100, 99, False, 32)], "plein du premier morceau"
    assert rows[5:7] == [(40, 38, False, None), (38, 37, False, None)]
    places = await _trips(repaired, "end_odometer_km, end_latitude, end_longitude")
    assert all((lat, lon) == (km / 100, -km / 1000) for km, lat, lon in places)


async def test_distance_does_not_change(repaired: AsyncEngine) -> None:
    distances = await _trips(repaired, "end_odometer_km - start_odometer_km")
    assert sum(row[0] for row in distances) == sum(trip[3] - trip[2] for trip in TRIPS)


async def test_repeated_starts_are_removed(repaired: AsyncEngine) -> None:
    kept = [at(moment) for moment in dict.fromkeys(STARTS) if moment != "28 11:16:40"]
    assert await _events(repaired, "vehicle_start") == kept
    assert len(await _events(repaired, "alarm")) == 2, "deux alarmes proches restent deux alarmes"


async def test_only_alerts_raised_while_driving_are_removed(repaired: AsyncEngine) -> None:
    assert await _events(repaired, "unlocked") == [at(moment) for moment in ALERTS_WHILE_PARKED]


async def test_going_back_only_removes_the_column(repaired: AsyncEngine) -> None:
    before = await _trips(repaired, "id, started_at, ended_at, start_odometer_km")
    await asyncio.to_thread(alembic.downgrade, alembic_config(), "0010")
    assert await _trips(repaired, "id, started_at, ended_at, start_odometer_km") == before
    column = "SELECT 1 FROM information_schema.columns WHERE column_name = 'start_unknown'"
    assert await _rows(repaired, column) == []
