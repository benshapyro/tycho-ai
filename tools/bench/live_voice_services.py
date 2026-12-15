"""The live voice services live_voice.py compares, and the voice that speaks its lines.

Each adapter opens one session a line, plays the line as a microphone would, hands
anything the service asks to Tycho's stand-in brain, and reports what came back. They
were written from each provider's documents on 14 December 2026 and first run on the
maintainer's PC: every event a service sends is kept (``Turn.events``, without the
sound) so a wrong guess about an event's name shows in ``live_voice.events.jsonl``.

Not type-checked with the rest (pyproject's pyright ``exclude``): the providers'
packages aren't installed for CI. Run with
``uv run --with websockets --with google-genai python tools/bench/live_voice.py``.
"""

import asyncio
import base64
import json
from typing import Any

import httpx2
from live_voice import INSTRUCTIONS, RATE, Stopwatch, Turn, Tycho, microphone, resample

from tycho import credentials

GEORGE = "JBFqnCBsd6RMkjVDRZzb"
ASK = "ask_tycho"
ASK_HELP = "Ask Tycho's brain to do something in the ship or to answer a fact about the game."
QUIET_END = 2.5
"""No sound for this long after an answer began means the answer is over."""


def _key(name: str) -> str:
    key = credentials.get(name)
    if key is None:
        raise SystemExit(f"No {name} key. Run: uv run python -m tycho.credentials set {name}")
    return key


LOUD = 200
"""A 16-bit sample over this is sound; GPT-Live streams silent frames all the time."""


def _loud(audio: str) -> bool:
    """Whether a base64 PCM frame has any sound in it, not just the line kept open."""
    import numpy as np

    samples = np.frombuffer(base64.b64decode(audio), dtype="<i2")
    return bool(len(samples)) and int(np.abs(samples.astype(np.int32)).max()) > LOUD


def _words_only(heard: str) -> str:
    """What was heard without the sounds GPT-Live writes in brackets ("[lip smack]")."""
    import re

    return " ".join(re.sub(r"\[[^\]]*\]", " ", heard).split())


def _kept(event: dict[str, Any]) -> dict[str, Any]:
    """An event for the record, with any sound cut out."""
    return {
        k: (f"<{len(v)} characters>" if isinstance(v, str) and len(v) > 400 else v)
        for k, v in event.items()
    }


async def speak(text: str) -> bytes:
    """A line spoken by ElevenLabs, as 24 kHz PCM: the player's voice for the test."""
    url = f"https://api.elevenlabs.io/v1/text-to-speech/{GEORGE}?output_format=pcm_{RATE}"
    async with httpx2.AsyncClient(headers={"xi-api-key": _key("elevenlabs")}, timeout=60) as c:
        response = await c.post(url, json={"text": text, "model_id": "eleven_flash_v2_5"})
        response.raise_for_status()
        return response.content


class Sound:
    """The microphone and the headphones for a talk (``live_talk.py``), at one rate."""

    def __init__(self, rate: int) -> None:
        import threading

        import sounddevice as sd

        self.rate = rate
        self._loop = asyncio.get_running_loop()
        self._heard: asyncio.Queue[bytes] = asyncio.Queue()
        self._out = bytearray()
        self._lock = threading.Lock()
        block = rate // 10
        self._mic = sd.RawInputStream(
            samplerate=rate, channels=1, dtype="int16", blocksize=block, callback=self._record
        )
        self._speaker = sd.RawOutputStream(
            samplerate=rate, channels=1, dtype="int16", blocksize=block, callback=self._fill
        )

    def _record(self, data: Any, frames: int, when: Any, status: Any) -> None:
        self._loop.call_soon_threadsafe(self._heard.put_nowait, bytes(data))

    def _fill(self, out: Any, frames: int, when: Any, status: Any) -> None:
        with self._lock:
            chunk = bytes(self._out[: len(out)])
            del self._out[: len(out)]
        out[: len(chunk)] = chunk
        out[len(chunk) :] = bytes(len(out) - len(chunk))

    def __enter__(self) -> Sound:
        self._mic.start()
        self._speaker.start()
        return self

    def __exit__(self, *_: object) -> None:
        self._mic.stop()
        self._speaker.stop()
        self._mic.close()
        self._speaker.close()

    async def chunks(self):
        """The microphone, a tenth of a second at a time, for as long as the talk runs."""
        while True:
            yield await self._heard.get()

    def play(self, pcm: bytes) -> None:
        with self._lock:
            self._out.extend(pcm)

    def hush(self) -> None:
        """Drop what hasn't been played yet: the player talked over it."""
        with self._lock:
            self._out.clear()


