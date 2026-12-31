"""Réparation, à la mise à jour, de ce que d'anciens relevés ont faussé."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from alembic import command as alembic
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from mgc.cli import alembic_config
from mgc.core import config
from mgc.core.db import build_engine
from tests.conftest import fresh_database
from tests.test_repair_trips import _add, _rows, at


@asynccontextmanager
async def upgraded(
    monkeypatch: pytest.MonkeyPatch, revision: str, fill: Any
) -> AsyncIterator[AsyncEngine]:
    """Base remplie par `fill` juste avant la migration `revision`, puis mise à niveau."""
    url = await fresh_database("mgc_test_repair_readings", f"{int(revision) - 1:04}")
    engine = build_engine(url)
    async with engine.begin() as db:
        await fill(db)
    monkeypatch.setenv("DATABASE_URL", url)
    config.get_settings.cache_clear()
    try:
        await asyncio.to_thread(alembic.upgrade, alembic_config(), revision)
        yield engine
    finally:
        config.get_settings.cache_clear()
        await engine.dispose()


async def add_vehicle(db: AsyncConnection, state: dict[str, Any] | None = None) -> None:
    await db.execute(
        text(
            "INSERT INTO vehicles (vin_hash, vin_suffix, name, commands, created_at, state,"
            " unlocked_alert_sent, active_alerts)"
            " VALUES ('h', '000001', 'MG3', '[]', now(), CAST(:state AS jsonb), false, '[]')"
        ),
        {"state": json.dumps(state or {})},
    )


async def add_snapshot(
    db: AsyncConnection,
    moment: str,
    km: float,
    fuel: int | None = None,
    *,
    source: str = "cache",
    discarded: bool = False,
    **data: Any,
) -> None:
    await _add(
        db,
        "snapshots",
        vehicle_id=1,
        source=source,
        captured_at=at(moment),
        last_seen_at=at(moment),
        odometer_km=km,
        fuel_pct=fuel,
        data=json.dumps(data),
        discarded=discarded,
    )


# Position recopiée (0013)

HERE, BEFORE = {"latitude": 44.8625, "longitude": -0.5505}, {"latitude": 44.8412, "longitude": -0.6}


def stamped(place: dict[str, float], moment: str) -> dict[str, Any]:
    return place | {"position_at": at(moment).isoformat()}


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        # Recopiée à deux arrivées : elle retrouve la date et le kilométrage de sa mesure.
        ([(HERE, "19 12:30:00", 1200, "cache")], ("19 12:30:00", 1200)),
        # Mesurée de nouveau par une lecture directe : elle est confirmée là.
        (
            [(HERE, "19 12:30:00", 1200, "cache"), (HERE, "19 13:50:00", 1209, "live")],
            ("19 13:50:00", 1209),
        ),
    ],
    ids=["recopiée", "confirmée"],
)
async def test_copied_position_gets_its_date_back(
    monkeypatch: pytest.MonkeyPatch, rows: list[Any], expected: tuple[str, float]
) -> None:
    latest = [(HERE, "19 13:40:00", 1209, "cache"), (HERE, "19 15:44:00", 1213, "cache")]
    history = [(BEFORE, "19 08:00:00", 1190, "cache"), *rows, *latest]

    async def fill(db: AsyncConnection) -> None:
        shown = stamped(HERE, "19 15:44:00")
        seen = at("19 15:44:00").isoformat()
        await add_vehicle(db, {key: {"v": value, "at": seen} for key, value in shown.items()})
        for place, moment, km, source in history:
            await add_snapshot(db, moment, km, source=source, **stamped(place, moment))
        # Relevés faux ou sans position : ils ne comptent pas.
        await add_snapshot(db, "19 15:50:00", 1213)
        await add_snapshot(
            db, "19 15:55:00", 90_000, discarded=True, **stamped(BEFORE, "19 15:55:00")
        )

    async with upgraded(monkeypatch, "0013", fill) as engine:
        ((position_at, km),) = await _rows(
            engine, "SELECT state->'position_at'->>'v', position_odometer_km FROM vehicles"
        )
    assert (position_at, km) == (at(expected[0]).isoformat(), expected[1])


async def test_car_without_position_stays_without(monkeypatch: pytest.MonkeyPatch) -> None:
    async with upgraded(monkeypatch, "0013", add_vehicle) as engine:
        assert await _rows(engine, "SELECT state, position_odometer_km FROM vehicles") == [
            ({}, None)
        ]


# Litres des pleins (0014)


async def test_recorded_refuels_get_the_fuel_burnt(monkeypatch: pytest.MonkeyPatch) -> None:
    refuels = {
        "22 09:00:00": "De 22 % à 100 %, soit environ 28 L.",
        "27 09:00:00": "De 79 % à 100 %, soit environ 8 L.",
        "29 09:00:00": "De 72 % à 100 %, soit environ 10 L.",
        # Sans relevé correspondant, rien ne permet de corriger.
        "30 09:00:00": "De 40 % à 90 %, soit environ 18 L.",
    }

    async def fill(db: AsyncConnection) -> None:
        await add_vehicle(db)
        for moment, km, fuel in [
            ("16 08:00:00", 1061, 100),
            ("22 08:00:00", 1581, 22),
            ("22 09:00:00", 1582, 100),
            ("27 08:00:00", 1722, 79),
            ("27 09:00:00", 1912, 100),
            ("29 08:00:00", 2116, 72),
            ("29 08:30:00", 2149, None),
            ("29 09:00:00", 2149, 100),
        ]:
            await add_snapshot(db, moment, km, fuel)
        await add_snapshot(db, "29 08:45:00", 137_536, 3, discarded=True)
        for index, (moment, body) in enumerate(refuels.items()):
            await _add(
                db,
                "events",
                vehicle_id=1,
                type="refuel",
                title="Plein détecté",
                body=body,
                occurred_at=at(moment),
                notified=False,
                external_id=str(index),
            )

    async with upgraded(monkeypatch, "0014", fill) as engine:
        bodies = await _rows(engine, "SELECT body FROM events ORDER BY occurred_at")
    assert [body for (body,) in bodies] == [
        "De 22 % à 100 %, soit environ 28 L.",
        "De 79 % à 100 %, soit environ 18 L.",
        "De 72 % à 100 %, soit environ 12 L.",
        refuels["30 09:00:00"],
    ]


# Durées bornées par des relevés faux (0015)


async def test_two_durations_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    trips = [
        (1661, 1663, "24 12:53:06", "24 13:27:06"),
        (1663, 1670, "24 13:40:00", "24 13:52:00"),
        (2060, 2075, "27 12:00:00", "27 12:29:00"),
        (2075, 2093, "28 08:34:44", "28 10:52:44"),
    ]

    async def fill(db: AsyncConnection) -> None:
        await add_vehicle(db)
        for from_km, to_km, start, end in trips:
            await _add(
                db,
                "trips",
                vehicle_id=1,
                started_at=at(start),
                ended_at=at(end),
                start_odometer_km=from_km,
                end_odometer_km=to_km,
                refuelled=False,
                is_open=False,
            )

    query = (
        "SELECT start_odometer_km, end_odometer_km, started_at, ended_at FROM trips"
        " ORDER BY start_odometer_km"
    )
    async with upgraded(monkeypatch, "0015", fill) as engine:
        found = await _rows(engine, query)
    assert found == [
        (1661, 1663, at("24 12:53:06"), at("24 12:59:04")),
        (1663, 1670, at("24 13:40:00"), at("24 13:52:00")),
        (2060, 2075, at("27 12:00:00"), at("27 12:29:00")),
        (2075, 2093, at("28 09:59:47"), at("28 10:52:44")),
    ]


# Autonomie en retard (0016)


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        (
            [("20 15:00:00", 1500, 420), ("20 15:30:00", 1503, 399), ("20 16:20:00", 1540, 399)],
            1503,
        ),
        ([("20 15:30:00", 1503, 399), ("20 17:21:00", 1540, 340)], None),
    ],
    ids=["recopiée", "sans relevé"],
)
async def test_shown_range_gets_its_odometer(
    monkeypatch: pytest.MonkeyPatch, rows: list[Any], expected: float | None
) -> None:
    async def fill(db: AsyncConnection) -> None:
        await add_vehicle(db, {"fuel_range_km": {"v": 399, "at": at("20 16:20:00").isoformat()}})
        for moment, km, autonomy in rows:
            await add_snapshot(db, moment, km)
            await db.execute(
                text("UPDATE snapshots SET fuel_range_km = :km WHERE captured_at = :at"),
                {"km": autonomy, "at": at(moment)},
            )

    async with upgraded(monkeypatch, "0016", fill) as engine:
        assert await _rows(engine, "SELECT range_odometer_km FROM vehicles") == [(expected,)]
