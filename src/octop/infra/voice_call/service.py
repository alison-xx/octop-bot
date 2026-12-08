"""Starting a call for one of my Bots, and the per-Bot call settings."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from octop.infra.agents.bot_workspace import require_own_bot
from octop.infra.gateway.process.usage_record import record_turn_usage
from octop.infra.gateway.threads import ThreadRegistry
from octop.infra.voice_call import own_key, prefs, tasks
from octop.infra.voice_call.bridge import REGISTRY, CallSession, CallSetup
from octop.infra.voice_call.history import write_call_history
from octop.infra.voice_call.instructions import ChatLine, call_instructions
from octop.infra.voice_call.upstream import MODEL, CallError, Route, resolve_route, test_key
from octop.infra.voice_call.voices import get_voice

logger = logging.getLogger(__name__)
ModeOut = Literal["lynxce", "own_key", "none"]


@dataclass(frozen=True)
class CallSettings:
    voice: str
    voice_is_default: bool
    available: bool
    unavailable_code: str | None
    credits_per_minute: float | None
    mode: ModeOut
    credits_left: float | None
    greeting: bool


@dataclass(frozen=True)
class CallPreferences:
    voice: str
    greeting: bool
    mode: ModeOut
    own_key_allowed: bool
    own_key_hint: str | None


async def credits_left(services: Any, user_id: int) -> float | None:
    """Spendable Lynxce credits, or None when they cannot be read (dial anyway)."""
    from octop.infra.auth import lynxce_wallet  # noqa: PLC0415
    from octop.infra.desktop import bot_cloud_enabled  # noqa: PLC0415

    try:
        wallet = await lynxce_wallet.balance(
            services, user_id, "cloud" if bot_cloud_enabled() else "model"
        )
    except Exception:  # noqa: BLE001 - a balance we cannot read never blocks a call
        logger.debug("voice call: balance unavailable", exc_info=True)
        return None
    return wallet.credits


async def _route_or_code(services: Any, user_id: int) -> Route | str:
    try:
        return await resolve_route(services, user_id)
    except CallError as exc:
        return exc.code


async def call_settings(services: Any, user_id: int, agent_id: str) -> CallSettings:
    await asyncio.to_thread(require_own_bot, services, user_id, agent_id)
    settings = services.settings_repo
    voice, is_default = await asyncio.to_thread(prefs.bot_voice, settings, user_id, agent_id)
    greeting = await asyncio.to_thread(prefs.greeting, settings, user_id)
    route = await _route_or_code(services, user_id)
    if isinstance(route, str):
        return CallSettings(voice, is_default, False, route, None, "none", None, greeting)
    if route.mode == "own_key":
        return CallSettings(voice, is_default, True, None, None, "own_key", None, greeting)
    return CallSettings(
        voice,
        is_default,
        True,
        None,
        REGISTRY.credits_per_minute,
        "lynxce",
        await credits_left(services, user_id),
        greeting,
    )


async def call_preferences(services: Any, user_id: int) -> CallPreferences:
    settings = services.settings_repo
    voice = await asyncio.to_thread(prefs.account_voice, settings, user_id)
    greeting = await asyncio.to_thread(prefs.greeting, settings, user_id)
    key = await own_key.load(services, user_id)
    if key:
        mode: ModeOut = "own_key"
    else:
        route = await _route_or_code(services, user_id)
        mode = "none" if isinstance(route, str) else route.mode
    return CallPreferences(
        voice, greeting, mode, own_key.allowed(), own_key.key_hint(key) if key else None
    )


async def set_greeting(services: Any, user_id: int, on: bool) -> None:
    await asyncio.to_thread(prefs.set_greeting, services.settings_repo, user_id, on)


async def check_key(services: Any, user_id: int, api_key: str | None) -> str | None:
    """Try a key (the saved one when none is given); None when DashScope accepts it."""
    key = own_key.clean(api_key) if api_key else await own_key.load(services, user_id)
    if not key:
        return "VOICE_CALL_KEY_INVALID" if api_key else "VOICE_CALL_KEY_REQUIRED"
    error = await test_key(key)
    return error.code if error is not None else None


async def _thread_for_call(
    registry: ThreadRegistry, agent_id: str, user_id: int, thread_id: str | None
) -> str:
    if thread_id:
        thread = await asyncio.to_thread(registry.get_thread, thread_id)
        if thread is None or thread.agent_id != agent_id or thread.user_id != user_id:
            raise CallError("AGENT_NOT_FOUND")
        return thread_id
    session_key = ThreadRegistry.dashboard_key(agent_id=agent_id, user_id=user_id)
    bound = await asyncio.to_thread(registry.get_bound_thread_id, session_key)
    return bound or await registry.get_or_create(
        agent_id=agent_id,
        user_id=user_id,
        channel_type=ThreadRegistry.CHANNEL_DASHBOARD,
        channel_subject_id=str(user_id),
    )


async def start_call(
    *,
    runtime: Any,
    services: Any,
    user_id: int,
    agent_id: str,
    thread_id: str | None,
    voice: str | None,
    locale: str,
    task_starter: Callable[[str], tasks.StartTask] | None = None,
) -> CallSession:
    """Check the Bot, settle thread and voice, then open the upstream session.

    ``task_starter`` (thread id → how to start a Bot task there) lets the call hand work to the Bot.
    """
    from octop.infra.errors import OctopError  # noqa: PLC0415

    try:
        row = await asyncio.to_thread(require_own_bot, services, user_id, agent_id)
    except OctopError:
        raise CallError("AGENT_NOT_FOUND") from None
    gateway = runtime.gateway
    agents = runtime.agent_registry
    thread = await _thread_for_call(gateway.thread_registry, agent_id, user_id, thread_id)
    route = await resolve_route(services, user_id)
    if route.mode == "lynxce":
        left = await credits_left(services, user_id)
        rate = REGISTRY.credits_per_minute
        if left is not None and rate is not None and left < rate:
            raise CallError("INSUFFICIENT_CREDITS")
    greeting = await asyncio.to_thread(prefs.greeting, services.settings_repo, user_id)
    user_row = await asyncio.to_thread(services.user_repo.get, user_id)
    if not get_voice(voice):
        voice, _ = await asyncio.to_thread(
            prefs.bot_voice, services.settings_repo, user_id, agent_id
        )
    assert voice is not None
    timezone = services.config.default_timezone

    async def instructions(call_so_far: list[ChatLine]) -> str:
        workspace = await asyncio.to_thread(agents.workspace_for_agent, agent_id)
        text = await call_instructions(
            workspace=workspace,
            thread_message_repo=services.thread_message_repo,
            thread_id=thread,
            bot_name=row.name,
            locale=locale,
            timezone=timezone,
            extra=call_so_far,
        )
        return text

    async def save_voice(chosen: str) -> None:
        await asyncio.to_thread(prefs.set_bot_voice, services.settings_repo, agent_id, chosen)

    async def write_history(
        call_id: str, lines: list[ChatLine], seconds: int, card: dict[str, Any]
    ) -> None:
        await write_call_history(
            gateway=gateway,
            agent_registry=agents,
            thread_message_repo=services.thread_message_repo,
            agent_id=agent_id,
            thread_id=thread,
            call_id=call_id,
            lines=lines,
            seconds=seconds,
            locale=locale,
            card=card,
        )

    async def record_usage(usage: dict[str, int]) -> None:
        # Shown in 用量 like chats (source "voice_call"); credits are on the Lynxce ledger.
        await asyncio.to_thread(
            record_turn_usage,
            services.usage_repo,
            agent_id=agent_id,
            user_id=user_id,
            thread_id=thread,
            usage={**usage, "model": MODEL},
            source="voice_call",
            agent_name=row.name,
            username=str(getattr(user_row, "username", "") or ""),
        )

    setup = CallSetup(
        agent_id=agent_id,
        user_id=user_id,
        thread_id=thread,
        voice=voice,
        locale=locale,
        route=lambda: resolve_route(services, user_id),
        instructions=instructions,
        save_voice=save_voice,
        write_history=write_history,
        greeting=greeting,
        record_usage=record_usage,
        start_task=task_starter(thread) if task_starter is not None else None,
    )
    return await REGISTRY.start(setup)
