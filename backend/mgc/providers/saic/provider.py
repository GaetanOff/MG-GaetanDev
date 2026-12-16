"""Fournisseur réel, adossé à la passerelle européenne MG."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from saic_ismart_client_ng import SaicApi
from saic_ismart_client_ng.api.vehicle import VehicleControlResp, VinInfo
from saic_ismart_client_ng.api.vehicle.alarm import AlarmSwitch, AlarmSwitchReq
from saic_ismart_client_ng.api.vehicle.climate import HeatedSeat

from mgc.core.crypto import sha256_hex
from mgc.core.db import utcnow
from mgc.providers.base import (
    CommandBusy,
    CommandRejected,
    CommandReply,
    EmptyStatus,
    ProgressCallback,
    ProviderError,
    SessionInfo,
    VehicleProvider,
    VehicleUnreachable,
)
from mgc.providers.saic.mapper import (
    ALARM_FAULT,
    ALARM_MOTION,
    ALARM_START,
    MG3_SERIES,
    SensorMap,
    model_config,
    read_entry,
    to_alarm_switches,
    to_identity,
    to_message,
    to_status,
)
from mgc.providers.saic.session import SaicSession
from mgc.vehicle.domain import (
    AlarmSwitches,
    ClimateMode,
    CommandType,
    ReadSource,
    VehicleCommand,
    VehicleIdentity,
    VehicleMessage,
    VehicleStatus,
)

logger = logging.getLogger(__name__)

# La MG3 règle de 16 à 30 °C, index = température - 14. Les deux extrêmes sont utilisés.
_TEMPERATURE_COLD = 2
_TEMPERATURE_HOT = 16
_SEAT_ON_LEVEL = 1
_FAN_SETTLE_SECONDS = 3.0
# Au-delà, MG a renvoyé un ancien état au lieu d'interroger la voiture. Même seuil que la
# passerelle MQTT.
_MAX_LIVE_AGE = timedelta(minutes=15)
_MESSAGE_PAGE_SIZE = 10
# Assez pour plusieurs semaines d'interruption. Le repère est presque toujours en première page.
_MESSAGE_PAGES = 30


@dataclass
class _Mailbox:
    """Page de messages, sans interprétation : un seul message mal formé ferait tout rejeter."""

    messages: list[Any] | None = None


class SaicVehicleProvider(VehicleProvider):
    def __init__(
        self,
        session: SaicSession,
        *,
        fan_before_climate: Callable[[], bool] = lambda: False,
        fan_settle_seconds: float = _FAN_SETTLE_SECONDS,
        tyre_bar_per_unit: float = 0.04,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._session = session
        self._fan_before_climate = fan_before_climate
        self._fan_settle_seconds = fan_settle_seconds
        self._tyre_bar_per_unit = tyre_bar_per_unit
        self._clock = clock
        self._vin: str | None = None
        self._sensors = SensorMap()
        self._only_vehicle = True
        # Dernier état donné par la voiture elle-même.
        self._seats: dict[HeatedSeat, bool | None] = {}

    @property
    def session(self) -> SessionInfo:
        return self._session.info

    async def identify(self) -> VehicleIdentity:
        return await self._identify(user_initiated=False)

    async def connect(self) -> VehicleIdentity:
        """Comme `identify`, à la demande de l'utilisateur."""
        return await self._identify(user_initiated=True)

    async def read_cached(self) -> VehicleStatus:
        vin = await self._require_vin(user_initiated=False)
        reply = await self._session.call(
            lambda api: api.get_vehicle_status_cached(vin), user_initiated=False
        )
        return to_status(
            reply.basicVehicleStatus,
            reply.gpsPosition,
            reply.statusTime,
            source=ReadSource.CACHE,
            sensors=self._sensors,
            now=self._clock(),
        )

    async def read_live(self, *, user_initiated: bool) -> VehicleStatus:
        vin = await self._require_vin(user_initiated=user_initiated)
        reply = await self._session.call(
            lambda api: api.get_vehicle_status(vin), user_initiated=user_initiated
        )
        status = to_status(
            reply.basicVehicleStatus,
            reply.gpsPosition,
            reply.statusTime,
            source=ReadSource.LIVE,
            sensors=self._sensors,
            now=self._clock(),
        )
        if self._clock() - status.captured_at > _MAX_LIVE_AGE:
            raise VehicleUnreachable
        return self._remember_seats(status)

    async def execute(self, command: VehicleCommand, on_accepted: ProgressCallback) -> CommandReply:
        vin = await self._require_vin(user_initiated=True)
        self._session.listener.on_control_accepted = on_accepted
        try:
            if command.type is CommandType.SEAT_HEAT:
                return await self._heat_seats(vin, command)
            if self._needs_fan_first(command):
                return await self._start_climate_after_fan(vin, command)
            return self._reply(await self._send(vin, command))
        finally:
            self._session.listener.on_control_accepted = None

    async def read_messages(self, *, until_id: str | None) -> list[VehicleMessage]:
        vin = await self._require_vin(user_initiated=False)
        found: dict[str, VehicleMessage] = {}
        for page in range(1, _MESSAGE_PAGES + 1):
            reply = await self._session.call(
                lambda api, page=page: api.execute_api_call_with_optional_result(  # type: ignore[misc]
                    "GET",
                    "/message/list",
                    params={
                        "pageNum": page,
                        "pageSize": _MESSAGE_PAGE_SIZE,
                        "messageGroup": "ALARM",
                    },
                    out_type=_Mailbox,
                ),
                user_initiated=False,
            )
            entries = (reply.messages if reply else None) or []
            for raw in entries:
                entry = read_entry(raw)
                message = to_message(entry, now=self._clock()) if entry else None
                if entry is None or message is None:
                    logger.warning("mg_message_unreadable")
                    continue
                if message.id == until_id:
                    return list(found.values())
                if self._is_mine(entry.vin, vin):
                    found.setdefault(message.id, message)
            # Première relève : une page suffit, il n'y a pas de repère à rejoindre.
            if until_id is None or len(entries) < _MESSAGE_PAGE_SIZE:
                break
        return list(found.values())

    def _is_mine(self, message_vin: str | None, vin: str) -> bool:
        """Écarte les messages d'une autre voiture du compte."""
        return self._only_vehicle or not message_vin or message_vin == vin

    async def read_alarm_switches(self) -> AlarmSwitches:
        return to_alarm_switches(await self._alarm_switches(user_initiated=False))

    async def enable_alarms(self) -> AlarmSwitches:
        vin = await self._require_vin(user_initiated=True)
        current = await self._alarm_switches(user_initiated=True)
        wanted = {ALARM_FAULT, ALARM_START}
        # Le déplacement n'est activé que si la voiture le propose.
        wanted |= {ALARM_MOTION} & {switch.alarmType for switch in current}
        # La liste est renvoyée en entier : les réglages que l'on ne touche pas sont préservés.
        switches = [switch for switch in current if switch.alarmType not in wanted]
        switches += [
            AlarmSwitch(alarmType=type_, alarmSwitch=1, functionSwitch=1)
            for type_ in sorted(wanted)
        ]
        body = AlarmSwitchReq(vin=sha256_hex(vin), alarmSwitchList=switches)
        await self._session.call(
            lambda api: api.execute_api_call_no_result("PUT", "/vehicle/alarmSwitch", body=body),
            user_initiated=True,
        )
        return to_alarm_switches(await self._alarm_switches(user_initiated=True))

    async def _alarm_switches(self, *, user_initiated: bool) -> list[AlarmSwitch]:
        vin = await self._require_vin(user_initiated=user_initiated)
        reply = await self._session.call(
            lambda api: api.get_alarm_switch(vin), user_initiated=user_initiated
        )
        return reply.alarmSwitchList

    async def close(self) -> None:
        await self._session.close()

    def _needs_fan_first(self, command: VehicleCommand) -> bool:
        return (
            command.type is CommandType.CLIMATE_START
            and command.params.mode in (ClimateMode.COOL, ClimateMode.HEAT)
            and self._fan_before_climate()
        )

    async def _start_climate_after_fan(self, vin: str, command: VehicleCommand) -> CommandReply:
        """Contournement pour les MY25.5 dont la clim s'allume sans souffler.

        Désactivé par défaut : il consomme une commande de plus, et MG les compte.
        """
        await self._session.call(lambda api: api.start_ac_blowing(vin), user_initiated=True)
        await asyncio.sleep(self._fan_settle_seconds)
        try:
            return self._reply(await self._send(vin, command))
        except (CommandBusy, CommandRejected) as exc:
            raise type(exc)(
                "La ventilation tourne, mais la voiture a refusé le passage en chaud ou en froid."
            ) from exc

    async def _heat_seats(self, vin: str, command: VehicleCommand) -> CommandReply:
        """Un siège par requête : certaines MG ignorent en silence une requête pour les deux."""
        wanted = {
            HeatedSeat.FRONT_LEFT: bool(command.params.left),
            HeatedSeat.FRONT_RIGHT: bool(command.params.right),
        }
        # Un siège déjà dans l'état voulu ne consomme pas de commande.
        pending = [seat for seat, on in wanted.items() if self._seats.get(seat) is not on]
        reply = CommandReply()
        for index, seat in enumerate(pending or wanted):
            level = _SEAT_ON_LEVEL if wanted[seat] else 0
            try:
                response = await self._session.call(
                    lambda api, seat=seat, level=level: api.control_heated_seat(  # type: ignore[misc]
                        vin, seat=seat, level=level
                    ),
                    user_initiated=True,
                )
            except ProviderError as exc:
                # Le premier siège a déjà changé : l'état réel doit être relu.
                exc.outcome_unknown = exc.outcome_unknown or index > 0
                raise
            reply = self._reply(response)
        return reply

    def _remember_seats(self, status: VehicleStatus) -> VehicleStatus:
        self._seats = {
            HeatedSeat.FRONT_LEFT: status.seat_heat_left,
            HeatedSeat.FRONT_RIGHT: status.seat_heat_right,
        }
        return status

    async def _send(self, vin: str, command: VehicleCommand) -> VehicleControlResp:
        return await self._session.call(
            lambda api: _dispatch(api, vin, command), user_initiated=True
        )

    def _reply(self, response: VehicleControlResp) -> CommandReply:
        """La réponse ne porte pas de date propre : elle vient d'être émise par la voiture."""
        try:
            status = to_status(
                response.basicVehicleStatus,
                response.gpsPosition,
                int(self._clock().timestamp()),
                source=ReadSource.LIVE,
                sensors=self._sensors,
                now=self._clock(),
            )
        except EmptyStatus:
            return CommandReply()
        return CommandReply(status=self._remember_seats(status))

    async def _require_vin(self, *, user_initiated: bool) -> str:
        if self._vin is None:
            await self._identify(user_initiated=user_initiated)
        if self._vin is None:
            raise EmptyStatus("Aucun véhicule n'est associé à ce compte MG.")
        return self._vin

    async def _identify(self, *, user_initiated: bool) -> VehicleIdentity:
        reply = await self._session.call(
            lambda api: api.vehicle_list(), user_initiated=user_initiated
        )
        vehicle = _select_vehicle(reply.vinList)
        identity = to_identity(vehicle)
        self._vin = identity.vin
        self._sensors = SensorMap.from_config(
            model_config(vehicle), tyre_bar_per_unit=self._tyre_bar_per_unit
        )
        self._only_vehicle = len(reply.vinList) == 1
        return identity


