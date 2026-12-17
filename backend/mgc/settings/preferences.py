from __future__ import annotations

from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from mgc.settings.models import PreferencesRow


class Preferences(BaseModel):
    model_config = ConfigDict(extra="ignore")

    notify_unlocked: bool = True
    notify_sync_error: bool = True
    notify_command_failed: bool = True
    notify_vehicle_info: bool = True
    notify_alarm: bool = True
    notify_vehicle_start: bool = True
    notify_schedule: bool = True
    fan_before_climate: bool = False
    show_hybrid_battery: bool = False
    ask_password: bool = False


class PreferencesPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notify_unlocked: bool | None = None
    notify_sync_error: bool | None = None
    notify_command_failed: bool | None = None
    notify_vehicle_info: bool | None = None
    notify_alarm: bool | None = None
    notify_vehicle_start: bool | None = None
    notify_schedule: bool | None = None
    fan_before_climate: bool | None = None
    show_hybrid_battery: bool | None = None
    ask_password: bool | None = None


async def load_preferences(db: AsyncSession) -> Preferences:
    row = await db.get(PreferencesRow, 1)
    return Preferences.model_validate(row.data if row else {})


async def save_preferences(db: AsyncSession, patch: PreferencesPatch) -> Preferences:
    merged = (await load_preferences(db)).model_copy(update=patch.model_dump(exclude_none=True))
    row = await db.get(PreferencesRow, 1)
    if row is None:
        db.add(PreferencesRow(id=1, data=merged.model_dump()))
    else:
        row.data = merged.model_dump()
    await db.commit()
    return merged
