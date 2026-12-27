"""Star Citizen's telemetry feed reader (#689): frames to readings, and the real gRPC
call against a pretend game on 127.0.0.1."""

import time
from collections.abc import Iterator
from concurrent import futures
from typing import Any

import grpc
import pytest

from tycho.games.star_citizen import telemetry
from tycho.games.star_citizen.rsi_telemetry import api_pb2, types_pb2
from tycho.games.star_citizen.telemetry import TelemetryFeed, readings_of
from tycho.readings import Reading

Frame = api_pb2.TelemetryStreamResponse


def _ship() -> Frame:
    frame = Frame()
    ship = frame.vehicle.state
    ship.name = "RSI Aurora Mk I MR"
    ship.lights_enabled = True
    ship.flight.state.gear = types_pb2.VEHICLE_COMPONENT_DEPLOYMENT_STATE_DEPLOYING
    ship.doors.open_state = types_pb2.VehicleDoorState.DOOR_OPEN_STATE_CLOSED
    ship.power.powerplants = ship.power.engines = ship.power.shield_generators = True
    ship.master_mode.mode = types_pb2.VEHICLE_MASTER_MODE_SCM
    return frame


def test_a_ships_frame_shows_its_states_in_the_commands_words() -> None:
    shown = {state: r.value for state, r in readings_of(_ship(), at=5.0).items()}
    assert shown == {
        "lights": "on",
        "gear": "down",  # still deploying: on its way down
        "doors": "closed",
        "power": "on",
        "engines": "on",
        "shields": "on",
        "weapons": "off",
        "master mode": "SCM",
    }
    assert {r.at for r in readings_of(_ship(), at=5.0).values()} == {5.0}


def test_what_a_frame_doesnt_hold_is_never_guessed() -> None:
    frame = Frame()
    frame.vehicle.state.name = "Greycat PTV"  # no doors, power or gear in this frame
    assert set(readings_of(frame, at=1.0)) == {"lights"}
    assert readings_of(Frame(), at=1.0) == {}  # on foot
    paused = _ship()
    paused.game.menu_open = True
    assert readings_of(paused, at=1.0) == {}


def test_every_command_it_shows_is_one_the_frame_reads() -> None:
    states = set(readings_of(_ship(), at=0.0))
    assert {shows.state for shows in telemetry.SHOWS.values()} <= states
    assert telemetry.SHOWS["doors_close"].line() == "Doors closed"
    assert "landing_gear" not in telemetry.SHOWS  # a toggle: no single end state


def test_the_feed_keeps_the_latest_frame_and_forgets_it_when_the_stream_ends() -> None:
    seen: list[dict[str, Reading]] = []

    def stream(passphrase: str) -> Iterator[Frame]:
        assert passphrase == "pass"  # noqa: S105
        yield _ship()
        seen.append(dict(feed.readings()))

    feed = TelemetryFeed(lambda: "pass", stream=stream, clock=lambda: 7.0)
    assert feed.read_once() == telemetry.RETRY_SECONDS
    assert seen[0]["doors"] == Reading("closed", 7.0)
    assert feed.readings() == {}  # the game went away: nothing old is kept
    assert feed.shows("doors_open") == telemetry.SHOWS["doors_open"]


def test_without_a_passphrase_it_reads_nothing() -> None:
    def stream(passphrase: str) -> Iterator[Frame]:
        raise AssertionError("never called")

    feed = TelemetryFeed(lambda: None, stream=stream)
    assert feed.read_once() == telemetry.RETRY_SECONDS
    assert feed.status == "no passphrase"


def test_it_only_reads_this_pc() -> None:
    with pytest.raises(ValueError, match="this PC only"):
        telemetry.grpc_stream("192.168.1.20:2942")


