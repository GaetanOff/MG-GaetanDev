"""Choix du scénario simulé. Routes enregistrées en mode DEMO seulement."""

from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from mgc.auth.deps import require_user
from mgc.core.db import Db, utcnow
from mgc.core.errors import NotFound
from mgc.providers.demo.provider import DemoScenario, DemoVehicleProvider
from mgc.services import AppServices

router = APIRouter(prefix="/api/demo", tags=["demo"], dependencies=[Depends(require_user)])


class ScenarioBody(BaseModel):
    scenario: DemoScenario


def _provider(services: AppServices) -> DemoVehicleProvider:
    provider = services.vehicles.provider
    if not isinstance(provider, DemoVehicleProvider):
        raise NotFound
    return provider


@router.get("/scenario")
async def read_scenario(services: AppServices) -> ScenarioBody:
    return ScenarioBody(scenario=_provider(services).scenario)


@router.put("/scenario")
async def set_scenario(body: ScenarioBody, services: AppServices, db: Db) -> ScenarioBody:
    _provider(services).set_scenario(body.scenario)
    if body.scenario is DemoScenario.STALE:
        # Un relevé plus ancien est ignoré par la synchronisation : on vieillit l'état affiché.
        vehicle = await services.vehicles.require_vehicle(db)
        vehicle.captured_at = utcnow() - timedelta(days=3)
        vehicle.last_error_code = None
        await db.commit()
    else:
        await services.vehicles.sync(live=True, user_initiated=True)
        await services.messages.check()
    return body
