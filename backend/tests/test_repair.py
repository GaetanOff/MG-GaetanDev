"""Réparation, à la mise à jour, de l'historique faussé par d'anciens relevés faux."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from alembic import command as alembic
from sqlalchemy import text

from mgc.cli import alembic_config
from mgc.core import config
from mgc.core.db import build_engine
from tests.conftest import fresh_database

START = datetime(2026, 12, 20, 13, 0, tzinfo=UTC)


def at(minute: float) -> datetime:
    return START + timedelta(minutes=minute)


# (minute, dernière lecture, km, jauge, moteur) : extrait réel, dates simplifiées.
SNAPSHOTS = [
    (0, 0, 1358, 55, False),
    (8, 73, 1358, 55, True),
    (76, 148, 1410, 48, False),
    (153, 188, 90240, 3, False),  # 1410 x 64
    (200, 248, 1447, 45, False),
    (274, 279, 1447, 45, True),
    (283, 354, 1450, 44, False),
    (400, 410, 265600, 11, False),
    (425, 430, 265600, 11, False),
    (440, 450, 1450, 44, False),
]
# (départ, arrivée, km de départ, km d'arrivée) : l'ancienne version datait mal le premier.
TRIPS = [(73, 76, 1358, 1410), (274.02, 283, 1447, 1450)]
STARTS = [8, 153.02, 274.02]


@pytest.fixture
async def repaired(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[Any]]:
    url = await fresh_database("mgc_test_repair", "0009")
    engine = build_engine(url)
    async with engine.begin() as db:
        await db.execute(
            text(
                "INSERT INTO vehicles (vin_hash, vin_suffix, name, commands, created_at, state,"
                " unlocked_alert_sent, active_alerts)"
                " VALUES ('h', '000001', 'MG3', '[]', now(), '{}', false, '[]')"
            )
        )
        for minute, seen, km, fuel, running in SNAPSHOTS:
            await db.execute(
                text(
                    "INSERT INTO snapshots (vehicle_id, source, captured_at, last_seen_at,"
                    " odometer_km, fuel_pct, data) VALUES (1, 'cache', :at, :seen, :km, :fuel,"
                    " jsonb_build_object('engine_running', CAST(:running AS boolean)))"
                ),
                {
                    "at": at(minute),
                    "seen": at(seen),
                    "km": km,
                    "fuel": fuel,
                    "running": running,
                },
            )
        for start, end, from_km, to_km in TRIPS:
            await db.execute(
                text(
                    "INSERT INTO trips (vehicle_id, started_at, ended_at, start_odometer_km,"
                    " end_odometer_km, refuelled, is_open)"
                    " VALUES (1, :start, :end, :from_km, :to_km, false, false)"
                ),
                {"start": at(start), "end": at(end), "from_km": from_km, "to_km": to_km},
            )
        for minute in STARTS:
            await db.execute(
                text(
                    "INSERT INTO events (vehicle_id, type, title, body, occurred_at, notified)"
                    " VALUES (1, 'vehicle_start', 'Voiture démarrée', '', :at, false)"
                ),
                {"at": at(minute)},
            )

    monkeypatch.setenv("DATABASE_URL", url)
    config.get_settings.cache_clear()
    try:
        await asyncio.to_thread(alembic.upgrade, alembic_config(), "head")
    finally:
        config.get_settings.cache_clear()
    async with engine.connect() as db:
        result = {
            "discarded": list(
                await db.scalars(
                    text("SELECT odometer_km FROM snapshots WHERE discarded ORDER BY captured_at")
                )
            ),
            "trips": [
                tuple(row)
                for row in await db.execute(
                    text(
                        "SELECT started_at, ended_at, start_odometer_km, end_odometer_km,"
                        " fuel_start_pct, fuel_end_pct, is_open FROM trips ORDER BY ended_at"
                    )
                )
            ],
        }
    await engine.dispose()
    return result


async def test_false_readings_are_set_aside(repaired: dict[str, list[Any]]) -> None:
    assert repaired["discarded"] == [90240, 265600, 265600]


async def test_missing_trip_is_restored_and_departures_are_right(
    repaired: dict[str, list[Any]],
) -> None:
    first, restored, last = repaired["trips"]
    assert first[:4] == (at(8), at(76), 1358, 1410), "52 km ne se font pas en 3 minutes"
    assert restored == (at(153.02), at(200), 1410, 1447, 48, 45, False)
    assert last[:4] == (at(274.02), at(283), 1447, 1450), "déjà juste, inchangé"
