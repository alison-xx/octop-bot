"""Starting a call for one of my Bots, and the per-Bot call settings."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from octop.infra.agents.bot_workspace import require_own_bot
from octop.infra.gateway.threads import ThreadRegistry
from octop.infra.voice_call import prefs
from octop.infra.voice_call.bridge import REGISTRY, CallSession, CallSetup
from octop.infra.voice_call.history import write_call_history
from octop.infra.voice_call.instructions import ChatLine, call_instructions
from octop.infra.voice_call.upstream import CallError, relay_bearer
from octop.infra.voice_call.voices import get_voice


@dataclass(frozen=True)
class CallSettings:
    voice: str
    voice_is_default: bool
    available: bool
    unavailable_code: str | None
    credits_per_minute: float | None


async def call_settings(services: Any, user_id: int, agent_id: str) -> CallSettings:
    await asyncio.to_thread(require_own_bot, services, user_id, agent_id)
    voice, is_default = await asyncio.to_thread(
        prefs.bot_voice, services.settings_repo, user_id, agent_id
    )
    try:
        await relay_bearer(services, user_id)
    except CallError as exc:
        return CallSettings(voice, is_default, False, exc.code, None)
    return CallSettings(voice, is_default, True, None, REGISTRY.credits_per_minute)


async def _thread_for_call(
    registry: ThreadRegistry, agent_id: str, user_id: int, thread_id: str | None
) -> str:
    if thread_id:
        thread = registry.get_thread(thread_id)
        if thread is None or thread.agent_id != agent_id or thread.user_id != user_id:
            raise CallError("AGENT_NOT_FOUND")
        return thread_id
    session_key = ThreadRegistry.dashboard_key(agent_id=agent_id, user_id=user_id)
    return registry.get_bound_thread_id(session_key) or await registry.get_or_create(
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
) -> CallSession:
    """Check the Bot, settle thread and voice, then open the upstream session."""
    from octop.infra.errors import OctopError  # noqa: PLC0415

    try:
        row = await asyncio.to_thread(require_own_bot, services, user_id, agent_id)
    except OctopError:
        raise CallError("AGENT_NOT_FOUND") from None
    gateway = runtime.gateway
    agents = runtime.agent_registry
    thread = await _thread_for_call(gateway.thread_registry, agent_id, user_id, thread_id)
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

    async def write_history(call_id: str, lines: list[ChatLine], seconds: int) -> None:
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
        )

    setup = CallSetup(
        agent_id=agent_id,
        user_id=user_id,
        thread_id=thread,
        voice=voice,
        locale=locale,
        bearer=lambda: relay_bearer(services, user_id),
        instructions=instructions,
        save_voice=save_voice,
        write_history=write_history,
    )
    return await REGISTRY.start(setup)
