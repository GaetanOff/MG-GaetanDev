"""Assemblage des services et cycle de vie de l'application."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection

from mgc.auth.models import User
from mgc.auth.service import LoginChallenges
from mgc.auth.turnstile import Turnstile
from mgc.commands.service import CommandService
from mgc.core.config import AppMode, Settings
from mgc.core.crypto import SecretBox
from mgc.core.db import build_engine, build_session_factory, utcnow
from mgc.core.ratelimit import SlidingWindowLimiter
from mgc.notifications.service import Notifier
from mgc.schedules.service import ScheduleRunner
from mgc.schedules.weather import DemoWeather, OpenMeteo
from mgc.settings.preferences import Preferences, load_preferences
from mgc.vehicle.messages import MessageWatcher
from mgc.vehicle.models import AppMeta
from mgc.vehicle.service import SyncScheduler, VehicleService

logger = logging.getLogger(__name__)

_INSTANCE_LOCK_ID = 0x4D47_4333
_INSTANCE_LOCK_WAIT_SECONDS = 30
_LOCK_CHECK_SECONDS = 60
DEMO_EMAIL = "demo@mg-companion.local"
LOGINS_PER_IP = 20


class StartupError(RuntimeError):
    """Configuration incompatible avec la base ou avec une autre instance."""


class Services:
    def __init__(self, settings: Settings) -> None:
        if settings.is_demo:
            settings = settings.model_copy(update={"saic_refresh_cooldown_seconds": 4})
        self.settings = settings
        self.engine = build_engine(settings.database_url)
        self.sessions = build_session_factory(self.engine)
        self.secret_box = SecretBox(settings.master_key_bytes) if settings.master_key else None
        self.notifier = Notifier(self.sessions, settings)
        self.turnstile = Turnstile(settings)
        self.vehicles = VehicleService(self.sessions, settings, self.notifier)
        self.commands = CommandService(self.sessions, self.vehicles, self.notifier)
        self.scheduler = SyncScheduler(self.vehicles)
        self.schedules = ScheduleRunner(
            self.sessions,
            settings.tz,
            self.vehicles,
            self.commands,
            self.notifier,
            DemoWeather() if settings.is_demo else OpenMeteo(settings.weather_url),
        )
        self.messages = MessageWatcher(
            self.sessions, settings, self.notifier, self.vehicles, on_start=self.scheduler.nudge
        )
        self.preferences = Preferences()

        self.login_limiter_ip = SlidingWindowLimiter(LOGINS_PER_IP, 300)
        # Par compte et par réseau : un inconnu ne peut pas bloquer le propriétaire ailleurs.
        self.login_limiter_account = SlidingWindowLimiter(5, 300)
        # Plafond tous réseaux confondus, contre une attaque répartie.
        self.login_limiter_total = SlidingWindowLimiter(100, 300)
        self.command_limiter = SlidingWindowLimiter(10, 60)
        # Raccourcis Siri : par clé, et clés refusées par réseau.
        self.shortcut_limiter = SlidingWindowLimiter(30, 300)
        self.shortcut_failures = SlidingWindowLimiter(20, 300)
        self.account_limiter = SlidingWindowLimiter(4, 600)
        self.login_challenges = LoginChallenges()
        self._lock_connection: AsyncConnection | None = None
        self._lock_task: asyncio.Task[None] | None = None
        # Arrêt propre : le conteneur redémarre et attend son tour.
        self.on_lock_lost: Callable[[], None] = lambda: signal.raise_signal(signal.SIGTERM)

    async def start(self) -> None:
        await self._acquire_instance_lock()
        await self._check_database_mode()
        async with self.sessions() as db:
            self.preferences = await load_preferences(db)
        await self.commands.recover()
        if self.settings.is_demo:
            await self._start_demo()
        else:
            await self._start_live()
        self.scheduler.start()
        self.messages.start()
        self.schedules.start()
        self._lock_task = asyncio.create_task(self._guard_lock())
        logger.info("started", extra={"mode": self.settings.app_mode})

    async def _guard_lock(self) -> None:
        while True:
            await asyncio.sleep(_LOCK_CHECK_SECONDS)
            if not await self.check_lock():
                logger.critical("instance_lock_lost")
                self.on_lock_lost()
                return

    async def check_lock(self) -> bool:
        """Le verrou tombe avec sa connexion, par exemple si PostgreSQL redémarre : il est repris.

        Renvoie False si une autre instance l'a pris entre-temps.
        """
        try:
            if self._lock_connection is not None:
                await self._lock_connection.execute(text("SELECT 1"))
                return True
        except (SQLAlchemyError, OSError):
            with contextlib.suppress(Exception):
                await self._lock_connection.invalidate()  # type: ignore[union-attr]
                await self._lock_connection.close()  # type: ignore[union-attr]
            self._lock_connection = None
        try:
            return await self._try_lock()
        except (SQLAlchemyError, OSError):
            # Base encore injoignable : personne d'autre ne peut l'utiliser non plus.
            return True

    async def _try_lock(self) -> bool:
        connection = await self.engine.connect()
        try:
            await connection.execution_options(isolation_level="AUTOCOMMIT")
            taken = await connection.scalar(
                text("SELECT pg_try_advisory_lock(:id)"), {"id": _INSTANCE_LOCK_ID}
            )
        except BaseException:
            await connection.close()
            raise
        if taken:
            self._lock_connection = connection
            return True
        await connection.close()
        return False

    async def stop(self) -> None:
        if self._lock_task is not None:
            self._lock_task.cancel()
            await asyncio.gather(self._lock_task, return_exceptions=True)
        await self.schedules.stop()
        await self.messages.stop()
        await self.scheduler.stop()
        await self.commands.shutdown()
        await self.vehicles.shutdown()
        await self.turnstile.close()
        if self._lock_connection is not None:
            await self._lock_connection.close()
        await self.engine.dispose()

    async def _acquire_instance_lock(self) -> None:
        """Une seule instance par base : MG n'accepte qu'une session par compte."""
        for _ in range(_INSTANCE_LOCK_WAIT_SECONDS):
            if await self._try_lock():
                return
            await asyncio.sleep(1)
        raise StartupError("Une autre instance de MG Companion utilise déjà cette base.")

    async def _check_database_mode(self) -> None:
        async with self.sessions() as db:
            row = await db.get(AppMeta, "mode")
            if row is None:
                db.add(AppMeta(key="mode", value=self.settings.app_mode))
                await db.commit()
            elif row.value != self.settings.app_mode:
                raise StartupError(
                    f"Cette base appartient au mode {row.value}, "
                    f"pas au mode {self.settings.app_mode}. Utilisez une base par mode."
                )

    async def _start_demo(self) -> None:
        from mgc.providers.demo.provider import DEMO_IDENTITY, DemoVehicleProvider
        from mgc.providers.demo.seed import reset_demo_history

        async with self.sessions() as db:
            user = await db.scalar(select(User).where(User.email == DEMO_EMAIL))
            if user is None:
                user = User(email=DEMO_EMAIL, password_hash=None)
                db.add(user)
                await db.flush()
            vehicle = await self.vehicles.register(db, DEMO_IDENTITY)
            initial = await reset_demo_history(db, vehicle, user.id, self.settings, utcnow())
            await db.commit()
        await self.vehicles.set_provider(DemoVehicleProvider(initial))

    async def _start_live(self) -> None:
        from mgc.settings.saic import load_provider

        await self.vehicles.set_provider(await load_provider(self))

    @property
    def mode(self) -> AppMode:
        return self.settings.app_mode


def _get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


AppServices = Annotated[Services, Depends(_get_services)]
