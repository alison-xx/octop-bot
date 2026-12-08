"""A reply that only announces a step gets one more model call."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage

from octop.infra.agents.middleware.announced_step import (
    NUDGE,
    AnnouncedStepMiddleware,
    announces_step,
)


def _ai(text: str, *, tools: bool = False, finish: str = "stop", tokens: int = 0) -> AIMessage:
    calls = [{"name": "list_experts", "args": {}, "id": "c1", "type": "tool_call"}] if tools else []
    usage = (
        {"input_tokens": tokens, "output_tokens": 1, "total_tokens": tokens + 1} if tokens else None
    )
    return AIMessage(
        content=text,
        tool_calls=calls,
        response_metadata={"finish_reason": finish},
        usage_metadata=usage,
    )


@pytest.mark.parametrize(
    "text",
    [
        "先看下现有专家，避免重复建。",
        "好的，我先查一下你的日程。",
        "让我看看现有的团队。",
        "我这就帮你创建。",
        "稍等，我确认一下。",
        "先看下已有专家。",
        "Let me check the existing experts first.",
        "Sure, I'll look that up.",
        "Looking into it now.",
        "One moment, checking your calendar.",
        "First, let me list the files.",
    ],
)
def test_announcements(text: str) -> None:
    assert announces_step(_ai(text))


@pytest.mark.parametrize(
    "message",
    [
        _ai("先看下现有专家。", tools=True),
        _ai("先看下现有专家。", finish="length"),
        _ai("现在是下午三点。"),
        _ai("团队已经建好了，共 3 位专家。"),
        _ai("先看下现有专家，还是直接新建？"),
        _ai("谢谢，有需要随时找我。"),
        _ai("先说结论：" + "这个方案可行。" * 20),
        _ai("I checked it and everything works."),
        _ai(""),
        # Ordinary English closings.
        _ai("Let me know if you need anything else."),
        _ai("I'll be here if you need more help."),
        _ai("Looking forward to it."),
        _ai("Checking in later works too."),
        _ai("I'll get back to you."),
    ],
)
def test_real_endings(message: AIMessage) -> None:
    assert not announces_step(message)


def _request() -> ModelRequest[Any]:
    return ModelRequest(
        model=None,  # type: ignore[arg-type]
        messages=[HumanMessage(content="帮我组建一个育儿奶爸团队")],
        tools=[],
    )


def test_follow_up_call_continues_and_joins_the_reply() -> None:
    seen: list[ModelRequest[Any]] = []
    replies = [_ai("先看下现有专家，避免重复建。", tokens=100), _ai("", tools=True, tokens=120)]

    def handler(request: ModelRequest[Any]) -> ModelResponse[Any]:
        seen.append(request)
        return ModelResponse(result=[replies[len(seen) - 1]])

    response = AnnouncedStepMiddleware().wrap_model_call(_request(), handler)

    assert len(seen) == 2
    nudge = seen[1].messages[-1]
    assert isinstance(nudge, HumanMessage) and nudge.content == NUDGE
    assert seen[1].messages[-2].content == "先看下现有专家，避免重复建。"
    assert len(seen[0].messages) == 1  # the original request is untouched
    (merged,) = response.result
    assert isinstance(merged, AIMessage)
    assert merged.content == "先看下现有专家，避免重复建。"
    assert merged.tool_calls[0]["name"] == "list_experts"
    assert merged.usage_metadata is not None
    assert merged.usage_metadata["input_tokens"] == 220


def test_follow_up_text_is_appended() -> None:
    replies = iter([_ai("我先查一下。"), _ai("查不到相关记录，需要你提供订单号。")])

    async def handler(request: ModelRequest[Any]) -> ModelResponse[Any]:
        return ModelResponse(result=[next(replies)])

    response = asyncio.run(AnnouncedStepMiddleware().awrap_model_call(_request(), handler))

    assert response.result[0].content == "我先查一下。\n\n查不到相关记录，需要你提供订单号。"


def test_real_answer_is_one_call() -> None:
    calls = 0

    def handler(request: ModelRequest[Any]) -> ModelResponse[Any]:
        nonlocal calls
        calls += 1
        return ModelResponse(result=[_ai("团队已经建好了。")])

    response = AnnouncedStepMiddleware().wrap_model_call(_request(), handler)

    assert calls == 1
    assert response.result[0].content == "团队已经建好了。"
