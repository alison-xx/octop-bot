"""A live call: the App's socket on one side, the realtime relay on the other.

The App streams 16 kHz PCM16 and plays the 24 kHz PCM16 it receives (``mobile/PROTOCOL.md``
§V). A call survives a dropped App socket for :data:`RESUME_GRACE_SECONDS`, so a phone that
switches networks reconnects into the same call. When the call ends, the transcript is written
into the Bot's chat thread.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from octop.i18n import tr
from octop.infra.voice_call.instructions import ChatLine
from octop.infra.voice_call.upstream import (
    QUOTED_CREDITS_PER_MINUTE,
    CallError,
    Mode,
    Route,
    Upstream,
    event_error,
    session_config,
)

logger = logging.getLogger(__name__)

INPUT_RATE = 16000
OUTPUT_RATE = 24000
_OUTPUT_BYTES_PER_SECOND = OUTPUT_RATE * 2
RESUME_GRACE_SECONDS = 30.0
MAX_CALL_SECONDS = 60 * 60
TIME_LIMIT_WARNING_SECONDS = 60
SESSION_READY_TIMEOUT_SECONDS = 10.0
HISTORY_WAIT_SECONDS = 8.0
# More relay drops than this within the window end the call instead of reconnecting again.
MAX_DROPS = 3
DROP_WINDOW_SECONDS = 60.0
_BACKGROUND: set[asyncio.Future[None]] = set()


class CallClient(Protocol):
    """The App's side of the call (one WebSocket)."""

    async def send_json(self, data: dict[str, Any]) -> None: ...

    async def send_bytes(self, data: bytes) -> None: ...

    async def close(self) -> None: ...


@dataclass
class CallSetup:
    """Everything a call needs from Octop, gathered once when it starts."""

    agent_id: str
    user_id: int
    thread_id: str
    voice: str
    locale: str
    route: Callable[[], Awaitable[Route]]
    instructions: Callable[[list[ChatLine]], Awaitable[str]]
    save_voice: Callable[[str], Awaitable[None]]
    # call_id, lines, seconds, and the card's own fields (mode, voice, credits).
    write_history: Callable[[str, list[ChatLine], int, dict[str, Any]], Awaitable[None]]
    # The Bot speaks first when the call connects.
    greeting: bool = False
    # The call's model usage, summed over every answer, recorded once when it ends.
    record_usage: Callable[[dict[str, int]], Awaitable[None]] | None = None


@dataclass
class _Line:
    role: str
    text: str = ""
    final: bool = False
    audio: bool = False  # bot lines: whether any of its audio reached the App
    keep: bool = True


@dataclass
class _Turns:
    """Call lines in speaking order; user and bot transcripts complete out of order."""

    lines: list[_Line] = field(default_factory=list)
    by_id: dict[str, _Line] = field(default_factory=dict)

    def get(self, key: str, role: str) -> _Line:
        line = self.by_id.get(key)
        if line is None:
            line = self.by_id[key] = _Line(role)
            self.lines.append(line)
        return line

    def chat_lines(self) -> list[ChatLine]:
        return [ChatLine(x.role, x.text.strip()) for x in self.lines if x.keep and x.text.strip()]


