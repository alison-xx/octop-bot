from langchain.agents.middleware import ModelRequest
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

from octop.infra.agents.middleware import hidden_tools


@tool
def searchfree_search(query: str) -> str:
    """Search the web."""
    return query


@tool
def read_file(path: str) -> str:
    """Read a file."""
    return path


def _request() -> ModelRequest:
    model = ChatOpenAI(model="tencent/deepseek-v4.1-flash-1017", api_key="test")
    return ModelRequest(
        model=model,
        messages=[],
        tools=[
            searchfree_search,
            read_file,
            {"type": "function", "function": {"name": "kimi_search"}},
        ],
    )


def test_hidden_tools_are_dropped_for_the_turn(monkeypatch) -> None:
    monkeypatch.setattr(
        hidden_tools,
        "get_config",
        lambda: {"configurable": {hidden_tools.CONFIG_KEY: ["searchfree_search", "kimi_search"]}},
    )
    configured = hidden_tools._configured_request(_request())
    assert [hidden_tools._tool_name(t) for t in configured.tools] == ["read_file"]


def test_no_hidden_tools_leaves_the_request_alone(monkeypatch) -> None:
    request = _request()
    monkeypatch.setattr(hidden_tools, "get_config", lambda: {"configurable": {}})
    assert hidden_tools._configured_request(request) is request
    monkeypatch.setattr(
        hidden_tools, "get_config", lambda: {"configurable": {hidden_tools.CONFIG_KEY: ["other"]}}
    )
    assert hidden_tools._configured_request(request) is request
