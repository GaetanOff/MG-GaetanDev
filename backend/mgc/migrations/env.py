from __future__ import annotations

import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from mgc import models  # noqa: F401  (déclare toutes les tables)
from mgc.core.config import get_settings
from mgc.core.db import Base, build_engine


def _run(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=Base.metadata, compare_server_default=True
    )
    with context.begin_transaction():
        context.run_migrations()


async def _online() -> None:
    engine = build_engine(get_settings().database_url)
    async with engine.connect() as connection:
        await connection.run_sync(_run)
        await connection.commit()
    await engine.dispose()


asyncio.run(_online())
