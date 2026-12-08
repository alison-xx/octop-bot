"""The call's system instructions: the Bot's persona, what it knows, and how to talk on a call."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from octop.i18n import tr
from octop.infra.agents.bot_side import visible_text

logger = logging.getLogger(__name__)

# Each part is cut to keep the instructions (re-read by the model on every turn) small.
_LIMITS = {"SOUL.md": 3000, "USER.md": 1500, "MEMORY.md": 3000}
_RECENT_MESSAGES = 12
_RECENT_CHARS = 3000


@dataclass(frozen=True)
class ChatLine:
    role: str  # "user" | "assistant"
    text: str


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def recent_lines(thread_message_repo: Any, thread_id: str | None) -> list[ChatLine]:
    """The thread's last few typed messages, oldest first (calls continue that conversation)."""
    if not thread_id:
        return []
    rows, _ = thread_message_repo.page(thread_id, limit=_RECENT_MESSAGES * 3)
    lines: list[ChatLine] = []
    for row in rows:
        if row.role not in {"user", "human", "assistant", "ai"}:
            continue
        try:
            text = visible_text(row.message_json, row.role).strip()
        except (ValueError, AttributeError, TypeError):
            continue
        if text:
            role = "user" if row.role in {"user", "human"} else "assistant"
            lines.append(ChatLine(role, text))
    return lines[-_RECENT_MESSAGES:]


async def read_persona_files(workspace: Any) -> dict[str, str]:
    files: dict[str, str] = {}
    if workspace is None:
        return files
    for name, limit in _LIMITS.items():
        try:
            text = await workspace.aread_text(name) or ""
        except Exception:  # noqa: BLE001 - a missing or unreadable file only leaves it out
            logger.debug("voice call: %s not readable", name, exc_info=True)
            continue
        if text.strip():
            files[name] = _clip(text, limit)
    return files


def build_instructions(
    *,
    bot_name: str,
    locale: str,
    timezone: str,
    persona: dict[str, str],
    recent: list[ChatLine],
    now: datetime | None = None,
) -> str:
    moment = (now or datetime.now(ZoneInfo(timezone))).astimezone(ZoneInfo(timezone))
    parts = [
        tr(
            "voice_call.instructions.rules",
            locale,
            name=bot_name,
            now=moment.strftime("%Y-%m-%d %H:%M"),
            timezone=timezone,
        )
    ]
    for name, key in (
        ("SOUL.md", "voice_call.instructions.soul"),
        ("USER.md", "voice_call.instructions.user"),
        ("MEMORY.md", "voice_call.instructions.memory"),
    ):
        if name in persona:
            parts.append(tr(key, locale) + "\n" + persona[name])
    if recent:
        you = tr("voice_call.instructions.you", locale)
        user = tr("voice_call.instructions.user_label", locale)
        transcript = "\n".join(
            f"{user if line.role == 'user' else you}: {line.text}" for line in recent
        )
        parts.append(
            tr("voice_call.instructions.recent", locale) + "\n" + transcript[-_RECENT_CHARS:]
        )
    return "\n\n".join(parts)


async def call_instructions(
    *,
    workspace: Any,
    thread_message_repo: Any,
    thread_id: str | None,
    bot_name: str,
    locale: str,
    timezone: str,
    extra: list[ChatLine] | None = None,
) -> str:
    """``extra`` is the call so far, when a voice change or a dropped relay starts a new session."""
    persona = await read_persona_files(workspace)
    recent = await asyncio.to_thread(recent_lines, thread_message_repo, thread_id)
    return build_instructions(
        bot_name=bot_name,
        locale=locale,
        timezone=timezone,
        persona=persona,
        recent=recent + list(extra or []),
    )
