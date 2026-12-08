"""After a call: its transcript becomes part of the Bot's chat thread."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from octop.i18n import tr
from octop.infra.errors import OctopError
from octop.infra.history.projection import message_inputs
from octop.infra.voice_call.instructions import ChatLine

logger = logging.getLogger(__name__)


# On the "📞" line: everything a client needs to draw the call as one card.
CARD_KEY = "octop_voice_call"
# On each transcript message: the call it belongs to, so a card-drawing client can hide it.
TURN_KEY = "octop_voice_call_turn"


def call_messages(
    call_id: str,
    lines: list[ChatLine],
    seconds: int,
    locale: str,
    card: dict[str, Any] | None = None,
) -> list[BaseMessage]:
    """A "📞 Call · m:ss" line, then what each side said, as ordinary chat messages.

    Older clients show exactly that; newer ones read the metadata and draw one call card.
    """
    marker = tr("voice_call.history.marker", locale, duration=f"{seconds // 60}:{seconds % 60:02d}")
    turns: list[ChatLine] = []
    for line in lines:
        # VAD splits a sentence at a pause; one turn per speaker reads like a chat.
        if turns and turns[-1].role == line.role:
            turns[-1] = ChatLine(line.role, f"{turns[-1].text}\n{line.text}")
        else:
            turns.append(line)
    summary = {
        **(card or {}),
        "call_id": call_id,
        "seconds": seconds,
        "lines": [{"role": "user" if t.role == "user" else "bot", "text": t.text} for t in turns],
    }
    messages: list[BaseMessage] = [
        AIMessage(content=marker, id=f"call:{call_id}:0", additional_kwargs={CARD_KEY: summary})
    ]
    for index, turn in enumerate(turns, start=1):
        kind = HumanMessage if turn.role == "user" else AIMessage
        messages.append(
            kind(
                content=turn.text,
                id=f"call:{call_id}:{index}",
                additional_kwargs={TURN_KEY: call_id},
            )
        )
    return messages


async def write_call_history(
    *,
    gateway: Any,
    agent_registry: Any,
    thread_message_repo: Any,
    agent_id: str,
    thread_id: str,
    call_id: str,
    lines: list[ChatLine],
    seconds: int,
    locale: str,
    card: dict[str, Any] | None = None,
) -> None:
    """Append the call to the thread, serialized with chat turns of the same session.

    The harness checkpoint gets the messages too, so the Bot remembers the call in later chats.
    """
    messages = call_messages(call_id, lines, seconds, locale, card)
    registry = gateway.thread_registry

    async def write() -> None:
        appended: list[BaseMessage] = messages
        try:
            harness = agent_registry.get_agent(agent_id)
        except OctopError as exc:
            # A stopped Bot can still take a call; keep the transcript in the chat anyway (the
            # Bot's own memory of it needs the agent running, so that part is skipped).
            logger.warning("voice call: Bot not running, transcript kept in chat only: %s", exc)
        else:
            appended = await harness.aappend_messages(thread_id, messages)
        inputs = message_inputs(appended, dedupe_missing_ids=True)
        first_user = next((line.text for line in lines if line.role == "user"), None)

        def save() -> None:
            thread_message_repo.append_if_ready(thread_id, inputs)
            registry.touch_last_active(thread_id)
            registry.set_title_if_null(thread_id, first_user or str(messages[0].content))

        await asyncio.to_thread(save)

    thread = await asyncio.to_thread(registry.get_thread, thread_id)
    session_key = getattr(thread, "session_key", None)
    if session_key and registry.get_session(session_key) is not None:
        await gateway.run_in_session(agent_id, session_key, write)
    else:
        await write()
