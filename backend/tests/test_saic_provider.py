"""Le vrai client SAIC contre la passerelle simulée."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from mgc.cli import _redacted
from mgc.providers.base import (
    CommandBusy,
    CommandRejected,
    InvalidCredentials,
    ServerClockWrong,
    ServiceDown,
    SessionState,
    SessionTakenOver,
    VehicleUnreachable,
)
from mgc.providers.saic.provider import SaicVehicleProvider
from mgc.providers.saic.session import SaicCredentials, SaicSession
from mgc.vehicle.domain import (
    Climate,
    ClimateMode,
    CommandParams,
    CommandType,
    VehicleCommand,
    matches_expectation,
)
from tests.fake_gateway import PASSWORD, USERNAME, VIN, FakeGateway


class Clock:
    def __init__(self) -> None:
        self.now = datetime.now(tz=UTC)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock() -> Clock:
    return Clock()


def make_provider(
    gateway: FakeGateway, clock: Clock, *, password: str = PASSWORD, fan_first: bool = False
) -> SaicVehicleProvider:
    session = SaicSession(
        SaicCredentials(USERNAME, password),
        base_uri=gateway.base_uri,
        poll_delay_seconds=0.01,
        clock=clock,
    )
    return SaicVehicleProvider(
        session, fan_before_climate=lambda: fan_first, fan_settle_seconds=0, clock=clock
    )


@pytest.fixture
async def provider(gateway: FakeGateway, clock: Clock) -> AsyncIterator[SaicVehicleProvider]:
    provider = make_provider(gateway, clock)
    yield provider
    await provider.close()


async def ignore() -> None:
    return None


LOCK = VehicleCommand(type=CommandType.LOCK)
UNLOCK = VehicleCommand(type=CommandType.UNLOCK)


def climate(mode: ClimateMode) -> VehicleCommand:
    return VehicleCommand(type=CommandType.CLIMATE_START, params=CommandParams(mode=mode))


async def test_cached_read_never_wakes_the_car(
    gateway: FakeGateway, provider: SaicVehicleProvider
) -> None:
    status = await provider.read_cached()
    assert status.odometer_km == 2167.0
    assert status.door_driver is None  # absent du cache
    assert gateway.live_reads == 0


async def test_live_read_follows_event_id(
    gateway: FakeGateway, provider: SaicVehicleProvider
) -> None:
    status = await provider.read_live(user_initiated=True)
    assert status.door_driver is False
    assert gateway.live_reads == 1
    assert gateway.logins == 1


async def test_session_is_reused(gateway: FakeGateway, provider: SaicVehicleProvider) -> None:
    for _ in range(3):
        await provider.read_cached()
    assert gateway.logins == 1


async def test_expired_token_is_renewed(gateway: FakeGateway, clock: Clock) -> None:
    gateway.token_lifetime = 30  # sous la marge de sécurité : à renouveler à chaque appel
    provider = make_provider(gateway, clock)
    await provider.read_cached()
    await provider.read_cached()
    assert gateway.logins >= 2
    await provider.close()


async def test_background_yields_to_official_app(
    gateway: FakeGateway, provider: SaicVehicleProvider, clock: Clock
) -> None:
    await provider.read_cached()
    gateway.official_app_logs_in()
    with pytest.raises(SessionTakenOver):
        await provider.read_cached()
    assert provider.session.state is SessionState.PAUSED

    with pytest.raises(SessionTakenOver):
        await provider.read_cached()
    assert gateway.logins == 1, "aucune reconnexion pendant la pause"

    clock.advance(seconds=901)
    await provider.read_cached()
    assert gateway.logins == 2


async def test_user_action_takes_the_session_back(
    gateway: FakeGateway, provider: SaicVehicleProvider
) -> None:
    await provider.read_cached()
    gateway.official_app_logs_in()
    reply = await provider.execute(UNLOCK, ignore)
    assert reply.status is not None
    assert reply.status.locked is False
    assert len(gateway.commands) == 1, "la commande n'est transmise qu'une fois"


async def test_probe_shows_no_private_data(
    gateway: FakeGateway, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Le client garde aussi la réponse brute du cache, avec des champs qu'il ne connaît pas."""
    cached = gateway._cached() | {"ownerPhone": "+33600000000", "carVin": VIN}
    monkeypatch.setattr(gateway, "_cached", lambda: cached)
    provider = make_provider(gateway, clock)
    reply = await provider._session.call(
        lambda api: api.get_vehicle_status_cached(VIN), user_initiated=True
    )
    await provider.close()
    shown = _redacted(reply)
    assert shown["basicVehicleStatus"]["mileage"] == gateway.status["mileage"]
    for secret in ("+33600000000", VIN, str(gateway.position["latitude"])):
        assert secret not in str(shown)