def _select_vehicle(vehicles: list[VinInfo]) -> VinInfo:
    """Choisit la MG3 si le compte porte plusieurs voitures, sinon la première."""
    usable = [v for v in vehicles if v.vin]
    if not usable:
        raise ProviderError("Aucun véhicule n'est associé à ce compte MG.")
    return next(
        (v for v in usable if (v.series or "").strip().upper().startswith(MG3_SERIES)), usable[0]
    )


async def _dispatch(api: SaicApi, vin: str, command: VehicleCommand) -> VehicleControlResp:
    params = command.params
    match command.type:
        case CommandType.LOCK:
            return await api.lock_vehicle(vin)
        case CommandType.UNLOCK:
            return await api.unlock_vehicle(vin)
        case CommandType.CLIMATE_START:
            match params.mode or ClimateMode.COOL:
                case ClimateMode.FAN:
                    return await api.start_ac_blowing(vin)
                case ClimateMode.DEFROST:
                    return await api.start_front_defrost(vin)
                case ClimateMode.COOL:
                    return await api.start_ac(vin, temperature_idx=_TEMPERATURE_COLD)
                case ClimateMode.HEAT:
                    return await api.start_ac(vin, temperature_idx=_TEMPERATURE_HOT)
        case CommandType.CLIMATE_STOP:
            return await api.stop_ac(vin)
        case CommandType.SEAT_HEAT:
            raise AssertionError("envoyée siège par siège")
        case CommandType.REAR_WINDOW_HEAT:
            return await api.control_rear_window_heat(vin, enable=bool(params.on))
        case CommandType.FIND_CAR:
            return await api.control_find_my_car(vin, with_horn=bool(params.horn))