class _Ending:
    """Ends a turn once an answer has begun and then gone quiet."""

    def __init__(self) -> None:
        self.last = 0.0
        self.busy = 0

    def sound(self) -> None:
        self.last = asyncio.get_running_loop().time()

    async def wait(self) -> None:
        loop = asyncio.get_running_loop()
        # A wait on the clock, not on one event: every sound moves the end.
        while not self.last or self.busy or loop.time() - self.last < QUIET_END:  # noqa: ASYNC110
            await asyncio.sleep(0.1)


class GptLive:
    """OpenAI's GPT-Live in client mode: it talks, and hands the work to the app."""

    name = "gpt-live"

    def __init__(self, model: str = "gpt-live-1.1") -> None:
        self.model = model
        self.key = _key("openai")

    def _session(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "instructions": INSTRUCTIONS,
            "audio": {
                "format": {"type": "audio/pcm", "rate": RATE},
                "output": {"voice": "marin"},
            },
            "delegation": {"type": "client"},
        }

    async def turn(self, pcm: bytes, tycho: Tycho) -> Turn:
        import websockets

        turn, watch, ending = Turn(), Stopwatch(), _Ending()
        headers = {"Authorization": f"Bearer {self.key}"}
        url = "wss://api.openai.com/v1/live/sessions"
        async with websockets.connect(url, additional_headers=headers) as ws:
            await ws.send(json.dumps({"type": "session.start", "session": self._session()}))

            async def answer(delegation: str) -> None:
                ending.busy += 1
                try:
                    turn.asked = turn.heard  # the event carries no words: Tycho gets what was heard
                    reply = await tycho(turn.heard)
                    await ws.send(
                        json.dumps(
                            {
                                "type": "session.commentary.append",
                                "delegation_id": delegation,
                                "content": reply,
                            }
                        )
                    )
                finally:
                    ending.busy -= 1

            async def listen() -> None:
                jobs: list[asyncio.Task[None]] = []
                async for raw in ws:
                    event = json.loads(raw)
                    kind = event.get("type", "")
                    if kind != "session.output_audio.delta":  # one every 0.1 s, even silent
                        turn.events.append(_kept(event))
                    if kind == "session.started":
                        started.set()
                    elif kind == "session.output_audio.delta" and _loud(event.get("delta", "")):
                        watch.sound()
                        ending.sound()
                    elif kind == "session.delegation.created":
                        jobs.append(asyncio.create_task(answer(event["delegation"]["id"])))
                    elif kind == "error":
                        turn.error = json.dumps(event)[:200]
                        ending.sound()
                    elif "transcript" in kind:
                        text = event.get("delta") or event.get("transcript") or ""
                        if "input" in kind:
                            turn.heard += text
                        else:
                            turn.said += text

            started = asyncio.Event()
            listener = asyncio.create_task(listen())
            try:
                await asyncio.wait_for(started.wait(), 15)
                async for chunk in microphone(pcm, watch):
                    await ws.send(
                        json.dumps(
                            {
                                "type": "session.input_audio.append",
                                "audio": base64.b64encode(chunk).decode("ascii"),
                            }
                        )
                    )
                await ending.wait()
                await ws.send(json.dumps({"type": "session.close"}))
            finally:
                listener.cancel()
        return watch.close(turn)

    async def converse(self, tycho: Any, said: Any) -> None:
        """Talk until cancelled. The player's words reach Tycho as GPT-Live heard them."""
        import websockets

        headers = {"Authorization": f"Bearer {self.key}"}
        url = "wss://api.openai.com/v1/live/sessions"
        heard, spoken, answering = [""], [""], [False]
        async with websockets.connect(url, additional_headers=headers) as ws:
            await ws.send(json.dumps({"type": "session.start", "session": self._session()}))

            async def answer(delegation: str) -> None:
                asked, heard[0] = _words_only(heard[0]), ""
                said(f'you: "{asked}"')
                reply = await tycho(asked)
                event = {
                    "type": "session.commentary.append",
                    "delegation_id": delegation,
                    "content": reply,
                }
                await ws.send(json.dumps(event))

            async def listen(sound: Sound) -> None:
                jobs: list[asyncio.Task[None]] = []
                async for raw in ws:
                    event = json.loads(raw)
                    kind = event.get("type", "")
                    if kind == "session.started":
                        started.set()
                    elif kind == "session.output_audio.delta":
                        sound.play(base64.b64decode(event.get("delta", "")))
                    elif kind == "session.delegation.created":
                        jobs.append(asyncio.create_task(answer(event["delegation"]["id"])))
                    elif kind == "error":
                        said(f"error: {json.dumps(event)[:300]}")
                    elif "interrupt" in kind or "speech_started" in kind:
                        sound.hush()
                    elif "transcript" in kind:
                        text = event.get("delta") or event.get("transcript") or ""
                        if "input" in kind:
                            if answering[0]:  # the player again: the answer is over
                                said(f'{self.name}: "{spoken[0].strip()}"')
                                spoken[0], answering[0] = "", False
                                # Small talk it answered by itself is over too: Tycho
                                # gets only what was said since (15 Dec: "Well howdy. Are
                                # you there? Gear down" missed the built-in phrase).
                                heard[0] = ""
                            heard[0] += text
                        else:
                            spoken[0] += text
                            answering[0] = True

            started = asyncio.Event()
            with Sound(RATE) as sound:
                listener = asyncio.create_task(listen(sound))
                try:
                    await asyncio.wait_for(started.wait(), 15)
                    said("Ready. Talk.")
                    async for chunk in sound.chunks():
                        if listener.done():
                            listener.result()  # the service hung up: say why
                            return
                        audio = base64.b64encode(chunk).decode("ascii")
                        await ws.send(
                            json.dumps({"type": "session.input_audio.append", "audio": audio})
                        )
                finally:
                    listener.cancel()


