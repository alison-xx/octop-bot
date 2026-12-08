"""Give the model one more call when it announces a step and stops.

Fast chat models with thinking off (TokenHub ``tencent/auto``) sometimes answer a
request with one short line such as "先看下现有专家，避免重复建。" and finish
with no tool call, so the turn ends before the step it announced. When a reply
looks like that, this middleware calls the model once more with a short note
that only that call sees. The note never enters the conversation. The two
replies are saved as one message (the announcement followed by the second
reply), which matches the text the user already saw stream in.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.messages.ai import add_usage

MAX_CHARS = 60

NUDGE = (
    "Your last message announced a next step but made no tool call, so the turn would "
    "end here and the user would be left waiting. If that step needs a tool, call it "
    "now without repeating the announcement. If you can finish without a tool, give "
    "the complete answer now, without repeating your last message."
)

_ZH_ACK = r"(?:好的?|好嘞|收到|明白|行|没问题|可以)[，,。!！\s]*"
_ZH_VERB = (
    r"(?:看|查|确认|检查|了解|翻|找|搜|读|列|盘点|梳理|整理|建|创建|组建|搭|生成|开始|"
    r"处理|执行|调用|获取|拉|打开|对比|核对|分析|准备)"
)
_ZH = re.compile(
    rf"^(?:{_ZH_ACK})?(?:(?:我|那我)(?:这就|马上|现在|立刻|先|来|去|再)"
    rf"|让我|先|这就|马上|立刻|接下来|下面)(?:来|去)?(?:帮你|给你|为你)?{_ZH_VERB}"
    r"|^(?:请)?稍等"
)
# "Let me know …", "I'll be here …", "Looking forward …" and "Checking in later …" are
# closings, so an English announcement needs an action verb right after its opener.
_EN_VERB = (
    r"(?:check|look|search|find|read|list|create|build|set up|start|open|run|fetch|pull"
    r"|review|compare|analy[sz]e|prepare|verify|see|try|take a look|dig|gather|draft|write"
    r"|generate|query|scan|browse|investigate|research|confirm|figure out)"
)
_EN = re.compile(
    r"^(?:(?:ok(?:ay)?|sure|got it|alright)[,.!\s]+)?(?:first,?\s+)?"
    r"(?:(?:let me|i'll|i will|i'm going to|i am going to)"
    r"(?:\s+(?:first|now|quickly|just|go ahead and|go and))?\s+" + _EN_VERB + r"\b"
    r"|(?:one moment|give me a (?:moment|second))\b"
    r"|(?:checking|searching|looking (?:into|up|at|for)|pulling up)\b(?!\s+(?:in|back)\b))",
    re.IGNORECASE,
)
# Done or asking: the reply is a real ending.
_DONE = re.compile(
    r"已经|已(?:完成|创建|建好|生成|发送|处理)|完成了|好了|done|finished|[?？]", re.IGNORECASE
)


def _text(message: AIMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(
        str(block.get("text") or "")
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    )


def announces_step(message: AIMessage) -> bool:
    """A short reply with no tool call that only says what it is about to do."""
    if message.tool_calls or message.invalid_tool_calls:
        return False
    finish = (message.response_metadata or {}).get("finish_reason")
    if finish not in (None, "stop"):
        return False
    text = _text(message).strip()
    if not text or len(text) > MAX_CHARS or "\n" in text or _DONE.search(text):
        return False
    return bool(_ZH.search(text) or _EN.search(text))


def _last_ai(response: ModelResponse[Any]) -> AIMessage | None:
    result = response.result
    if len(result) != 1 or not isinstance(result[0], AIMessage):
        return None
    return result[0]


def _follow_up(request: ModelRequest[Any], announced: AIMessage) -> ModelRequest[Any]:
    return request.override(
        messages=[*request.messages, announced, HumanMessage(content=NUDGE)],
    )


def _joined(
    announced: AIMessage, response: ModelResponse[Any], original: ModelResponse[Any]
) -> ModelResponse[Any]:
    second = _last_ai(response)
    if second is None:
        return original
    first_text = _text(announced).strip()
    second_text = _text(second).strip()
    content: Any
    if isinstance(second.content, str):
        content = f"{first_text}\n\n{second_text}" if second_text else first_text
    else:
        content = [{"type": "text", "text": first_text}, *second.content]
    usage = (
        add_usage(announced.usage_metadata, second.usage_metadata)
        if announced.usage_metadata and second.usage_metadata
        else second.usage_metadata
    )
    merged = second.model_copy(update={"content": content, "usage_metadata": usage})
    return ModelResponse(result=[merged], structured_response=response.structured_response)


class AnnouncedStepMiddleware(AgentMiddleware[Any, Any]):
    """One extra model call after a reply that announces a step and stops."""

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any]:
        response = handler(request)
        announced = _last_ai(response)
        if announced is None or not announces_step(announced):
            return response
        return _joined(announced, handler(_follow_up(request, announced)), response)

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        response = await handler(request)
        announced = _last_ai(response)
        if announced is None or not announces_step(announced):
            return response
        return _joined(announced, await handler(_follow_up(request, announced)), response)


__all__ = ["NUDGE", "AnnouncedStepMiddleware", "announces_step"]
