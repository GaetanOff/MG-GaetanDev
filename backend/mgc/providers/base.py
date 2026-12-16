"""Contrat commun à tous les fournisseurs de données véhicule."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from mgc.vehicle.domain import (
    AlarmSwitches,
    VehicleCommand,
    VehicleIdentity,
    VehicleMessage,
    VehicleStatus,
)


class SessionState(StrEnum):
    ACTIVE = "active"
    IDLE = "idle"
    PAUSED = "paused"
    INVALID_CREDENTIALS = "invalid_credentials"
    NOT_CONFIGURED = "not_configured"


class SessionInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: SessionState
    paused_until: datetime | None = None


class ProviderError(Exception):
    """Échec d'un fournisseur.

    `outcome_unknown` : pour une commande, la voiture l'a peut-être exécutée malgré l'erreur.
    """

    code = "provider_error"
    message = "La communication avec la voiture a échoué."

    def __init__(self, message: str | None = None, *, outcome_unknown: bool = False) -> None:
        self.message = message or self.message
        self.outcome_unknown = outcome_unknown
        super().__init__(self.message)


class NotConfigured(ProviderError):
    code = "not_configured"
    message = "Le compte MG n'est pas encore configuré."


class InvalidCredentials(ProviderError):
    code = "invalid_credentials"
    message = "MG refuse ces identifiants. Vérifiez-les dans les paramètres."


class SessionTakenOver(ProviderError):
    code = "session_taken_over"
    message = "L'application officielle utilise le compte. La synchronisation reprendra ensuite."


class VehicleUnreachable(ProviderError):
    code = "vehicle_unreachable"
    message = "La voiture ne répond pas. Elle est peut-être en veille ou sans réseau."


class ServiceDown(ProviderError):
    code = "service_down"
    message = "Les serveurs MG ne répondent pas."


class EmptyStatus(ProviderError):
    code = "empty_status"
    message = "MG a renvoyé un état vide. La prochaine lecture sera peut-être complète."


class ServerClockWrong(ProviderError):
    code = "server_clock_wrong"
    message = (
        "MG refuse l'heure de votre serveur. Vérifiez qu'il est à l'heure. Vos identifiants ne"
        " sont pas en cause."
    )


class CommandBusy(ProviderError):
    code = "command_busy"
    message = (
        "La voiture exécute déjà une commande. Si la climatisation tourne, arrêtez-la d'abord."
    )


class CommandRejected(ProviderError):
    code = "command_rejected"
    message = "La voiture a refusé la commande."


class CommandReply(BaseModel):
    """Réponse de la voiture. `status` est l'état qu'elle joint à sa réponse, s'il existe."""

    model_config = ConfigDict(frozen=True)

    status: VehicleStatus | None = None


ProgressCallback = Callable[[], Awaitable[None]]


class VehicleProvider(ABC):
    """Source de données et de commandes pour un véhicule.

    Toutes les méthodes lèvent `ProviderError` en cas d'échec.
    """

    @property
    @abstractmethod
    def session(self) -> SessionInfo: ...

    @abstractmethod
    async def identify(self) -> VehicleIdentity:
        """Identité et équipements du véhicule."""

    @abstractmethod
    async def read_cached(self) -> VehicleStatus:
        """Dernier état connu, sans réveiller la voiture."""

    @abstractmethod
    async def read_live(self, *, user_initiated: bool) -> VehicleStatus:
        """État demandé à la voiture, ce qui la réveille."""

    @abstractmethod
    async def execute(self, command: VehicleCommand, on_accepted: ProgressCallback) -> CommandReply:
        """Envoie une commande et attend la réponse de la voiture.

        `on_accepted` est appelé quand le serveur a pris la commande en charge.
        Une réponse ne prouve pas l'effet : le service appelant relit l'état.
        """

    @abstractmethod
    async def read_messages(self, *, until_id: str | None) -> list[VehicleMessage]:
        """Messages de MG, du plus récent au plus ancien, jusqu'à `until_id` exclu.

        Ne réveille pas la voiture et ne modifie pas les messages.
        """

    @abstractmethod
    async def read_alarm_switches(self) -> AlarmSwitches:
        """Alertes activées chez MG pour ce véhicule."""

    @abstractmethod
    async def enable_alarms(self) -> AlarmSwitches:
        """Active chez MG les alertes disponibles, et renvoie l'état relu."""

    async def close(self) -> None:
        return None