async def test_wrong_password_stops_everything(gateway: FakeGateway, clock: Clock) -> None:
    provider = make_provider(gateway, clock, password="mauvais")
    for _ in range(3):
        with pytest.raises(InvalidCredentials):
            await provider.read_cached()
    assert provider.session.state is SessionState.INVALID_CREDENTIALS
    await provider.close()


@pytest.mark.parametrize(
    "outage",
    [
        (502, "Bad Gateway", "text/plain"),
        (503, '{"code": 503, "message": "maintenance"}', "application/json"),
        (200, "<html>maintenance</html>", "text/html"),
        (500, "", "text/plain"),
    ],
)
async def test_outage_during_login_is_not_a_refusal(
    gateway: FakeGateway, clock: Clock, outage: tuple[int, str, str]
) -> None:
    """Une panne pendant le renouvellement du jeton ne doit pas condamner les identifiants."""
    provider = make_provider(gateway, clock)
    gateway.outage = outage
    for _ in range(5):
        with pytest.raises(ServiceDown):
            await provider.read_cached()
    gateway.outage = None
    await provider.read_cached()
    assert provider.session.state is SessionState.ACTIVE
    await provider.close()


async def test_wrong_clock_is_named_and_recovers(
    gateway: FakeGateway, provider: SaicVehicleProvider
) -> None:
    """Même code 403 qu'une session perdue : ni l'application officielle, ni le mot de passe."""
    await provider.read_cached()
    gateway.clock_refused = True
    for _ in range(4):
        with pytest.raises(ServerClockWrong):
            await provider.read_cached()
    gateway.clock_refused = False
    await provider.read_cached()
    assert provider.session.state is SessionState.ACTIVE


async def test_refused_login_is_retried_rarely(gateway: FakeGateway, clock: Clock) -> None:
    provider = make_provider(gateway, clock, password="mauvais")

    async def attempts() -> int:
        before = gateway.refused_logins
        for _ in range(5):
            with pytest.raises(InvalidCredentials):
                await provider.read_cached()
        return gateway.refused_logins - before

    assert await attempts() == 1
    clock.advance(minutes=61)
    assert await attempts() == 1, "un seul essai par heure"
    clock.advance(minutes=61)
    assert await attempts() == 0, "puis de plus en plus rarement"
    clock.advance(hours=24)
    assert await attempts() == 1
    await provider.close()


async def test_server_down(gateway: FakeGateway, provider: SaicVehicleProvider) -> None:
    await provider.read_cached()
    gateway.down = True
    with pytest.raises(ServiceDown):
        await provider.read_cached()


async def test_lock_reports_progress(gateway: FakeGateway, provider: SaicVehicleProvider) -> None:
    gateway.status["lockStatus"] = 0
    accepted = 0

    async def on_accepted() -> None:
        nonlocal accepted
        accepted += 1

    reply = await provider.execute(LOCK, on_accepted)
    assert accepted == 1
    assert reply.status is not None
    assert matches_expectation(LOCK, reply.status)
    assert gateway.commands == [{"type": "1", "params": {}}]


@pytest.mark.parametrize(
    ("code", "error"), [(3, CommandBusy), (8, CommandRejected), (4, VehicleUnreachable)]
)
async def test_refusals_are_definite(
    gateway: FakeGateway, provider: SaicVehicleProvider, code: int, error: type[Exception]
) -> None:
    await provider.identify()
    gateway.refuse_code = code
    accepted = False

    async def on_accepted() -> None:
        nonlocal accepted
        accepted = True

    with pytest.raises(error) as caught:
        await provider.execute(LOCK, on_accepted)
    assert caught.value.outcome_unknown is False  # type: ignore[attr-defined]
    assert accepted is False


