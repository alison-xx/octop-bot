"""Voice calls with a Bot: voices, per-Bot settings and the call socket (mobile/PROTOCOL.md §V)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.websockets import WebSocketState

from octop.api.common.stream_auth import stream_user
from octop.api.common.voice_call_tasks import task_starter
from octop.api.deps import current_user, get_server
from octop.i18n import tr
from octop.infra.agents.bot_workspace import require_own_bot
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.utils.locale import normalize_locale, resolve_request_locale
from octop.infra.voice_call import own_key, prefs
from octop.infra.voice_call.bridge import REGISTRY, CallSession
from octop.infra.voice_call.service import (
    call_preferences,
    call_settings,
    check_key,
    set_greeting,
    start_call,
)
from octop.infra.voice_call.upstream import CallError
from octop.infra.voice_call.voices import VOICES, avatar_path, get_voice, preview_path

logger = logging.getLogger(__name__)
router = APIRouter()

# A phone frame is 20–100 ms of 16 kHz PCM16 (640–3200 bytes); anything far larger is refused.
_MAX_AUDIO_FRAME = 32000


class VoiceOption(BaseModel):
    id: str
    name: str
    style: str
    gender: Literal["female", "male"]
    language: Literal["zh", "en"]
    avatar: str = Field(description="Server path of the voice's portrait (512×512 WebP, no auth).")


class VoiceList(BaseModel):
    default: str = Field(description="The account's default call voice.")
    voices: list[VoiceOption]


class CallSettingsOut(BaseModel):
    voice: str = Field(description="The voice this Bot speaks with on calls.")
    voice_is_default: bool = Field(description="True when the Bot follows the account default.")
    available: bool = Field(description="Whether a call can start now.")
    unavailable_code: str | None = Field(
        default=None, description="Why not, e.g. LYNXCE_ACCOUNT_REQUIRED."
    )
    credits_per_minute: float | None = Field(
        default=None,
        description="Lynxce credits per call minute, by the second: the relay's last quote, else the published rate.",
    )
    mode: Literal["lynxce", "own_key", "none"] = Field(
        description="How calls reach the model: Lynxce credits, the user's own 千问 key, or neither yet."
    )
    credits_left: float | None = Field(
        default=None,
        description="Spendable Lynxce credits (lynxce mode); null when unknown. Below credits_per_minute, offer a top-up instead of dialing.",
    )
    greeting: bool = Field(description="The Bot speaks first when the call connects.")


class OwnKeyState(BaseModel):
    allowed: bool = Field(
        description="False on Octop Bot cloud, which always calls through Lynxce."
    )
    configured: bool
    key_hint: str | None = Field(default=None, description="The saved key's last 4 characters.")


class CallPreferencesOut(BaseModel):
    voice: str = Field(description="The account's default call voice.")
    greeting: bool = Field(description="The Bot speaks first when the call connects.")
    mode: Literal["lynxce", "own_key", "none"]
    own_key: OwnKeyState
    key_help_url: str = Field(description="Where to create a 千问 (DashScope) API key.")


class CallPreferencesIn(BaseModel):
    voice: str | None = None
    greeting: bool | None = None


class OwnKeyIn(BaseModel):
    # One token, surrounding whitespace allowed (pasted keys often carry a newline).
    api_key: str = Field(max_length=own_key.MAX_KEY_LENGTH, pattern=r"^\s*\S+\s*$")


class OwnKeyTestIn(BaseModel):
    api_key: str | None = Field(
        default=None, max_length=own_key.MAX_KEY_LENGTH, description="Absent: test the saved key."
    )


class OwnKeyTestOut(BaseModel):
    ok: bool
    code: str | None = None
    message: str | None = None


class VoiceChoice(BaseModel):
    voice: str | None = Field(
        default=None, description="A voice id; null returns the Bot to the account default."
    )


class DefaultVoice(BaseModel):
    voice: str


def _require_voice(voice: str | None) -> None:
    if voice is not None and get_voice(voice) is None:
        raise OctopError(ErrorCode.NOT_FOUND, f"unknown voice {voice!r}")


async def _settings_out(server: Any, user: User, agent_id: str) -> CallSettingsOut:
    s = await call_settings(server.services, user.id, agent_id)
    return CallSettingsOut(
        voice=s.voice,
        voice_is_default=s.voice_is_default,
        available=s.available,
        unavailable_code=s.unavailable_code,
        credits_per_minute=s.credits_per_minute,
        mode=s.mode,
        credits_left=s.credits_left,
        greeting=s.greeting,
    )


async def _preferences_out(server: Any, user: User) -> CallPreferencesOut:
    p = await call_preferences(server.services, user.id)
    return CallPreferencesOut(
        voice=p.voice,
        greeting=p.greeting,
        mode=p.mode,
        own_key=OwnKeyState(
            allowed=p.own_key_allowed,
            configured=p.own_key_hint is not None,
            key_hint=p.own_key_hint,
        ),
        key_help_url=own_key.KEY_HELP_URL,
    )


@router.get("/voice-call/voices", summary="List call voices", response_model=VoiceList)
async def list_voices(
    request: Request,
    user: User = Depends(current_user),
    server: Any = Depends(get_server),
) -> VoiceList:
    locale = resolve_request_locale(request)
    default = await asyncio.to_thread(prefs.account_voice, server.services.settings_repo, user.id)
    return VoiceList(
        default=default, voices=[VoiceOption.model_validate(v.public(locale)) for v in VOICES]
    )


@router.get(
    "/voice-call/voices/{voice_id}/preview",
    summary="Play a voice sample",
    description="A ~5 s AAC clip (audio/mp4) of the voice; clients may cache it by id.",
    response_class=FileResponse,
)
async def voice_preview(voice_id: str, _: User = Depends(current_user)) -> FileResponse:
    path = preview_path(voice_id)
    if path is None:
        raise OctopError(ErrorCode.NOT_FOUND, "voice not found")
    return FileResponse(
        path, media_type="audio/mp4", headers={"Cache-Control": "private, max-age=86400"}
    )


@router.get(
    "/voice-call/avatars/{voice_id}.webp",
    summary="A voice's portrait",
    description="512×512 WebP. Public (no auth): fixed art for the bundled voice catalog.",
    response_class=FileResponse,
)
async def voice_avatar(voice_id: str) -> FileResponse:
    path = avatar_path(voice_id)
    if path is None:
        raise OctopError(ErrorCode.NOT_FOUND, "voice not found")
    return FileResponse(
        # The listed URL carries ?v=<content hash>, so a long cache is safe.
        path,
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=2592000, immutable"},
    )


@router.get(
    "/voice-call/preferences",
    summary="Call preferences",
    response_model=CallPreferencesOut,
    description="Default voice, greeting, and how calls are paid for (Lynxce credits or an own 千问 key).",
)
async def get_preferences(
    user: User = Depends(current_user), server: Any = Depends(get_server)
) -> CallPreferencesOut:
    return await _preferences_out(server, user)


@router.put(
    "/voice-call/preferences", summary="Change call preferences", response_model=CallPreferencesOut
)
async def put_preferences(
    body: CallPreferencesIn,
    user: User = Depends(current_user),
    server: Any = Depends(get_server),
) -> CallPreferencesOut:
    _require_voice(body.voice)
    if body.voice is not None:
        await asyncio.to_thread(
            prefs.set_account_voice, server.services.settings_repo, user.id, body.voice
        )
    if body.greeting is not None:
        await set_greeting(server.services, user.id, body.greeting)
    return await _preferences_out(server, user)


def _require_own_key_allowed() -> None:
    if not own_key.allowed():
        raise OctopError(ErrorCode.FORBIDDEN, "Octop Bot cloud calls through Lynxce.")


@router.put(
    "/voice-call/own-key",
    summary="Save my own 千问 API key",
    response_model=CallPreferencesOut,
    description="Local/self-hosted only. Stored encrypted; never returned (only its last 4 characters). Calls then go straight to DashScope.",
)
async def put_own_key(
    body: OwnKeyIn,
    user: User = Depends(current_user),
    server: Any = Depends(get_server),
) -> CallPreferencesOut:
    _require_own_key_allowed()
    await own_key.save(server.services, user.id, body.api_key.strip())
    return await _preferences_out(server, user)


@router.delete(
    "/voice-call/own-key", summary="Remove my own 千问 API key", response_model=CallPreferencesOut
)
async def delete_own_key(
    user: User = Depends(current_user), server: Any = Depends(get_server)
) -> CallPreferencesOut:
    await own_key.remove(server.services, user.id)
    return await _preferences_out(server, user)


@router.post(
    "/voice-call/own-key/test",
    summary="Test a 千问 API key",
    response_model=OwnKeyTestOut,
    description="Opens a DashScope realtime session with the key and closes it (no audio, nothing billed).",
)
async def test_own_key(
    body: OwnKeyTestIn,
    request: Request,
    user: User = Depends(current_user),
    server: Any = Depends(get_server),
) -> OwnKeyTestOut:
    _require_own_key_allowed()
    code = await check_key(server.services, user.id, body.api_key)
    if code is None:
        return OwnKeyTestOut(ok=True)
    locale = resolve_request_locale(request)
    return OwnKeyTestOut(ok=False, code=code, message=tr(f"voice_call.errors.{code}", locale))


@router.put("/voice-call/default", summary="Set the account's default call voice")
async def set_default_voice(
    body: DefaultVoice,
    user: User = Depends(current_user),
    server: Any = Depends(get_server),
) -> DefaultVoice:
    _require_voice(body.voice)
    await asyncio.to_thread(
        prefs.set_account_voice, server.services.settings_repo, user.id, body.voice
    )
    return body


@router.get(
    "/agents/{agent_id}/voice-call",
    summary="A Bot's call settings",
    response_model=CallSettingsOut,
    description="Voice, greeting, and whether a call can start (a Lynxce sign-in, or an own 千问 key on a local server).",
)
async def get_call_settings(
    agent_id: str,
    user: User = Depends(current_user),
    server: Any = Depends(get_server),
) -> CallSettingsOut:
    return await _settings_out(server, user, agent_id)


@router.put(
    "/agents/{agent_id}/voice-call",
    summary="Change a Bot's call voice",
    response_model=CallSettingsOut,
)
async def put_call_settings(
    agent_id: str,
    body: VoiceChoice,
    user: User = Depends(current_user),
    server: Any = Depends(get_server),
) -> CallSettingsOut:
    _require_voice(body.voice)
    await asyncio.to_thread(require_own_bot, server.services, user.id, agent_id)
    await asyncio.to_thread(
        prefs.set_bot_voice, server.services.settings_repo, agent_id, body.voice
    )
    return await _settings_out(server, user, agent_id)


class _Client:
    """The App socket as the call sees it; sends are serialized."""

    def __init__(self, websocket: WebSocket) -> None:
        self._ws = websocket
        self._lock = asyncio.Lock()

    async def send_json(self, data: dict[str, Any]) -> None:
        async with self._lock:
            await self._ws.send_text(json.dumps(data, ensure_ascii=False))

    async def send_bytes(self, data: bytes) -> None:
        async with self._lock:
            await self._ws.send_bytes(data)

    async def close(self) -> None:
        async with self._lock:
            if self._ws.application_state == WebSocketState.CONNECTED:
                await self._ws.close(code=1000)


# Close codes an App sends when it leaves on purpose (hang-up, error, page closed). Only a socket
# that dropped (no close frame: 1006) keeps the call for a resume, so a call that failed on the
# phone (no microphone, say) is not kept open, and billed, through the resume window.
_DELIBERATE_CLOSE = frozenset({1000, 1001})


async def _closed_on_purpose(call: Any, code: Any) -> bool:
    if code not in _DELIBERATE_CLOSE:
        return False
    await call.end("hangup")
    return True


@router.websocket("/agents/{agent_id}/voice-call/ws")
async def call_socket(
    websocket: WebSocket,
    agent_id: str,
    token: str | None = Query(default=None),
    thread_id: str | None = Query(default=None),
    voice: str | None = Query(default=None),
    call_id: str | None = Query(default=None),
    resume: str | None = Query(default=None),
    locale: str | None = Query(default=None),
) -> None:
    """One phone call. Binary frames are PCM16 audio (16 kHz up, 24 kHz down); text is JSON."""
    server = websocket.app.state.octop_server
    try:
        user = stream_user(server, websocket, "voice_call", token)
    except OctopError:
        await websocket.close(code=4001, reason="auth failed")
        return
    try:
        await asyncio.to_thread(require_own_bot, server.services, user.id, agent_id)
    except OctopError:
        await websocket.close(code=4003, reason="forbidden")
        return
    lang = normalize_locale(locale) if locale else resolve_request_locale(websocket)

    call: CallSession | None
    if call_id:
        call = REGISTRY.resume(call_id, resume or "", user_id=user.id, agent_id=agent_id)
        if call is None:
            await websocket.close(code=4404, reason="call not found")
            return
        await websocket.accept()
    else:
        await websocket.accept()
        try:
            call = await start_call(
                runtime=server.app_runtime,
                services=server.services,
                user_id=user.id,
                agent_id=agent_id,
                thread_id=thread_id,
                voice=voice,
                locale=lang,
                task_starter=task_starter(server, agent_id=agent_id, user=user, locale=lang),
            )
        except CallError as exc:
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "error",
                            "code": exc.code,
                            "message": tr(f"voice_call.errors.{exc.code}", lang),
                        },
                        ensure_ascii=False,
                    )
                )
                await websocket.close(code=1000)
            return

    client = _Client(websocket)
    await call.attach(client, resumed=bool(call_id))
    ended = False
    try:
        while websocket.application_state == WebSocketState.CONNECTED:
            message = await websocket.receive()
            if message.get("type") == "websocket.disconnect":
                ended = await _closed_on_purpose(call, message.get("code"))
                break
            chunk = message.get("bytes")
            if chunk is not None:
                if len(chunk) <= _MAX_AUDIO_FRAME:
                    await call.audio(chunk)
                continue
            raw = message.get("text")
            if not raw:
                continue
            try:
                frame = json.loads(raw)
            except ValueError:
                continue
            if isinstance(frame, dict):
                await call.control(frame)
                if frame.get("type") == "hangup":
                    ended = True
                    break
    except WebSocketDisconnect as exc:
        ended = await _closed_on_purpose(call, exc.code)
    finally:
        if not ended:
            call.detach(client)
        if websocket.application_state == WebSocketState.CONNECTED:
            with contextlib.suppress(RuntimeError, WebSocketDisconnect):
                await websocket.close()
