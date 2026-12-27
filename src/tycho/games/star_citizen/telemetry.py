"""Star Citizen 5.0's local telemetry feed (#689): what the game shows right now.

The game streams about 20 frames a second over gRPC on 127.0.0.1:2942 once the player
turns on Game Telemetry (Options > Comms, FOIP, VR & Head Tracking) and gives Tycho the
passphrase it shows. ``TelemetryFeed`` keeps the latest frame's readings for
``tycho.runtime.watching``, which may use them only for what stays on the PC
(``tycho.readings``): RSI's terms (section 5) keep this data on the player's device.

Read-only: Tycho never calls TriggerGameAction, so the feed never presses anything.
The schema is RSI's (``rsi_telemetry``, under RSI's licence).

Off unless the player turns on ``game_feed`` (ADR 3's 27 December amendment); the
passphrase is kept in Windows Credential Manager (``tycho key set star-citizen-feed``).
"""

import logging
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from typing import Protocol

import grpc

from tycho.games.star_citizen.rsi_telemetry import api_pb2, types_pb2
from tycho.readings import Reading, Shows

log = logging.getLogger(__name__)

ADDRESS = "127.0.0.1:2942"
"""The game's own port, on this PC only. The feed is never read from anywhere else."""
METHOD = "/sc.game.telemetry.v1.GameTelemetryService/TelemetryStream"
RETRY_SECONDS = 2.0
"""How long to wait before trying again while the game isn't up or the feed is off."""
WRONG_PASSPHRASE_SECONDS = 10.0
"""How long to wait after a wrong passphrase: the game locks out a burst of them."""

_Deployment = types_pb2.VehicleComponentDeploymentState
_GEAR = {
    _Deployment.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYED: "down",
    _Deployment.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYING: "down",  # on its way
    _Deployment.VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTED: "up",
    _Deployment.VEHICLE_COMPONENT_DEPLOYMENT_STATE_RETRACTING: "up",
}
_Door = types_pb2.VehicleDoorState
_DOORS = {_Door.DOOR_OPEN_STATE_OPENED: "open", _Door.DOOR_OPEN_STATE_CLOSED: "closed"}
_MODES = {  # the mode it's in or spooling into: the switch took (#798)
    types_pb2.VEHICLE_MASTER_MODE_NAVIGATION: "NAV",
    types_pb2.VEHICLE_MASTER_MODE_SCM: "SCM",
}

SHOWS: Mapping[str, Shows] = {
    "landing_gear_down": Shows("gear", "down"),
    "landing_gear_up": Shows("gear", "up"),
    "doors_open": Shows("doors", "open"),
    "doors_close": Shows("doors", "closed"),
    "lights_on": Shows("lights", "on"),
    "lights_off": Shows("lights", "off"),
    "power_on": Shows("power", "on"),
    "power_off": Shows("power", "off"),
    "engines_on": Shows("engines", "on"),
    "engines_off": Shows("engines", "off"),
    "shields_on": Shows("shields", "on"),
    "shields_off": Shows("shields", "off"),
    "weapons_on": Shows("weapons", "on"),
    "weapons_off": Shows("weapons", "off"),
    "nav_mode": Shows("master mode", "NAV"),
    "scm_mode": Shows("master mode", "SCM"),
}
"""What each command leaves the feed showing when it worked. A toggle ("landing gear")
has no entry: what it should leave depends on where it started."""


def _on(flag: bool) -> str:
    return "on" if flag else "off"


def readings_of(frame: api_pb2.TelemetryStreamResponse, at: float) -> dict[str, Reading]:
    """What one frame shows, in the words of ``SHOWS``. Only what the frame really
    holds: no vehicle (on foot, or in a menu) means no readings, never old ones."""
    if frame.game.menu_open or not frame.HasField("vehicle"):
        return {}
    ship = frame.vehicle.state
    shown = {"lights": _on(ship.lights_enabled)}
    flight = ship.flight.state
    if ship.HasField("flight") and flight.HasField("gear") and (gear := _GEAR.get(flight.gear)):
        shown["gear"] = gear
    if ship.HasField("doors") and (doors := _DOORS.get(ship.doors.open_state)):
        shown["doors"] = doors
    if ship.HasField("power"):
        power = ship.power
        shown |= {
            "power": _on(power.powerplants),
            "engines": _on(power.engines),
            "shields": _on(power.shield_generators),
            "weapons": _on(power.weapons),
        }
    if ship.HasField("master_mode") and (mode := _MODES.get(ship.master_mode.mode)):
        shown["master mode"] = mode
    return {state: Reading(value, at) for state, value in shown.items()}