async def test_refusal_quotes_mg(gateway: FakeGateway, provider: SaicVehicleProvider) -> None:
    """Code 5 relevé sur MG3 : un refus certain, dont la raison doit être lisible."""
    await provider.identify()
    gateway.refuse_code = 5
    gateway.refuse_message = (
        "A restriction on your vehicle's remote functions has been detected. "
        "Please visit a dealer. " + "x" * 400
    )
    with pytest.raises(CommandRejected) as caught:
        await provider.execute(LOCK, ignore)
    assert caught.value.outcome_unknown is False
    assert "A restriction on your vehicle's remote functions" in caught.value.message
    assert len(caught.value.message) <= 255, "doit tenir en base"

    gateway.refuse_code = 8
    with pytest.raises(CommandRejected, match="redémarrer la voiture") as caught:
        await provider.execute(LOCK, ignore)
    assert len(caught.value.message) <= 255


async def test_fan_first_can_be_enabled(gateway: FakeGateway, clock: Clock) -> None:
    """Contournement MY25.5 : ventilation, réponse de la voiture, puis chaud."""
    provider = make_provider(gateway, clock, fan_first=True)
    reply = await provider.execute(climate(ClimateMode.HEAT), ignore)
    assert [c["params"][19] for c in gateway.commands] == [1, 2]
    assert reply.status is not None
    assert reply.status.climate is Climate.ON
    await provider.close()


async def test_heat_and_cool_spend_a_single_command(
    gateway: FakeGateway, provider: SaicVehicleProvider
) -> None:
    """La commande simple, seule suivie d'effet sur MG3 : ventilation 2 et température."""
    await provider.execute(climate(ClimateMode.COOL), ignore)
    await provider.execute(climate(ClimateMode.HEAT), ignore)
    assert [c["params"] for c in gateway.commands] == [
        {19: 2, 20: 2, 255: 0},
        {19: 2, 20: 16, 255: 0},
    ]


async def test_fan_and_defrost_are_single_commands(
    gateway: FakeGateway, provider: SaicVehicleProvider
) -> None:
    await provider.execute(climate(ClimateMode.FAN), ignore)
    await provider.execute(climate(ClimateMode.DEFROST), ignore)
    assert [c["params"][19] for c in gateway.commands] == [1, 5]


async def test_logs_say_what_was_asked_and_why_it_failed(
    gateway: FakeGateway, provider: SaicVehicleProvider, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="mgc")
    await provider.identify()
    gateway.refuse_code = 8
    seats = VehicleCommand(type=CommandType.SEAT_HEAT, params=CommandParams(left=True, right=True))
    with pytest.raises(CommandRejected):
        await provider.execute(seats, ignore)
    fields = {record.getMessage(): vars(record) for record in caplog.records}
    assert fields["command_sending"]["params"] == {"left": True, "right": True}
    assert "check the vehicle status" in fields["saic_call_failed"]["reason"]


async def test_both_seats_travel_in_one_request(
    gateway: FakeGateway, provider: SaicVehicleProvider
) -> None:
    """Constaté sur une vraie MG3 Hybrid+ : envoyés un par un, un seul restait allumé.

    La requête est celle de l'application officielle, relevée sur le MG ZS Hybrid+ (docs/01).
    """
    for left, right in ((True, False), (True, True), (False, True), (False, False)):
        seats = VehicleCommand(
            type=CommandType.SEAT_HEAT, params=CommandParams(left=left, right=right)
        )
        reply = await provider.execute(seats, ignore)
        assert reply.status is not None
        assert matches_expectation(seats, reply.status), (left, right)
    assert [c["params"] for c in gateway.commands] == [
        {17: 3, 18: 0, 255: 0},
        {17: 3, 18: 3, 255: 0},
        {17: 0, 18: 3, 255: 0},
        {17: 0, 18: 0, 255: 0},
    ]


async def test_find_car_with_and_without_horn(
    gateway: FakeGateway, provider: SaicVehicleProvider
) -> None:
    for horn in (False, True):
        await provider.execute(
            VehicleCommand(type=CommandType.FIND_CAR, params=CommandParams(horn=horn)), ignore
        )
    assert [c["params"][2] for c in gateway.commands] == [0, 1]
    assert [c["params"][3] for c in gateway.commands] == [1, 1]
