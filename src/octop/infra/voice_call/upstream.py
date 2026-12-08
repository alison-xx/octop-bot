"""One connection to the realtime model, through one of two routes (``mobile/PROTOCOL.md`` §V).

- ``lynxce``: Lynxce's relay, which holds the model key and bills the call in credits. Octop signs
  in with the same Lynxce credential its chats use. Always this route on Octop Bot cloud.
- ``own_key``: a local or self-hosted server calling DashScope directly with the user's own key.

Both speak the model's own event protocol (``session.update``, ``input_audio_buffer.append``,
``response.audio.delta``, …); the relay adds a few ``lynxce.*`` events of its own.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from octop.infra.agents.providers.lynxce import lynxce_headers
from octop.infra.errors import OctopError

if TYPE_CHECKING:
    from octop.infra.db.services import SharedServices

logger = logging.getLogger(__name__)

MODEL = "qwen-audio-3.1-realtime-flash"
# Lynxce's published call rate (12-08: 10 credits a minute, by the second, search included).
# Shown as "about N credits a minute" until the relay quotes its live rate in lynxce.session.
QUOTED_CREDITS_PER_MINUTE = 10.0
RELAY_URL = "wss://api.lynxce.cn/api/v1/realtime"
DASHSCOPE_URL = "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
CALL_ID_HEADER = "X-Lynxce-Call-Id"
CONNECT_TIMEOUT_SECONDS = 10.0
# Bounded memory per turn: a model reply rarely exceeds a few hundred KB of base64 audio.
MAX_EVENT_BYTES = 8 << 20


class CallError(Exception):
    """A call failure the App shows: ``code`` is one of ``voice_call.errors.*``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


Mode = Literal["lynxce", "own_key"]


@dataclass(frozen=True)
class Route:
    mode: Mode
    bearer: str


def relay_url() -> str:
    return os.environ.get("OCTOP_VOICE_CALL_RELAY_URL", "").strip() or RELAY_URL


def dashscope_url() -> str:
    return os.environ.get("OCTOP_VOICE_CALL_DASHSCOPE_URL", "").strip() or DASHSCOPE_URL


async def relay_bearer(services: SharedServices, user_id: int) -> str:
    """The user's Lynxce credential: the cloud/desktop model key, else the OAuth sign-in."""
    from octop.infra.agents.providers import lynxce  # noqa: PLC0415
    from octop.infra.desktop import bot_cloud_enabled  # noqa: PLC0415

    try:
        if bot_cloud_enabled():
            return await lynxce.cloud_model_key(services, user_id)
        secret = await asyncio.to_thread(lynxce._cloud_key_secret, services, user_id)
        if secret:
            return secret
        from octop.infra.auth.lynxce import get_access_token  # noqa: PLC0415

        grant = await asyncio.to_thread(lynxce._connection, services, user_id)
        return await get_access_token(services, user_id, expected_connection_id=grant)
    except OctopError:
        raise CallError("LYNXCE_ACCOUNT_REQUIRED") from None


async def resolve_route(services: SharedServices, user_id: int) -> Route:
    """The user's own key when they saved one, else their Lynxce credential.

    Without either, cloud asks for the Lynxce sign-in and a local server asks for a key.
    """
    from octop.infra.voice_call import own_key  # noqa: PLC0415

    key = await own_key.load(services, user_id)
    if key:
        return Route("own_key", key)
    try:
        return Route("lynxce", await relay_bearer(services, user_id))
    except CallError:
        if own_key.allowed():
            raise CallError("VOICE_CALL_KEY_REQUIRED") from None
        raise


def _status_error(status: int, mode: Mode = "lynxce") -> CallError:
    if mode == "own_key":
        if status in (401, 403):
            return CallError("VOICE_CALL_KEY_INVALID")
        if status == 402:
            return CallError("VOICE_CALL_KEY_NO_BALANCE")
    if status in (401, 403):
        return CallError("LYNXCE_ACCOUNT_REQUIRED")
    if status == 402:
        return CallError("INSUFFICIENT_CREDITS")
    if status == 429:
        return CallError("VOICE_CALL_BUSY")
    if status in (404, 501, 503):
        return CallError("VOICE_CALL_UNAVAILABLE")
    return CallError("NETWORK_ERROR")


def close_error(code: int | None) -> CallError | None:
    """The relay's own close codes (4401 sign-in, 4402 credits, 4429 busy, 4503 off)."""
    return {
        4401: CallError("LYNXCE_ACCOUNT_REQUIRED"),
        4402: CallError("INSUFFICIENT_CREDITS"),
        4429: CallError("VOICE_CALL_BUSY"),
        4503: CallError("VOICE_CALL_UNAVAILABLE"),
    }.get(code or 0)


