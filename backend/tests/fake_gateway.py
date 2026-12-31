"""Passerelle MG simulée.

Applique le protocole décrit par les clients communautaires : corps AES, signature HMAC, réponses
différées par `event-id`, session unique. Elle prouve que notre code parle ce protocole, pas que
les serveurs de MG se comportent ainsi.
"""

from __future__ import annotations

import base64
import json
import socket
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import uvicorn
from fastapi import FastAPI, Request, Response
from saic_ismart_client_ng.crypto_utils import sha1_hex_digest, sha256_hex_digest
from saic_ismart_client_ng.net.crypto import (
    decrypt_request,
    encrypt_response,
    get_app_verification_string,
)

TENANT = "459771"
VIN = "LSJWTESTMG3000001"
USERNAME = "conducteur@example.com"
PASSWORD = "MotDePasse2026"
TURNSTILE_SECRET = "cle-secrete-turnstile"

# Relevé public d'une MG3 Hybrid+ (docs/01), position et VIN remplacés.
MG3_STATUS: dict[str, Any] = {
    "batteryVoltage": 124,
    "bonnetStatus": 0,
    "bootStatus": 0,
    "canBusActive": 1,
    "clstrDspdFuelLvlSgmt": 7,
    "currentJourneyId": 243,
    "currentJourneyDistance": 170,
    "driverDoor": 0,
    "driverWindow": 0,
    "engineStatus": 0,
    "extendedData1": 77,
    "exteriorTemperature": -128,
    "frontLeftSeatHeatLevel": 0,
    "frontLeftTyrePressure": 70,
    "frontRightSeatHeatLevel": 0,
    "frontRightTyrePressure": 60,
    "fuelLevelPrc": 76,
    "fuelRange": 6430,
    "handBrake": 1,
    "interiorTemperature": 26,
    "lockStatus": 1,
    "mileage": 21670,
    "passengerDoor": 0,
    "passengerWindow": 0,
    "rearLeftDoor": 0,
    "rearLeftTyrePressure": 69,
    "rearLeftWindow": 0,
    "rearRightDoor": 0,
    "rearRightTyrePressure": 71,
    "rearRightWindow": 0,
    "remoteClimateStatus": 0,
    "rmtHtdRrWndSt": 0,
    "sunroofStatus": 1,
    "vehicleAlarmStatus": 2,
}

MG3_CONFIG = {
    "S35": "0",
    "T11": "1",
    "BONNUT": "0",
    "DOOR": "1111",
    "BOOT": "1",
    "HeatedSeat": "2",
    "EXTEMP": "0",
    "INTEMP": "1",
    "WINDOW": "1000",
    "EV": "0",
}

_CACHED_FIELDS = {
    "fuelLevelPrc",
    "fuelRange",
    "mileage",
    "lockStatus",
    "engineStatus",
    "bootStatus",
    "driverWindow",
    "remoteClimateStatus",
    "extendedData1",
    "frontLeftTyrePressure",
}