class CallSession:
    def __init__(self, setup: CallSetup, registry: CallRegistry) -> None:
        self.setup = setup
        self.call_id = secrets.token_hex(8)
        self.resume = secrets.token_urlsafe(24)
        self.voice = setup.voice
        self.credits_per_minute: float | None = None
        self.mode: Mode = "lynxce"
        self._registry = registry
        self._started = time.monotonic()
        self._client: CallClient | None = None
        self._upstream: Upstream | None = None
        self._reader: asyncio.Task[None] | None = None
        self._timers: set[asyncio.Task[None]] = set()
        self._grace: asyncio.Task[None] | None = None
        self._turns = _Turns()
        self._response: str | None = None
        self._dropped: set[str] = set()
        self._playback_until = 0.0
        self._state = "listening"
        self._ended = False
        self._switching = False
        self._idle_closed = False
        self._drops: list[float] = []
        self._usage: dict[str, int] = {}

    # -- lifecycle --------------------------------------------------------------------------

    @property
    def elapsed(self) -> int:
        return int(time.monotonic() - self._started)

    async def start(self) -> None:
        await self._connect(self.voice, greet=self.setup.greeting)
        self._spawn(self._time_limit())

    async def _connect(self, voice: str, *, greet: bool = False) -> None:
        route = await self.setup.route()
        upstream = await Upstream.open(route, agent_id=self.setup.agent_id, call_id=self.call_id)
        try:
            instructions = await self.setup.instructions(self._turns.chat_lines())
            if greet:
                instructions += "\n" + tr("voice_call.instructions.greeting", self.setup.locale)
            await upstream.send(
                {
                    "type": "session.update",
                    "session": session_config(instructions=instructions, voice=voice),
                }
            )
            events = upstream.events()
            async with asyncio.timeout(SESSION_READY_TIMEOUT_SECONDS):
                async for event in events:
                    if event.get("type") == "lynxce.session":
                        self._on_lynxce_session(event)
                    elif event.get("type") == "session.updated":
                        break
                    elif event.get("type") == "error":
                        logger.warning("voice call: session refused: %s", event.get("error"))
                        raise event_error(event.get("error"), route.mode)
                else:
                    raise CallError("NETWORK_ERROR")
            if greet:
                # Answer now, with no user turn: the greeting line in the instructions says what.
                await upstream.send({"type": "response.create"})
        except BaseException:
            await upstream.close()
            raise
        self._upstream = upstream
        self.voice = voice
        self.mode = route.mode
        if route.mode == "own_key":
            self.credits_per_minute = None
        elif self.credits_per_minute is None:
            self.credits_per_minute = self._registry.credits_per_minute
        self._reader = asyncio.create_task(self._read(upstream, events))

    async def attach(self, client: CallClient, *, resumed: bool) -> None:
        if self._grace is not None:
            self._grace.cancel()
            self._grace = None
        self._client = client
        await self._send(
            {
                "type": "ready",
                "call_id": self.call_id,
                "resume": self.resume,
                "voice": self.voice,
                "input_rate": INPUT_RATE,
                "output_rate": OUTPUT_RATE,
                "thread_id": self.setup.thread_id,
                "resumed": resumed,
                "elapsed": self.elapsed,
                "max_seconds": MAX_CALL_SECONDS,
                "credits_per_minute": self.credits_per_minute,
                "mode": self.mode,
            }
        )
        await self._send({"type": "state", "state": self._state})

    def detach(self, client: CallClient) -> None:
        """The App's socket dropped: keep the call for a while so it can come back."""
        if self._client is not client or self._ended:
            return
        self._client = None
        self._grace = asyncio.create_task(self._expire())

    async def _expire(self) -> None:
        await asyncio.sleep(RESUME_GRACE_SECONDS)
        await self.end("timeout")

    async def end(self, reason: str, error: str | None = None) -> None:
        if self._ended:
            return
        self._ended = True
        self._registry.forget(self)
        current = asyncio.current_task()
        for task in [self._reader, self._grace, *self._timers]:
            if task is not None and task is not current:
                task.cancel()
        if self._upstream is not None:
            await self._upstream.close()
        seconds = self.elapsed
        if error is not None:
            await self._send(
                {
                    "type": "error",
                    "code": error,
                    "message": tr(f"voice_call.errors.{error}", self.setup.locale),
                }
            )
        if self._usage and self.setup.record_usage is not None:
            try:
                await self.setup.record_usage(dict(self._usage))
            except Exception:
                logger.exception("voice call: usage record failed call=%s", self.call_id)
        lines = self._turns.chat_lines()
        if lines:
            # ``ended`` promises the transcript is in the thread; a chat turn holding the session
            # lock may delay that, so wait only so long and let the write finish on its own.
            write = asyncio.ensure_future(self._write_history(lines, seconds))
            _BACKGROUND.add(write)
            write.add_done_callback(_BACKGROUND.discard)
            await asyncio.wait({write}, timeout=HISTORY_WAIT_SECONDS)
        await self._send(
            {
                "type": "ended",
                "reason": reason,
                "seconds": seconds,
                "thread_id": self.setup.thread_id,
            }
        )
        client, self._client = self._client, None
        if client is not None:
            with contextlib.suppress(Exception):
                await client.close()

    async def _write_history(self, lines: list[ChatLine], seconds: int) -> None:
        rate = self.credits_per_minute
        card = {
            "mode": self.mode,
            "voice": self.voice,
            "credits": round(seconds / 60 * rate, 1) if rate is not None else None,
        }
        try:
            await self.setup.write_history(self.call_id, lines, seconds, card)
        except Exception:
            logger.exception("voice call: transcript write-back failed call=%s", self.call_id)

    # -- App → call -------------------------------------------------------------------------

    async def audio(self, pcm: bytes) -> None:
        if self._upstream is None or self._switching or not pcm:
            return
        with contextlib.suppress(Exception):
            await self._upstream.append_audio(pcm)

    async def control(self, frame: dict[str, Any]) -> None:
        kind = frame.get("type")
        if kind == "ping":
            await self._send({"type": "pong", "t": frame.get("t")})
        elif kind == "interrupt":
            await self._interrupt(cancel=True)
            await self._set_state("listening")
        elif kind == "voice" and isinstance(frame.get("voice"), str):
            await self._switch_voice(frame["voice"])
        elif kind == "hangup":
            await self.end("hangup")

    async def _interrupt(self, *, cancel: bool) -> None:
        """Stop the Bot's current answer, including audio the App still has queued."""
        playing = time.monotonic() < self._playback_until
        if self._response is not None:
            self._dropped.add(self._response)
            if cancel and self._upstream is not None:
                with contextlib.suppress(Exception):
                    await self._upstream.send({"type": "response.cancel"})
        if playing or self._response is not None:
            await self._send({"type": "interrupted"})
        self._response = None
        self._playback_until = 0.0

    async def _switch_voice(self, voice: str) -> None:
        from octop.infra.voice_call.voices import get_voice  # noqa: PLC0415

        if get_voice(voice) is None or voice == self.voice or self._switching:
            return
        await self.setup.save_voice(voice)
        await self._reconnect(voice)

    async def _reconnect(self, voice: str, *, quiet: bool = False) -> None:
        """A new upstream session (the model fixes its voice per session), told what was said.

        ``quiet`` skips the banners: the model closes a session after three silent minutes,
        which the user should not see as a network problem.
        """
        self._switching = True
        if not quiet:
            await self._send({"type": "notice", "code": "reconnecting"})
        await self._interrupt(cancel=False)
        old, self._upstream = self._upstream, None
        if self._reader is not None and self._reader is not asyncio.current_task():
            self._reader.cancel()
        if old is not None:
            await old.close()
        try:
            await self._connect(voice)
        except CallError as exc:
            await self._fail(exc)
            return
        finally:
            self._switching = False
        if not quiet:
            await self._send({"type": "notice", "code": "reconnected", "voice": self.voice})
        await self._set_state("listening")

    # -- call → App -------------------------------------------------------------------------

    async def _send(self, data: dict[str, Any]) -> None:
        client = self._client
        if client is None:
            return
        try:
            await client.send_json(data)
        except Exception:  # noqa: BLE001 - the socket closed under us; detach handles it
            logger.debug("voice call: send failed", exc_info=True)

    async def _set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            await self._send({"type": "state", "state": state})

    async def _read(self, upstream: Upstream, events: Any) -> None:
        try:
            async for event in events:
                await self._on_event(event)
        except CallError as exc:
            await self._fail(exc)
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("voice call: upstream reader failed")
        if self._ended or self._upstream is not upstream:
            return
        # The relay dropped mid-call: a new session, told what was said, unless it keeps dropping.
        now = time.monotonic()
        self._drops = [t for t in self._drops if now - t < DROP_WINDOW_SECONDS] + [now]
        if len(self._drops) > MAX_DROPS:
            await self._fail(CallError("NETWORK_ERROR"))
            return
        quiet, self._idle_closed = self._idle_closed, False
        await self._reconnect(self.voice, quiet=quiet)

    async def _fail(self, error: CallError) -> None:
        await self.end("balance" if error.code == "INSUFFICIENT_CREDITS" else "error", error.code)

    def _on_lynxce_session(self, event: dict[str, Any]) -> None:
        rate = event.get("credits_per_minute")
        self.credits_per_minute = float(rate) if isinstance(rate, int | float) else None
        if self.credits_per_minute is not None:
            self._registry.credits_per_minute = self.credits_per_minute

    async def _on_event(self, event: dict[str, Any]) -> None:
        kind = str(event.get("type", ""))
        if kind == "response.audio.delta":
            await self._on_audio(event)
        elif kind == "input_audio_buffer.speech_started":
            # Server VAD heard the user: it cancels the answer upstream; the App drops its queue.
            await self._interrupt(cancel=False)
            self._turns.get(str(event.get("item_id")), "user")
            await self._set_state("user_speaking")
        elif kind == "input_audio_buffer.speech_stopped":
            await self._set_state("thinking")
        elif kind == "conversation.item.input_audio_transcription.delta":
            item = str(event.get("item_id"))
            line = self._turns.get(item, "user")
            line.text = f"{event.get('text') or ''}{event.get('stash') or ''}"
            await self._send(
                {"type": "user.transcript", "id": item, "text": line.text, "final": False}
            )
        elif kind == "conversation.item.input_audio_transcription.completed":
            item = str(event.get("item_id"))
            line = self._turns.get(item, "user")
            line.text, line.final = str(event.get("transcript") or ""), True
            await self._send(
                {"type": "user.transcript", "id": item, "text": line.text, "final": True}
            )
        elif kind == "response.created":
            response = event.get("response") or {}
            self._response = str(response.get("id") or "")
            self._turns.get(self._response, "assistant")
            await self._set_state("thinking")
        elif kind == "response.audio_transcript.delta":
            response = str(event.get("response_id"))
            line = self._turns.get(response, "assistant")
            line.text += str(event.get("delta") or "")
            if line.audio and response not in self._dropped:
                await self._send(
                    {"type": "bot.transcript", "id": response, "text": line.text, "final": False}
                )
        elif kind == "response.audio_transcript.done":
            line = self._turns.get(str(event.get("response_id")), "assistant")
            line.text = str(event.get("transcript") or line.text)
        elif kind == "response.done":
            await self._on_response_done(event.get("response") or {})
        elif kind == "lynxce.session":
            self._on_lynxce_session(event)
        elif kind == "lynxce.low_balance":
            minutes = event.get("minutes_left")
            await self._send(
                {
                    "type": "notice",
                    "code": "low_balance",
                    "minutes_left": minutes if isinstance(minutes, int) else None,
                }
            )
        elif kind == "error":
            error = event.get("error") or {}
            if isinstance(error, dict) and error.get("code") == "response_idle_timeout":
                self._idle_closed = True
            else:
                logger.info("voice call: upstream error %s", error)

    async def _on_audio(self, event: dict[str, Any]) -> None:
        response = str(event.get("response_id"))
        if response in self._dropped or self._client is None:
            return
        try:
            pcm = base64.b64decode(str(event.get("delta") or ""))
        except ValueError:
            return
        line = self._turns.get(response, "assistant")
        if not line.audio:
            line.audio = True
            await self._set_state("bot_speaking")
            if line.text:
                await self._send(
                    {"type": "bot.transcript", "id": response, "text": line.text, "final": False}
                )
        now = time.monotonic()
        self._playback_until = max(now, self._playback_until) + len(pcm) / _OUTPUT_BYTES_PER_SECOND
        client = self._client
        with contextlib.suppress(Exception):
            await client.send_bytes(pcm)

    def _add_usage(self, usage: Any) -> None:
        if not isinstance(usage, dict):
            return
        for key in ("input_tokens", "output_tokens", "total_tokens"):
            value = usage.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                self._usage[key] = self._usage.get(key, 0) + value
        self._usage["model_calls"] = self._usage.get("model_calls", 0) + 1

    async def _on_response_done(self, response: dict[str, Any]) -> None:
        self._add_usage(response.get("usage"))
        response_id = str(response.get("id") or self._response or "")
        line = self._turns.by_id.get(response_id)
        if line is not None:
            # An answer cut off before any of it was heard never happened, as far as the user knows.
            line.keep = line.audio or response.get("status") == "completed"
            line.final = True
            if line.audio and response_id not in self._dropped:
                await self._send(
                    {"type": "bot.transcript", "id": response_id, "text": line.text, "final": True}
                )
        if self._response == response_id:
            self._response = None
        self._spawn(self._listening_after_playback())

    async def _listening_after_playback(self) -> None:
        await asyncio.sleep(max(0.0, self._playback_until - time.monotonic()))
        if self._response is None and self._state in {"bot_speaking", "thinking"}:
            await self._set_state("listening")

    async def _time_limit(self) -> None:
        await asyncio.sleep(MAX_CALL_SECONDS - TIME_LIMIT_WARNING_SECONDS)
        await self._send(
            {"type": "notice", "code": "time_limit", "seconds_left": TIME_LIMIT_WARNING_SECONDS}
        )
        await asyncio.sleep(TIME_LIMIT_WARNING_SECONDS)
        await self.end("time_limit")

    def _spawn(self, coro: Awaitable[None]) -> None:
        task: asyncio.Task[None] = asyncio.ensure_future(coro)
        self._timers.add(task)
        task.add_done_callback(self._timers.discard)


class CallRegistry:
    """Live calls by id; one call per user (a redial replaces a call left hanging)."""

    def __init__(self) -> None:
        self._calls: dict[str, CallSession] = {}
        # The relay's last quoted rate, shown when a call connects; Lynxce's published rate until then.
        self.credits_per_minute: float | None = QUOTED_CREDITS_PER_MINUTE

    async def start(self, setup: CallSetup) -> CallSession:
        for call in [c for c in self._calls.values() if c.setup.user_id == setup.user_id]:
            await call.end("error")
        call = CallSession(setup, self)
        await call.start()
        self._calls[call.call_id] = call
        return call

    def resume(
        self, call_id: str, token: str, *, user_id: int, agent_id: str
    ) -> CallSession | None:
        call = self._calls.get(call_id)
        if (
            call is None
            or not secrets.compare_digest(call.resume, token)
            or call.setup.user_id != user_id
            or call.setup.agent_id != agent_id
        ):
            return None
        return call

    def forget(self, call: CallSession) -> None:
        if self._calls.get(call.call_id) is call:
            del self._calls[call.call_id]

    async def close_all(self) -> None:
        for call in list(self._calls.values()):
            await call.end("error")


REGISTRY = CallRegistry()