class GeminiLive:
    """Google's Gemini Live: its own model thinks, with Tycho as its one tool."""

    name = "gemini-live"

    def __init__(self, model: str = "gemini-4-live") -> None:
        self.model = model
        self.key = _key("google")

    async def turn(self, pcm: bytes, tycho: Tycho) -> Turn:
        from google import genai
        from google.genai import types

        turn, watch, ending = Turn(), Stopwatch(), _Ending()
        config = {
            "response_modalities": ["AUDIO"],
            "system_instruction": INSTRUCTIONS,
            "input_audio_transcription": {},
            "output_audio_transcription": {},
            "tools": [
                {
                    "function_declarations": [
                        {
                            "name": ASK,
                            "description": ASK_HELP,
                            # gemini-4-live's default, NON_BLOCKING, called Tycho again
                            # and again for one line (three asks for "drop the gear").
                            "behavior": "BLOCKING",
                            "parameters": {
                                "type": "OBJECT",
                                "properties": {"request": {"type": "STRING"}},
                                "required": ["request"],
                            },
                        }
                    ]
                }
            ],
        }
        client = genai.Client(api_key=self.key, http_options={"api_version": "v1beta"})
        async with client.aio.live.connect(model=self.model, config=config) as session:

            async def listen() -> None:
                while True:
                    async for response in session.receive():
                        if response.data is not None:
                            watch.sound()
                            ending.sound()
                        content = response.server_content
                        if content and content.input_transcription:
                            turn.heard += content.input_transcription.text or ""
                        if content and content.output_transcription:
                            turn.said += content.output_transcription.text or ""
                        if response.tool_call:
                            ending.busy += 1
                            try:
                                answers = []
                                for call in response.tool_call.function_calls:
                                    asked = str((call.args or {}).get("request", ""))
                                    turn.asked = asked
                                    turn.events.append({"type": "tool_call", "request": asked})
                                    answers.append(
                                        types.FunctionResponse(
                                            id=call.id,
                                            name=call.name,
                                            response={"result": await tycho(asked)},
                                        )
                                    )
                                await session.send_tool_response(function_responses=answers)
                            finally:
                                ending.busy -= 1

            listener = asyncio.create_task(listen())
            try:
                async for chunk in microphone(resample(pcm, RATE, 16_000), watch, rate=16_000):
                    await session.send_realtime_input(
                        audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
                    )
                await ending.wait()
            finally:
                listener.cancel()
        return watch.close(turn)


