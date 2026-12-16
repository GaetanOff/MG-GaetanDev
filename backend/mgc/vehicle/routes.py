from __future__ import annotations

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel

from mgc.auth.deps import require_user
from mgc.commands.routes import CommandOut
from mgc.core.db import Db
from mgc.services import AppServices
from mgc.vehicle.service import Connection, VehicleView

router = APIRouter(prefix="/api/vehicle", tags=["véhicule"], dependencies=[Depends(require_user)])


class DashboardOut(BaseModel):
    connection: Connection
    vehicle: VehicleView | None
    active_command: CommandOut | None


@router.get("")
async def read_vehicle(services: AppServices, db: Db) -> DashboardOut:
    vehicle = await services.vehicles.find_vehicle(db)
    if vehicle is None or vehicle.captured_at is None:
        return DashboardOut(
            connection=services.vehicles.connection(vehicle), vehicle=None, active_command=None
        )
    active = await services.commands.active(db, vehicle)
    return DashboardOut(
        connection=services.vehicles.connection(vehicle),
        vehicle=services.vehicles.view(
            vehicle, confirmed=await services.commands.confirmed_types(db, vehicle)
        ),
        active_command=CommandOut.model_validate(active) if active else None,
    )


@router.post("/refresh", status_code=status.HTTP_204_NO_CONTENT)
async def refresh_vehicle(services: AppServices) -> None:
    """Réveille la voiture. Le résultat se lit ensuite sur GET /api/vehicle."""
    await services.vehicles.request_refresh()
