"""Point d'entrée unique des tables, pour Alembic."""

from mgc.auth.models import User, UserSession
from mgc.commands.models import Command
from mgc.history.models import Trip
from mgc.notifications.models import Event, PushSubscription
from mgc.schedules.models import ClimateSchedule
from mgc.settings.models import PreferencesRow, SaicAccount
from mgc.shortcuts.models import ShortcutKey
from mgc.vehicle.models import AppMeta, Snapshot, Vehicle

__all__ = [
    "AppMeta",
    "ClimateSchedule",
    "Command",
    "Event",
    "PreferencesRow",
    "PushSubscription",
    "SaicAccount",
    "ShortcutKey",
    "Snapshot",
    "Trip",
    "User",
    "UserSession",
    "Vehicle",
]
