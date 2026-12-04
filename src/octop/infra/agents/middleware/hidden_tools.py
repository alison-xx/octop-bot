"""Hide named tools from the model for one turn."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langgraph.config import get_config

CONFIG_KEY = "octop_hidden_tools"


def _tool_name(tool: Any) -> str:
    if isinstance(tool, dict):
        fn = tool.get("function")
        if isinstance(fn, dict) and fn.get("name"):
            return str(fn["name"])
        return str(tool.get("name") or "")
    return str(getattr(tool, "name", "") or "")


def _configured_request(request: ModelRequest[Any]) -> ModelRequest[Any]:
    hidden = (get_config().get("configurable") or {}).get(CONFIG_KEY)
    if not hidden:
        return request
    names = set(hidden)
    tools = list(request.tools or [])
    kept = [tool for tool in tools if _tool_name(tool) not in names]
    if len(kept) == len(tools):
        return request
    return request.override(tools=kept)


class HiddenToolsMiddleware(AgentMiddleware[Any, Any]):
    """Drop the tools named in ``configurable[CONFIG_KEY]`` from each model call."""

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any]:
        return handler(_configured_request(request))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        return await handler(_configured_request(request))


__all__ = ["CONFIG_KEY", "HiddenToolsMiddleware"]