class _Game:
    """A pretend game: TelemetryStream with the passphrase check the real one has."""

    def __init__(self, frames: list[Frame]) -> None:
        self.frames = frames

    def stream(self, request: api_pb2.TelemetryStreamRequest, context: Any) -> Iterator[Frame]:
        if ("authorization", "Bearer right") not in context.invocation_metadata():
            context.abort(grpc.StatusCode.UNAUTHENTICATED, "wrong passphrase")
        yield from self.frames


@pytest.fixture
def game() -> Iterator[tuple[_Game, str]]:
    pretend = _Game([_ship(), _ship()])
    handler = grpc.method_handlers_generic_handler(
        "sc.game.telemetry.v1.GameTelemetryService",
        {
            "TelemetryStream": grpc.unary_stream_rpc_method_handler(
                pretend.stream,
                request_deserializer=api_pb2.TelemetryStreamRequest.FromString,
                response_serializer=Frame.SerializeToString,
            )
        },
    )
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=2))
    server.add_generic_rpc_handlers((handler,))
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    yield pretend, f"127.0.0.1:{port}"
    server.stop(None)


def test_it_reads_the_games_stream_with_the_passphrase(game: tuple[_Game, str]) -> None:
    _, address = game
    frames = list(telemetry.grpc_stream(address)("right"))
    assert len(frames) == 2
    assert frames[0].vehicle.state.name == "RSI Aurora Mk I MR"


def test_a_wrong_passphrase_waits_longer_and_says_so(game: tuple[_Game, str]) -> None:
    _, address = game
    feed = TelemetryFeed(lambda: "wrong", stream=telemetry.grpc_stream(address))
    assert feed.read_once() == telemetry.WRONG_PASSPHRASE_SECONDS
    assert feed.status == "wrong passphrase"
    assert feed.readings() == {}


def test_no_game_running_means_waiting_for_it() -> None:
    feed = TelemetryFeed(lambda: "right", stream=telemetry.grpc_stream("127.0.0.1:1"))
    assert feed.read_once() == telemetry.RETRY_SECONDS
    assert feed.status == "waiting for the game"


def test_a_proxy_set_on_the_pc_is_never_used(
    game: tuple[_Game, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, address = game
    for name in ("http_proxy", "https_proxy", "grpc_proxy"):  # nothing listens there
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("no_grpc_proxy", raising=False)
    frames = list(telemetry.grpc_stream(address)("right"))
    assert len(frames) == 2  # straight to the game: the passphrase never went to a proxy


def test_a_stream_that_ends_means_waiting_for_the_game_again() -> None:
    def stream(passphrase: str) -> Iterator[Frame]:
        yield _ship()

    feed = TelemetryFeed(lambda: "pass", stream=stream)
    feed.read_once()
    assert feed.status == "waiting for the game"


def test_anything_else_going_wrong_is_logged_and_tried_again(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def stream(passphrase: str) -> Iterator[Frame]:
        calls.append(passphrase)
        if len(calls) == 2:
            feed.close()
        raise RuntimeError("a field RSI changed")

    feed = TelemetryFeed(lambda: "pass", stream=stream)
    monkeypatch.setattr(telemetry, "RETRY_SECONDS", 0.0)
    feed._run()  # pyright: ignore[reportPrivateUsage]
    assert len(calls) == 2  # it kept going after the first
    assert "Couldn't read Star Citizen's feed" in caplog.text
    assert feed.status == "off"


def test_closing_the_feed_ends_a_stream_being_read(game: tuple[_Game, str]) -> None:
    pretend, address = game
    pretend.frames = [_ship()] * 100_000
    stream = telemetry.grpc_stream(address)
    feed = TelemetryFeed(lambda: "right", stream=stream)
    feed.start()
    deadline = time.monotonic() + 5
    while feed.status != "reading" and time.monotonic() < deadline:
        time.sleep(0.01)
    feed.close()
    thread = feed._thread  # pyright: ignore[reportPrivateUsage]
    assert thread is not None
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert feed.readings() == {}
