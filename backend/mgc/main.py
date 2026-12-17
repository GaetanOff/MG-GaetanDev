from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from mgc import models  # noqa: F401  (déclare toutes les tables)
from mgc.auth.deps import CsrfMiddleware
from mgc.auth.routes import demo_router
from mgc.auth.routes import router as auth_router
from mgc.auth.twofactor import router as totp_router
from mgc.commands.routes import router as commands_router
from mgc.core.config import AppMode, Settings, get_settings
from mgc.core.errors import install_error_handlers
from mgc.core.logging import configure_logging
from mgc.core.web import install_web, security_headers
from mgc.history.routes import router as history_router
from mgc.notifications.routes import router as notifications_router
from mgc.schedules.routes import router as schedules_router
from mgc.services import AppServices, Services
from mgc.settings.routes import router as settings_router
from mgc.settings.routes import saic_router
from mgc.shortcuts.routes import manage_router as shortcut_keys_router
from mgc.shortcuts.routes import router as shortcuts_router
from mgc.vehicle.routes import router as vehicle_router


class HealthOut(BaseModel):
    status: str
    mode: AppMode


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        services = Services(settings)
        app.state.services = services
        try:
            await services.start()
            yield
        finally:
            await services.stop()

    app = FastAPI(
        title="MG Companion", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    install_error_handlers(app, security_headers(settings))
    app.add_middleware(CsrfMiddleware)

    @app.api_route("/api/health", methods=["GET", "HEAD"], tags=["système"])
    async def health(services: AppServices, response: Response) -> HealthOut:
        """503 si la base ne répond pas, ou si une tâche de fond s'est arrêtée."""
        status = "ok"
        try:
            async with asyncio.timeout(3), services.engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
        except (SQLAlchemyError, OSError, TimeoutError):
            status = "database_unavailable"
        else:
            if not (
                services.scheduler.alive and services.messages.alive and services.schedules.alive
            ):
                status = "background_stopped"
        if status != "ok":
            response.status_code = 503
        return HealthOut(status=status, mode=services.mode)

    for router in (
        auth_router,
        vehicle_router,
        commands_router,
        history_router,
        notifications_router,
        schedules_router,
        settings_router,
    ):
        app.include_router(router)

    # Chaque mode n'expose que ses propres routes.
    if settings.is_demo:
        from mgc.providers.demo.routes import router as scenario_router

        app.include_router(demo_router)
        app.include_router(scenario_router)
    else:
        app.include_router(saic_router)
        app.include_router(totp_router)
        app.include_router(shortcut_keys_router)
        app.include_router(shortcuts_router)
    install_web(app, settings)
    return app
