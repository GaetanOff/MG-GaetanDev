"""Voiture simulée. Aucun accès réseau : ce module n'importe rien du client SAIC."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from enum import StrEnum
from itertools import takewhile
from typing import Any

from mgc.core.db import utcnow
from mgc.providers.base import (
    CommandRejected,
    CommandReply,
    ProgressCallback,
    ServiceDown,
    SessionInfo,
    SessionState,
    SessionTakenOver,
    VehicleProvider,
    VehicleUnreachable,
)
from mgc.vehicle.domain import (
    MG3_CLIMATE_MODES,
    AlarmSwitches,
    Climate,
    ClimateMode,
    CommandCapability,
    CommandType,
    Evidence,
    MessageKind,
    ReadSource,
    VehicleCommand,
    VehicleIdentity,
    VehicleMessage,
    VehicleStatus,
)

DEMO_IDENTITY = VehicleIdentity(
    vin="DEM0MG3HYBR1D2026",
    name="MG3 Hybrid+",
    model_year="2026",
    series="ZP22 EU",
    color="Dark Grey",
    commands=(
        CommandCapability(type=CommandType.LOCK, evidence=Evidence.REPORTED),
        CommandCapability(type=CommandType.UNLOCK, evidence=Evidence.REPORTED),
        CommandCapability(
            type=CommandType.CLIMATE_START,
            evidence=Evidence.REPORTED,
            modes=MG3_CLIMATE_MODES,
        ),
        CommandCapability(type=CommandType.CLIMATE_STOP, evidence=Evidence.REPORTED),
        CommandCapability(type=CommandType.SEAT_HEAT, evidence=Evidence.REPORTED),
        CommandCapability(type=CommandType.REAR_WINDOW_HEAT, evidence=Evidence.UNVERIFIED),
        CommandCapability(type=CommandType.FIND_CAR, evidence=Evidence.UNVERIFIED),
    ),
)

_CLIMATE_DURATION = timedelta(minutes=10)
_CLIMATES = {
    ClimateMode.FAN: Climate.FAN,
    ClimateMode.COOL: Climate.ON,
    ClimateMode.HEAT: Climate.ON,
    ClimateMode.DEFROST: Climate.DEFROST,
}


def _message(kind: MessageKind, title: str, sent_at: datetime) -> VehicleMessage:
    return VehicleMessage(id=f"demo-{uuid.uuid4().hex}", kind=kind, title=title, sent_at=sent_at)


class DemoScenario(StrEnum):
    """Situations à provoquer pour parcourir tous les états de l'interface."""

    NORMAL = "normal"
    OPEN = "open"
    STALE = "stale"
    UNREACHABLE = "unreachable"
    SERVER_ERROR = "server_error"
    PAUSED = "paused"
    COMMAND_FAILS = "command_fails"
    COMMAND_UNCONFIRMED = "command_unconfirmed"
    STARTED = "started"
    ALARM = "alarm"


class DemoVehicleProvider(VehicleProvider):
    def __init__(
        self,
        initial: VehicleStatus,
        *,
        latency_seconds: float = 1.4,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._status = initial
        self._latency = latency_seconds
        self._clock = clock
        self._climate_until: datetime | None = None
        self._paused_until: datetime | None = None
        self.scenario = DemoScenario.NORMAL
        self._messages = [
            _message(MessageKind.ALARM, "Tire pressure warning", clock() - timedelta(days=9)),
        ]
        self._alarms = AlarmSwitches(start=False, fault=True, motion=False)

    def set_scenario(self, scenario: DemoScenario) -> None:
        self.scenario = scenario
        is_open = scenario is DemoScenario.OPEN
        started = scenario is DemoScenario.STARTED
        self._apply(
            locked=not (is_open or started),
            door_driver=is_open,
            boot=is_open,
            window_driver=is_open,
            engine_running=started,
            handbrake=not started,
        )
        if started:
            self._messages.insert(0, _message(MessageKind.START, "Vehicle Start", self._clock()))
        if scenario is DemoScenario.ALARM:
            self._messages.insert(
                0, _message(MessageKind.ALARM, "Vehicle moved while parked", self._clock())
            )
        self._paused_until = (
            self._clock() + timedelta(minutes=12) if scenario is DemoScenario.PAUSED else None
        )

    @property
    def session(self) -> SessionInfo:
        if self.scenario is DemoScenario.PAUSED:
            return SessionInfo(state=SessionState.PAUSED, paused_until=self._paused_until)
        return SessionInfo(state=SessionState.ACTIVE)

    async def identify(self) -> VehicleIdentity:
        return DEMO_IDENTITY

    async def read_cached(self) -> VehicleStatus:
        self._raise_for_scenario()
        return self._current()

    async def read_live(self, *, user_initiated: bool) -> VehicleStatus:
        await asyncio.sleep(self._latency)
        self._raise_for_scenario()
        return self._current()

    async def execute(self, command: VehicleCommand, on_accepted: ProgressCallback) -> CommandReply:
        await asyncio.sleep(self._latency / 2)
        self._raise_for_scenario()
        if self.scenario is DemoScenario.COMMAND_FAILS:
            raise CommandRejected
        await on_accepted()
        await asyncio.sleep(self._latency)
        if self.scenario is DemoScenario.COMMAND_UNCONFIRMED:
            return CommandReply(status=self._current())
        self._perform(command)
        return CommandReply(status=self._current())

    async def read_messages(self, *, until_id: str | None) -> list[VehicleMessage]:
        self._raise_for_scenario()
        return list(takewhile(lambda message: message.id != until_id, self._messages))

    async def read_alarm_switches(self) -> AlarmSwitches:
        self._raise_for_scenario()
        return self._alarms

    async def enable_alarms(self) -> AlarmSwitches:
        await asyncio.sleep(self._latency)
        self._raise_for_scenario()
        self._alarms = AlarmSwitches(start=True, fault=True, motion=True)
        return self._alarms

    def _raise_for_scenario(self) -> None:
        match self.scenario:
            case DemoScenario.UNREACHABLE:
                raise VehicleUnreachable
            case DemoScenario.SERVER_ERROR:
                raise ServiceDown
            case DemoScenario.PAUSED:
                raise SessionTakenOver

    def _current(self) -> VehicleStatus:
        now = self._clock()
        if self._climate_until is not None and now >= self._climate_until:
            self._climate_until = None
            self._apply(climate=Climate.OFF)
        stale = self.scenario is DemoScenario.STALE
        captured_at = now - timedelta(days=3) if stale else now
        return self._status.model_copy(update={"captured_at": captured_at})

    def _perform(self, command: VehicleCommand) -> None:
        params = command.params
        match command.type:
            case CommandType.LOCK:
                self._apply(locked=True)
            case CommandType.UNLOCK:
                self._apply(locked=False)
            case CommandType.CLIMATE_START:
                self._climate_until = self._clock() + _CLIMATE_DURATION
                self._apply(climate=_CLIMATES[params.mode or ClimateMode.COOL])
            case CommandType.CLIMATE_STOP:
                self._climate_until = None
                self._apply(climate=Climate.OFF)
            case CommandType.SEAT_HEAT:
                self._apply(seat_heat_left=bool(params.left), seat_heat_right=bool(params.right))
            case CommandType.REAR_WINDOW_HEAT:
                self._apply(rear_window_heat=bool(params.on))
            case CommandType.FIND_CAR:
                pass

    def _apply(self, **changes: Any) -> None:
        self._status = self._status.model_copy(update={"source": ReadSource.DEMO, **changes})