class FakeGateway:
    def __init__(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port: int = probe.getsockname()[1]
        self.base_uri = f"http://127.0.0.1:{self.port}/api.app/v1/"
        self.turnstile_url = f"http://127.0.0.1:{self.port}/turnstile/siteverify"
        self._server = uvicorn.Server(
            uvicorn.Config(self._build(), port=self.port, log_level="critical", lifespan="off")
        )
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self.reset()

    def reset(self) -> None:
        self.status = dict(MG3_STATUS)
        self.position = {"latitude": 44841200, "longitude": -569500, "altitude": 12}
        # Horloge de la voiture : les tests qui avancent le temps la règlent aussi.
        self.clock: Callable[[], float] = time.time
        self.status_time = int(self.clock())
        self.token: str | None = None
        self.token_lifetime = 3600
        self.logins = 0
        self.refused_logins = 0
        self.live_reads = 0
        self.commands: list[dict[str, Any]] = []
        self.refuse_code: int | None = None
        self.refuse_message = "Request failed. Please check the vehicle status and try again.(255)"
        self.vehicle_answers = True
        self.ignore_commands = False
        # La lecture directe rend autre chose que le cache : (âge en secondes, valeurs d'alors).
        self.stale_live: tuple[int, dict[str, Any]] | None = None
        self.gps_signal = True
        self.control_reply_empty = False
        self.down = False
        # Réponse brute (statut, corps, type) renvoyée à la place de toutes les autres.
        # L'heure du client est fausse : MG refuse tout en 403.
        self.clock_refused = False
        # L'application officielle reprend la session juste après la prise en charge.
        self.takeover_after_control = False
        self.outage: tuple[int, str, str] | None = None
        self.turnstile_down = False
        self.spent_tokens: set[str] = set()
        self.messages: list[dict[str, Any]] = []
        self.message_reads = 0
        self.message_writes = 0
        self.alarm_switches = [
            {"alarmType": 0, "alarmSwitch": 0, "functionSwitch": 1},
            {"alarmType": 2, "alarmSwitch": 1, "functionSwitch": 1},
            {"alarmType": 3, "alarmSwitch": 0, "functionSwitch": 1},
        ]
        self._pending: dict[str, dict[str, Any]] = {}

    def start(self) -> None:
        self._thread.start()
        while not self._server.started:
            time.sleep(0.02)

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=5)

    def official_app_logs_in(self) -> None:
        """L'application officielle ouvre une session : la nôtre est révoquée."""
        self.token = "jeton-de-l-application-officielle"

    def post_message(
        self,
        type_: str,
        title: str,
        *,
        minutes_ago: float = 0,
        at: datetime | None = None,
        vin: str = VIN,
    ) -> None:
        """Dépose un message au format d'une vraie passerelle : heure locale, sans fuseau."""
        at = (at or datetime.now(tz=UTC)) - timedelta(minutes=minutes_ago)
        at = at.astimezone(ZoneInfo("Europe/Paris"))
        self.messages.insert(
            0,
            {
                # MG renvoie l'identifiant tantôt en nombre, tantôt en texte.
                "messageId": 22230000 + len(self.messages),
                "messageType": type_,
                "messageTime": at.strftime("%d-%m-%Y %H:%M:%S"),
                "readStatus": 0,
                "sender": "TBOX",
                "title": title,
                "content": f"The vehicle(***001) {title}",
                "vin": vin,
            },
        )

    # Serveur

    def _build(self) -> FastAPI:
        app = FastAPI()

        @app.api_route("/api.app/v1/{path:path}", methods=["GET", "POST", "PUT"])
        async def handle(path: str, request: Request) -> Response:
            return await self._handle(path, request)

        @app.post("/turnstile/siteverify")
        async def siteverify(request: Request) -> Response:
            return self._siteverify(await request.json())

        return app

    def _siteverify(self, body: dict[str, str]) -> Response:
        if self.turnstile_down:
            return Response("Bad Gateway", status_code=502)
        token = body["response"]
        error = None
        if body["secret"] != TURNSTILE_SECRET:
            error = "invalid-input-secret"
        elif not token.startswith("jeton-"):
            error = "invalid-input-response"
        elif token in self.spent_tokens:
            error = "timeout-or-duplicate"
        self.spent_tokens.add(token)
        result = {"success": error is None, "error-codes": [error] if error else []}
        return Response(json.dumps(result), media_type="application/json")

    async def _handle(self, path: str, request: Request) -> Response:
        if self.down:
            return Response("Bad Gateway", status_code=502)
        if self.outage:
            status, content, media_type = self.outage
            return Response(content, status_code=status, media_type=media_type)
        body = (await request.body()).decode()
        self._check_signature(request, body)
        plain = decrypt_request(
            original_request_url=str(request.url),
            original_request_headers=request.headers,  # type: ignore[arg-type]
            original_request_content=body,
            base_uri=self.base_uri,
        ).decode()
        if self.clock_refused:
            message = "Your device's time setting is incorrect. Please correct it and try again."
            return self._reply(request, {"code": 403, "message": message})
        if path == "oauth/token":
            return self._reply(request, self._login(plain))
        if not self.token or request.headers.get("blade-auth") != self.token:
            return self._reply(request, {"code": 401, "message": "token expired"})
        match path:
            case "vehicle/list":
                return self._reply(request, {"code": 0, "data": {"vinList": [self._vehicle()]}})
            case "vehicle/status/cache":
                return self._reply(request, {"code": 0, "data": self._cached()})
            case "vehicle/status":
                if request.headers.get("event-id", "0") == "0":
                    self.live_reads += 1
                return self._deferred(request, self._live)
            case "vehicle/control":
                reply = self._deferred(request, lambda: self._control(json.loads(plain)))
                if self.takeover_after_control:
                    self.takeover_after_control = False
                    self.official_app_logs_in()
                return reply
            case "message/list":
                return self._reply(request, {"code": 0, "data": self._messages(request)})
            case "message/status":
                self.message_writes += 1
                return self._reply(request, {"code": 0, "data": {}})
            case "vehicle/alarmSwitch":
                if request.method == "PUT":
                    body_json = json.loads(plain)
                    assert body_json["vin"] == sha256_hex_digest(VIN)
                    self.alarm_switches = body_json["alarmSwitchList"]
                    return self._reply(request, {"code": 0, "message": "success"})
                data = {"alarmSwitchList": self.alarm_switches}
                return self._reply(request, {"code": 0, "data": data})
        return self._reply(request, {"code": 2, "message": "unknown"})

    def _messages(self, request: Request) -> dict[str, Any]:
        assert request.query_params["messageGroup"] == "ALARM"
        self.message_reads += 1
        size = int(request.query_params["pageSize"])
        first = (int(request.query_params["pageNum"]) - 1) * size
        return {
            "messages": self.messages[first : first + size],
            "recordsNumber": len(self.messages),
        }

    def _check_signature(self, request: Request, body: str) -> None:
        headers = request.headers
        path = str(request.url).replace(self.base_uri, "/")
        expected = get_app_verification_string(
            request_path=path,
            current_ts=headers["app-send-date"],
            tenant_id=headers["tenant-id"],
            content_type=headers["original-content-type"],
            request_content=decrypt_request(
                original_request_url=str(request.url),
                original_request_headers=headers,  # type: ignore[arg-type]
                original_request_content=body,
                base_uri=self.base_uri,
            ).decode(),
            user_token=headers.get("blade-auth", ""),
        )
        assert headers["app-verification-string"] == expected
        assert headers["tenant-id"] == TENANT
        assert headers["region"] == "eu"
        assert VIN not in path, "le VIN ne doit jamais circuler en clair"

    def _login(self, plain: str) -> dict[str, Any]:
        form = {key: values[0] for key, values in parse_qs(plain).items()}
        if form.get("username") != USERNAME or form.get("password") != sha1_hex_digest(PASSWORD):
            self.refused_logins += 1
            return {"code": 401, "message": "incorrect password"}
        self.logins += 1
        self.token = f"jeton-secret-{self.logins}"
        return {
            "code": 0,
            "data": {"access_token": self.token, "expires_in": self.token_lifetime},
        }

    def _vehicle(self) -> dict[str, Any]:
        return {
            "vin": VIN,
            "brandName": "MG",
            "modelName": "MG3",
            "modelYear": "2026",
            "series": "ZP22 EU",
            "colorName": "Dark Grey",
            "vehicleModelConfiguration": [
                {"itemCode": code, "itemName": code, "itemValue": value}
                for code, value in MG3_CONFIG.items()
            ],
        }

    def _cached(self) -> dict[str, Any]:
        return {
            "basicVehicleStatus": {k: v for k, v in self.status.items() if k in _CACHED_FIELDS},
            "gpsPosition": {"wayPoint": {"position": self.position}},
            "statusTime": self.status_time,
            "onlineStatus": 1,
        }

    def _live(self) -> dict[str, Any]:
        status = self.status
        self.status_time = int(self.clock())
        if self.stale_live:
            age, changes = self.stale_live
            status = self.status | changes
            self.status_time -= age
        return {
            "basicVehicleStatus": status,
            "extendedVehicleStatus": {"alertDataSum": [0, 0, 0, 0]},
            "gpsPosition": self._gps(),
            "statusTime": self.status_time,
        }

    def _gps(self) -> dict[str, Any]:
        return {
            "gpsStatus": 2 if self.gps_signal else 0,
            "timeStamp": int(self.clock()),
            "wayPoint": {"position": self.position, "satellites": 9},
        }

    def _control(self, request: dict[str, Any]) -> dict[str, Any]:
        assert request["vin"] == sha256_hex_digest(VIN)
        params = {
            p["paramId"]: base64.b64decode(p["paramValue"])[0] for p in request["rvcParams"] or []
        }
        self.commands.append({"type": request["rvcReqType"], "params": params})
        if not self.ignore_commands:
            match request["rvcReqType"]:
                case "1":
                    self.status["lockStatus"] = 1
                case "2":
                    self.status["lockStatus"] = 0
                case "5":
                    # Comme la MG3 Hybrid+ : la requête règle les deux sièges, et un siège absent
                    # s'éteint. Elle répond 1 pour « allumé », quelle que soit la valeur.
                    self.status["frontLeftSeatHeatLevel"] = min(params.get(17, 0), 1)
                    self.status["frontRightSeatHeatLevel"] = min(params.get(18, 0), 1)
                case "6":
                    self.status["remoteClimateStatus"] = params[19]
        return {
            "basicVehicleStatus": None if self.control_reply_empty else dict(self.status),
            "gpsPosition": self._gps(),
            "failureType": 0,
            "rvcReqSts": "AQ==",
            "rvcReqType": request["rvcReqType"],
        }

    def _deferred(self, request: Request, produce: Any) -> Response:
        """Première réponse sans données, puis résultat quand le client revient avec l'event-id."""
        event_id = request.headers.get("event-id", "0")
        if event_id == "0":
            if self.refuse_code is not None:
                return self._reply(
                    request, {"code": self.refuse_code, "message": self.refuse_message}
                )
            event_id = str(1000 + len(self._pending))
            self._pending[event_id] = produce()
            return self._reply(request, {"code": 0, "message": "success"}, event_id=event_id)
        if not self.vehicle_answers:
            return self._reply(request, {"code": 4, "message": "try later"}, event_id=event_id)
        return self._reply(request, {"code": 0, "data": self._pending[event_id]})

    def _reply(
        self, request: Request, payload: dict[str, Any], *, event_id: str | None = None
    ) -> Response:
        content, headers = encrypt_response(
            original_request_url=str(request.url),
            original_response_headers={"Content-Type": "application/json"},
            original_response_content=json.dumps(payload),
            response_timestamp_ms=int(time.time() * 1000),
            base_uri=self.base_uri,
            tenant_id=TENANT,
            user_token=self.token or "",
        )
        if event_id is not None:
            headers["event-id"] = event_id
        return Response(content, headers=dict(headers))
