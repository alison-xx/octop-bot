"""Which voice a Bot speaks with on calls: its own choice, else the account's default."""

from __future__ import annotations

from typing import Any

from octop.infra.voice_call.voices import DEFAULT_VOICE, get_voice


def _bot_key(agent_id: str) -> str:
    return f"voice_call:voice:agent:{agent_id}"


def _default_key(user_id: int) -> str:
    return f"voice_call:voice:user:{user_id}"


def account_voice(settings: Any, user_id: int) -> str:
    stored = settings.get(_default_key(user_id))
    return stored if get_voice(stored) else DEFAULT_VOICE


def bot_voice(settings: Any, user_id: int, agent_id: str) -> tuple[str, bool]:
    """The Bot's call voice and whether it follows the account default."""
    stored = settings.get(_bot_key(agent_id))
    if get_voice(stored):
        return str(stored), False
    return account_voice(settings, user_id), True


def set_bot_voice(settings: Any, agent_id: str, voice: str | None) -> None:
    if voice is None:
        settings.delete(_bot_key(agent_id))
    else:
        settings.set(_bot_key(agent_id), voice)


def set_account_voice(settings: Any, user_id: int, voice: str) -> None:
    settings.set(_default_key(user_id), voice)


def _greeting_key(user_id: int) -> str:
    return f"voice_call:greeting:user:{user_id}"


def greeting(settings: Any, user_id: int) -> bool:
    """Whether the Bot speaks first when a call connects (on unless the user turned it off)."""
    return bool(settings.get(_greeting_key(user_id)) != "0")


def set_greeting(settings: Any, user_id: int, on: bool) -> None:
    settings.set(_greeting_key(user_id), "1" if on else "0")
