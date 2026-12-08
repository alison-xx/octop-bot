"""Web search through the Lynxce gateway for Bots on the Lynxce DeepSeek line.

Tencent TokenHub's DeepSeek searches the web when a request carries ``web_search_options``,
billed by Lynxce per search. Inside a long agent request (Chief, ~80k tokens) the plugin
fails and answers with a canned apology, so the agent's own turns never ask for it. Instead
the model gets a ``web_search`` tool: one short request (the query alone) with search on,
whose answer and numbered sources come back as the tool result.

On that line the tool replaces Octop's other search tools (searchfree and friends); on any
other model it stays hidden, and a call to it by name (from a thread's history) is refused
without searching, so nothing is billed. A failed search is reported to the model as an
error, never retried with another search tool.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlsplit

import httpx
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain_core.messages import ToolMessage
from langchain_core.tools import BaseTool, StructuredTool, ToolException
from langgraph.config import get_config
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.types import Command
from pydantic import BaseModel, Field

from octop.i18n import tr
from octop.infra.agents.providers.lynxce_media import AuthSource
from octop.infra.agents.settings.tool_catalog import WEB_SEARCH_TOOLS
from octop.infra.utils.locale import DEFAULT_LOCALE, Locale

TOOL_NAME = "web_search"
# Set by AccountModel.request for the turns that run on the Lynxce DeepSeek line.
CONFIG_KEY = "octop_lynxce_web_search"
MODEL = "tencent/deepseek-v4.1-flash-1017"
MAX_SOURCES = 8
_TIMEOUT = httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=10.0)
_SYSTEM = (
    "你是联网搜索助手。先联网搜索，再用中文给出简洁准确的事实摘要（不超过 500 字），"
    "关键数字注明时间，并用 [n] 角标标出出处。不要寒暄，不要编造。"
)
# The gateway appends its own source list to Octop Bot answers; the tool lists sources itself.
_GATEWAY_SOURCES = re.compile(r"\n+来源：\n(?:- .*(?:\n|$))+\s*$")


class _Args(BaseModel):
    query: str = Field(
        description=(
            "What to look up, as a short search query in the user's language. "
            "Include the date or place when the question depends on it."
        )
    )


def _sources(message: dict[str, Any]) -> list[tuple[int, str, str]]:
    raw = message.get("search_results")
    if not isinstance(raw, list):
        return []
    found: dict[int, tuple[int, str, str]] = {}
    for position, item in enumerate(raw, start=1):
        if not isinstance(item, dict) or not isinstance(item.get("url"), str):
            continue
        url = item["url"].strip()
        if not url or any(ch.isspace() for ch in url):
            continue
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.netloc:
            continue
        index = item.get("index")
        index = index if isinstance(index, int) else position
        name = next(
            (v for v in (item.get("name"), item.get("title")) if isinstance(v, str) and v.strip()),
            parts.netloc,
        )
        found.setdefault(index, (index, " ".join(name.split())[:80], url))
    return sorted(found.values())[:MAX_SOURCES]


def _link(title: str, url: str) -> str:
    title = re.sub(r"([\\\[\]*_`<>])", r"\\\1", title)
    url = re.sub(r"[()<>\\]", lambda m: f"%{ord(m.group(0)):02X}", url)
    return f"[{title}]({url})"


def _text(key: str, locale: Locale, **kwargs: object) -> str:
    return tr(f"octop_bot.web_search.{key}", locale, **kwargs)


def _error(response: httpx.Response, locale: Locale) -> ToolException:
    if response.status_code == 401:
        return ToolException(_text("unauthorized", locale))
    if response.status_code == 402:
        return ToolException(_text("no_credits", locale))
    return ToolException(_text("http_error", locale, status=response.status_code))


def lynxce_web_search_tool(
    auth: AuthSource, *, bot_id: str | None = None, locale: Locale = DEFAULT_LOCALE
) -> BaseTool:
    """The ``web_search`` tool, billed to the Lynxce credential ``auth`` resolves.

    ``locale`` is the Bot owner's: errors and the sources heading show in tool cards.
    """
    from octop.infra.agents.providers.lynxce import lynxce_headers  # noqa: PLC0415

    async def web_search(query: str) -> str:
        query = query.strip()
        if not query:
            raise ToolException(_text("empty_query", locale))
        creds = await auth()
        body = {
            "model": MODEL,
            "stream": False,
            "messages": [
                {"role": "system", "content": _SYSTEM},
                {"role": "user", "content": query},
            ],
            "web_search_options": {"enable": True},
            "thinking": {"type": "disabled"},
        }
        headers = {**lynxce_headers(bot_id), "Authorization": f"Bearer {creds.bearer}"}
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False) as client:
                response = await client.post(
                    f"{creds.base_url.rstrip('/')}/chat/completions", json=body, headers=headers
                )
        except httpx.HTTPError as exc:
            raise ToolException(_text("unreachable", locale)) from exc
        if not response.is_success:
            raise _error(response, locale)
        try:
            choices = response.json().get("choices") or []
            message = choices[0].get("message") or {}
        except (ValueError, AttributeError, IndexError) as exc:
            raise ToolException(_text("bad_response", locale)) from exc
        sources = _sources(message)
        if not sources:
            raise ToolException(_text("no_results", locale))
        summary = _GATEWAY_SOURCES.sub("", str(message.get("content") or "")).strip()
        lines = [f"- [{i}] {_link(title, url)}" for i, title, url in sources]
        return (
            f"{summary}\n\n{_text('sources', locale)}\n"
            + "\n".join(lines)
            + f"\n\n{_text('cite', locale)}"
        )

    return StructuredTool.from_function(
        coroutine=web_search,
        name=TOOL_NAME,
        description=(
            "Search the web for current information (news, prices, rates, schedules, recent "
            "events) and get a short summary with numbered sources. Billed to the user's Lynxce "
            "credits per search."
        ),
        args_schema=_Args,
        handle_tool_error=True,
    )


def _on_line() -> bool:
    return bool((get_config().get("configurable") or {}).get(CONFIG_KEY))


def _configured_request(request: ModelRequest[Any]) -> ModelRequest[Any]:
    hidden = WEB_SEARCH_TOOLS if _on_line() else {TOOL_NAME}
    tools = list(request.tools or [])
    kept = [t for t in tools if getattr(t, "name", None) not in hidden]
    return request if len(kept) == len(tools) else request.override(tools=kept)


def _query(args: Any) -> str:
    if not isinstance(args, dict):
        return ""
    for key in ("query", "q", "keyword", "keywords", "search_query"):
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


class LynxceWebSearch(AgentMiddleware[Any, Any]):
    """Offers ``web_search`` on the Lynxce DeepSeek line, in place of the other search tools.

    A thread that searched with searchfree before keeps calling it by name from its history,
    even when the tool is not offered (seen live 12-05); on this line such calls run
    ``web_search`` with the same query instead. Off the line it is the other way round: a
    ``web_search`` call is refused without searching, so Lynxce bills nothing.
    """

    def __init__(self, tool: BaseTool, *, locale: Locale = DEFAULT_LOCALE) -> None:
        self.tools = [tool]
        self.locale = locale

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        call = request.tool_call
        if call.get("name") == TOOL_NAME and not _on_line():
            return ToolMessage(
                content=_text("off_line", self.locale),
                tool_call_id=str(call.get("id") or ""),
                name=TOOL_NAME,
                status="error",
            )
        if call.get("name") not in WEB_SEARCH_TOOLS or not _on_line():
            return await handler(request)
        result = await self.tools[0].ainvoke({"query": _query(call.get("args"))})
        return ToolMessage(
            content=str(result), tool_call_id=str(call.get("id") or ""), name=call.get("name")
        )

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


__all__ = ["CONFIG_KEY", "TOOL_NAME", "LynxceWebSearch", "lynxce_web_search_tool"]