class ElevenLabsAgent:
    """An ElevenLabs agent with one client tool, ask_tycho. The agent is made once in
    the maintainer's ElevenLabs account (README: the prompt above, George's voice, PCM
    at 16 kHz both ways, a client tool ``ask_tycho(request)`` that waits for its answer)."""

    name = "elevenlabs-agent"

    def __init__(self, agent: str) -> None:
        self.agent = agent
        self.key = _key("elevenlabs")

    async def turn(self, pcm: bytes, tycho: Tycho) -> Turn:
        import websockets

        turn, watch, ending = Turn(), Stopwatch(), _Ending()
        async with httpx2.AsyncClient(headers={"xi-api-key": self.key}, timeout=30) as c:
            signed = await c.get(
                "https://api.elevenlabs.io/v1/convai/conversation/get-signed-url",
                params={"agent_id": self.agent},
            )
            signed.raise_for_status()
        async with websockets.connect(signed.json()["signed_url"]) as ws:
            await ws.send(json.dumps({"type": "conversation_initiation_client_data"}))

            async def answer(call: dict[str, Any]) -> None:
                ending.busy += 1
                try:
                    asked = str(call.get("parameters", {}).get("request", ""))
                    turn.asked = asked
                    result = {
                        "type": "client_tool_result",
                        "tool_call_id": call["tool_call_id"],
                        "result": await tycho(asked),
                        "is_error": False,
                    }
                    await ws.send(json.dumps(result))
                finally:
                    ending.busy -= 1

            async def listen() -> None:
                jobs: list[asyncio.Task[None]] = []
                async for raw in ws:
                    event = json.loads(raw)
                    kind = event.get("type", "")
                    if kind == "audio":
                        if _loud(event.get("audio_event", {}).get("audio_base_64", "")):
                            watch.sound()
                            ending.sound()
                        continue
                    turn.events.append(_kept(event))
                    if kind == "ping":
                        pong = {"type": "pong", "event_id": event["ping_event"]["event_id"]}
                        await ws.send(json.dumps(pong))
                    elif kind == "user_transcript":
                        turn.heard += event["user_transcription_event"]["user_transcript"]
                    elif kind == "agent_response":
                        turn.said += event["agent_response_event"]["agent_response"]
                    elif kind == "client_tool_call":
                        jobs.append(asyncio.create_task(answer(event["client_tool_call"])))

            listener = asyncio.create_task(listen())
            try:
                async for chunk in microphone(resample(pcm, RATE, 16_000), watch, rate=16_000):
                    message = {"user_audio_chunk": base64.b64encode(chunk).decode("ascii")}
                    await ws.send(json.dumps(message))
                await ending.wait()
            finally:
                listener.cancel()
        return watch.close(turn)

    async def converse(self, tycho: Any, said: Any) -> None:
        """Talk until cancelled, through the agent's one tool."""
        import websockets

        async with httpx2.AsyncClient(headers={"xi-api-key": self.key}, timeout=30) as c:
            signed = await c.get(
                "https://api.elevenlabs.io/v1/convai/conversation/get-signed-url",
                params={"agent_id": self.agent},
            )
            signed.raise_for_status()
        async with websockets.connect(signed.json()["signed_url"]) as ws:
            await ws.send(json.dumps({"type": "conversation_initiation_client_data"}))

            async def answer(call: dict[str, Any]) -> None:
                result = {
                    "type": "client_tool_result",
                    "tool_call_id": call["tool_call_id"],
                    "result": await tycho(str(call.get("parameters", {}).get("request", ""))),
                    "is_error": False,
                }
                await ws.send(json.dumps(result))

            async def listen(sound: Sound) -> None:
                jobs: list[asyncio.Task[None]] = []
                async for raw in ws:
                    event = json.loads(raw)
                    kind = event.get("type", "")
                    if kind == "audio":
                        sound.play(base64.b64decode(event["audio_event"]["audio_base_64"]))
                    elif kind == "interruption":
                        sound.hush()
                    elif kind == "ping":
                        pong = {"type": "pong", "event_id": event["ping_event"]["event_id"]}
                        await ws.send(json.dumps(pong))
                    elif kind == "user_transcript":
                        said(f'you: "{event["user_transcription_event"]["user_transcript"]}"')
                    elif kind == "agent_response":
                        said(f'{self.name}: "{event["agent_response_event"]["agent_response"]}"')
                    elif kind == "client_tool_call":
                        jobs.append(asyncio.create_task(answer(event["client_tool_call"])))

            with Sound(16_000) as sound:
                listener = asyncio.create_task(listen(sound))
                try:
                    said("Ready. Talk.")
                    async for chunk in sound.chunks():
                        if listener.done():
                            listener.result()
                            return
                        message = {"user_audio_chunk": base64.b64encode(chunk).decode("ascii")}
                        await ws.send(json.dumps(message))
                finally:
                    listener.cancel()


def talker(name: str, *, elevenlabs_agent: str = "") -> Any:
    """The service to talk to (``live_talk.py``)."""
    if name == "gpt-live":
        return GptLive()
    if not elevenlabs_agent:
        raise SystemExit("elevenlabs-agent needs --elevenlabs-agent AGENT_ID")
    return ElevenLabsAgent(elevenlabs_agent)


def services(wanted: list[str] | None, *, elevenlabs_agent: str = "") -> list[Any]:
    """The services asked for; with none named, every one that has what it needs."""
    stored = {name: credentials.get(name) is not None for name in ("openai", "google")}
    names = wanted or [
        name
        for name, ready in (
            ("gpt-live", stored["openai"]),
            ("gemini-live", stored["google"]),
            ("elevenlabs-agent", bool(elevenlabs_agent)),
        )
        if ready
    ]
    if not names:
        raise SystemExit("No service has a key yet. See tools/bench/README.md, live voice.")
    made: list[Any] = []
    for name in names:
        if name == "gpt-live":
            made.append(GptLive())
        elif name == "gemini-live":
            made.append(GeminiLive())
        elif name == "elevenlabs-agent":
            if not elevenlabs_agent:
                raise SystemExit("elevenlabs-agent needs --elevenlabs-agent AGENT_ID")
            made.append(ElevenLabsAgent(elevenlabs_agent))
        else:
            raise SystemExit(f"Unknown service {name}")
    return made
