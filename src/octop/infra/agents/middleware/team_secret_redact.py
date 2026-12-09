"""Mask team secret values in tool results (``octop.infra.enterprise.team_secrets``).

A Bot's shell inherits the company's team secrets; a script that prints one would otherwise
hand it to the model, the chat and the history. This middleware is the outermost tool
wrapper, so what it returns is what every later reader sees. It does nothing when no team
secret is set. A transformed value (base64, split across lines) is not caught.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command

from octop.infra.enterprise.team_secrets import has_values, mask


def _mask_content(content: Any) -> Any:
    if isinstance(content, str):
        return mask(content)
    if isinstance(content, list):
        out: list[Any] = []
        for block in content:
            if isinstance(block, str):
                out.append(mask(block))
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                out.append({**block, "text": mask(block["text"])})
            else:
                out.append(block)
        return out
    return content


def _mask_message(message: Any) -> Any:
    if isinstance(message, ToolMessage):
        masked = _mask_content(message.content)
        if masked != message.content:
            return message.model_copy(update={"content": masked})
    return message


def redact_result(result: ToolMessage | Command[Any]) -> ToolMessage | Command[Any]:
    if not has_values():
        return result
    if isinstance(result, ToolMessage):
        masked = _mask_message(result)
        assert isinstance(masked, ToolMessage)
        return masked
    update = getattr(result, "update", None)
    if isinstance(update, dict) and isinstance(update.get("messages"), list):
        messages = [_mask_message(m) for m in update["messages"]]
        return Command(
            graph=result.graph,
            update={**update, "messages": messages},
            resume=result.resume,
            goto=result.goto,
        )
    return result


class TeamSecretRedactMiddleware(AgentMiddleware[Any, Any]):
    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        return redact_result(handler(request))

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        return redact_result(await handler(request))