# DashScope's error codes for a key it refuses, and for an account in arrears.
_KEY_INVALID_CODES = {"invalidapikey", "invalid_api_key", "accessdenied", "unauthorized"}
_NO_BALANCE_CODES = {"arrearage", "insufficient_quota", "accessdenied.unpurchased"}


def event_error(error: Any, mode: Mode) -> CallError:
    """An ``error`` event while the session starts: a key problem in ``own_key`` mode."""
    if mode == "own_key" and isinstance(error, dict):
        code = str(error.get("code") or "").lower()
        if code in _KEY_INVALID_CODES:
            return CallError("VOICE_CALL_KEY_INVALID")
        if code in _NO_BALANCE_CODES:
            return CallError("VOICE_CALL_KEY_NO_BALANCE")
    return CallError("VOICE_CALL_UNAVAILABLE")


class Upstream:
    """A thin, typed wrapper over the relay WebSocket."""

    def __init__(self, ws: ClientConnection) -> None:
        self._ws = ws

    @classmethod
    async def open(cls, route: Route, *, agent_id: str, call_id: str) -> Upstream:
        headers = {"Authorization": f"Bearer {route.bearer}"}
        if route.mode == "lynxce":
            url = f"{relay_url()}?model={MODEL}"
            headers = {**lynxce_headers(agent_id), CALL_ID_HEADER: call_id, **headers}
        else:
            url = f"{dashscope_url()}?model={MODEL}"
        try:
            ws = await asyncio.wait_for(
                connect(
                    url,
                    additional_headers=headers,
                    max_size=MAX_EVENT_BYTES,
                    open_timeout=CONNECT_TIMEOUT_SECONDS,
                    # The relay is reached directly; a system proxy breaks WebSocket upgrades.
                    proxy=None,
                ),
                timeout=CONNECT_TIMEOUT_SECONDS + 1,
            )
        except InvalidStatus as exc:
            raise _status_error(exc.response.status_code, route.mode) from None
        except (OSError, TimeoutError, WebSocketException):
            logger.warning("voice call: %s connect failed", route.mode, exc_info=True)
            raise CallError("NETWORK_ERROR") from None
        return cls(ws)

    async def send(self, event: dict[str, Any]) -> None:
        await self._ws.send(json.dumps(event, ensure_ascii=False))

    async def append_audio(self, pcm: bytes) -> None:
        await self.send(
            {"type": "input_audio_buffer.append", "audio": base64.b64encode(pcm).decode("ascii")}
        )

    async def events(self) -> AsyncIterator[dict[str, Any]]:
        """Parsed events until the relay closes; a refusal close raises :class:`CallError`."""
        try:
            async for raw in self._ws:
                try:
                    event = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    yield event
        except ConnectionClosed:
            pass
        error = close_error(self._ws.close_code)
        if error is not None:
            raise error

    async def close(self) -> None:
        with contextlib.suppress(TimeoutError, WebSocketException, OSError):
            await asyncio.wait_for(self._ws.close(), timeout=3)


def session_config(
    *, instructions: str, voice: str, tools: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """The ``session.update`` body: server VAD turns, built-in transcription, web search on,
    and the Bot-task functions when the call may hand work to the Bot."""
    config: dict[str, Any] = {
        "modalities": ["text", "audio"],
        "voice": voice,
        "instructions": instructions,
        "turn_detection": {"type": "server_vad", "silence_duration_ms": 500},
        "max_history_turns": 20,
        "enable_search": True,
    }
    if tools:
        config["tools"] = tools
    return config


async def test_key(api_key: str) -> CallError | None:
    """Open a DashScope session with this key and close it; no audio, so nothing is billed."""
    try:
        upstream = await Upstream.open(Route("own_key", api_key), agent_id="", call_id="")
    except CallError as exc:
        return exc
    try:
        await upstream.send({"type": "session.update", "session": {"modalities": ["text"]}})
        async with asyncio.timeout(CONNECT_TIMEOUT_SECONDS):
            async for event in upstream.events():
                if event.get("type") == "session.updated":
                    return None
                if event.get("type") == "error":
                    return event_error(event.get("error"), "own_key")
        return CallError("NETWORK_ERROR")
    except TimeoutError:
        return CallError("NETWORK_ERROR")
    except CallError as exc:
        return exc
    finally:
        await upstream.close()
