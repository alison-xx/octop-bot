"""The Lynxce ``web_search`` tool and the middleware that offers it on the DeepSeek line."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from octop.infra.agents.providers import lynxce_search
from octop.infra.agents.providers.lynxce_media import LynxceMediaAuth

RESULTS = [
    {"index": 1, "url": "https://example.com/gold", "name": "金价 [快讯]", "snippet": "…"},
    {"index": 2, "url": "javascript:alert(1)", "name": "坏链接"},
    {"index": 3, "url": "https://example.com/a b", "name": "带空格"},
    {"index": 4, "url": "https://news.example.cn/x(1)", "name": ""},
]


def _client(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[httpx.Request]:
    seen: list[httpx.Request] = []
    real = httpx.AsyncClient

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(
        lynxce_search.httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(record), **kw),
    )
    return seen


async def _auth() -> LynxceMediaAuth:
    return LynxceMediaAuth("https://api.lynxce.cn/api/v1", "sk-test")


async def test_search_sends_a_short_request_and_lists_safe_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    content = "今天金价 3640 美元[1]。\n\n来源：\n- [1] [金价](https://example.com/gold)"
    seen = _client(
        monkeypatch,
        lambda _r: httpx.Response(
            200,
            json={"choices": [{"message": {"content": content, "search_results": RESULTS}}]},
        ),
    )
    tool = lynxce_search.lynxce_web_search_tool(_auth, bot_id="B1")
    out = await tool.ainvoke({"query": "现货黄金 今日价格"})

    request = seen[0]
    assert str(request.url) == "https://api.lynxce.cn/api/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer sk-test"
    assert request.headers["X-Lynxce-App"] == "octopbot"
    body = json.loads(request.content)
    assert body["web_search_options"] == {"enable": True}
    assert body["model"] == lynxce_search.MODEL
    assert body["stream"] is False
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert body["messages"][1]["content"] == "现货黄金 今日价格"

    assert out.startswith("今天金价 3640 美元[1]。\n\n来源：\n")
    assert out.count("来源：") == 2  # the gateway's list is replaced; the reminder names it once
    assert "- [1] [金价 \\[快讯\\]](https://example.com/gold)" in out
    assert "- [4] [news.example.cn](https://news.example.cn/x%281%29)" in out
    assert "javascript" not in out and "a b" not in out


@pytest.mark.parametrize(
    ("status", "words"),
    [(401, "登录已失效"), (402, "积分不足"), (500, "HTTP 500")],
)
async def test_gateway_errors_are_reported(
    monkeypatch: pytest.MonkeyPatch, status: int, words: str
) -> None:
    _client(monkeypatch, lambda _r: httpx.Response(status, json={}))
    out = await lynxce_search.lynxce_web_search_tool(_auth).ainvoke({"query": "q"})
    assert out.startswith("联网搜索失败") and words in out


async def test_no_results_is_an_error_not_an_empty_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    _client(
        monkeypatch,
        lambda _r: httpx.Response(200, json={"choices": [{"message": {"content": "不知道"}}]}),
    )
    out = await lynxce_search.lynxce_web_search_tool(_auth).ainvoke({"query": "q"})
    assert "没有找到相关网页" in out


@pytest.mark.parametrize(
    ("on_line", "kept"),
    [(True, ["read_file", "web_search"]), (False, ["read_file", "searchfree_search"])],
)
def test_middleware_swaps_search_tools_by_line(
    monkeypatch: pytest.MonkeyPatch, on_line: bool, kept: list[str]
) -> None:
    configurable = {lynxce_search.CONFIG_KEY: True} if on_line else {}
    monkeypatch.setattr(lynxce_search, "get_config", lambda: {"configurable": configurable})
    tools = [SimpleNamespace(name=n) for n in ("read_file", "searchfree_search", "web_search")]

    class Request:
        def __init__(self, tools: list[Any]) -> None:
            self.tools = tools

        def override(self, *, tools: list[Any]) -> Request:
            return Request(tools)

    out = lynxce_search._configured_request(Request(tools))  # type: ignore[arg-type]
    assert [t.name for t in out.tools] == kept