class Stream(Protocol):
    def __call__(self, passphrase: str) -> Iterator[api_pb2.TelemetryStreamResponse]: ...


NO_PROXY = (("grpc.enable_http_proxy", 0),)
"""Never through a proxy: gRPC would otherwise follow ``http_proxy``, and the passphrase
and the frames would leave the PC (#798)."""


class GrpcStream:
    """The game's TelemetryStream, read with the passphrase, on this PC only."""

    def __init__(self, address: str = ADDRESS, timeout: float | None = None) -> None:
        if not address.startswith("127.0.0.1:"):
            raise ValueError("the game's feed is read on this PC only")
        self._channel, self._timeout = grpc.insecure_channel(address, options=NO_PROXY), timeout
        self._call = self._channel.unary_stream(
            METHOD,
            request_serializer=api_pb2.TelemetryStreamRequest.SerializeToString,
            response_deserializer=api_pb2.TelemetryStreamResponse.FromString,
        )

    def __call__(self, passphrase: str) -> Iterator[api_pb2.TelemetryStreamResponse]:
        metadata = (("authorization", f"Bearer {passphrase}"),)
        request = api_pb2.TelemetryStreamRequest()
        return self._call(request, metadata=metadata, timeout=self._timeout)

    def close(self) -> None:
        self._channel.close()  # ends a stream being read, too


def grpc_stream(address: str = ADDRESS) -> GrpcStream:
    return GrpcStream(address)


def probe(passphrase: str, stream: Stream | None = None) -> str:
    """One look at the feed, for ``tycho check``: reading, wrong passphrase or waiting
    for the game. Reads one frame at most, and keeps nothing."""
    stream = stream or GrpcStream(timeout=2.0)
    try:
        for _ in stream(passphrase):
            return "reading"
        return "waiting for the game"
    except grpc.RpcError as error:
        code = error.code() if isinstance(error, grpc.Call) else None
        wrong = code is grpc.StatusCode.UNAUTHENTICATED
        return "wrong passphrase" if wrong else "waiting for the game"
    finally:
        if isinstance(stream, GrpcStream):
            stream.close()


class TelemetryFeed:
    """The latest readings from the game's feed, kept up to date on a thread of its own.
    It is a ``tycho.runtime.ports.Readout``."""

    def __init__(
        self,
        passphrase: Callable[[], str | None],
        stream: Stream | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._passphrase, self._clock = passphrase, clock
        self._stream = stream or grpc_stream()
        self._latest: dict[str, Reading] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.status = "off"
        """off, no passphrase, waiting for the game, wrong passphrase or reading."""

    def readings(self) -> Mapping[str, Reading]:
        return self._latest

    def shows(self, command: str) -> Shows | None:
        return SHOWS.get(command)

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="telemetry", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if isinstance(self._stream, GrpcStream):
            self._stream.close()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                wait = self.read_once()
            except Exception:  # a schema change, say: logged, and tried again (#798)
                if self._stop.is_set():
                    break  # the channel closed under it while Tycho stops (#803)
                log.exception("Couldn't read Star Citizen's feed")
                self._latest, self.status, wait = {}, "waiting for the game", RETRY_SECONDS
            self._stop.wait(wait)
        self._latest, self.status = {}, "off"

    def read_once(self) -> float:
        """Read the stream until it ends: how long to wait before trying again."""
        passphrase = self._passphrase()
        if not passphrase:
            self.status = "no passphrase"
            return RETRY_SECONDS
        try:
            for frame in self._stream(passphrase):
                if self._stop.is_set():
                    break
                self._latest, self.status = readings_of(frame, self._clock()), "reading"
        except grpc.RpcError as error:
            code = error.code() if isinstance(error, grpc.Call) else None
            self._latest = {}
            if code is grpc.StatusCode.UNAUTHENTICATED:
                self.status = "wrong passphrase"
                log.warning("Star Citizen's feed refused the passphrase")
                return WRONG_PASSPHRASE_SECONDS
            self.status = "waiting for the game"
            return RETRY_SECONDS
        self._latest, self.status = {}, "waiting for the game"
        return RETRY_SECONDS
