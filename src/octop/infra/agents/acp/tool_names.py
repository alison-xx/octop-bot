"""Keep the ACP tool title when a later update omits it.

Cursor sends ``tool_call`` with a title, then ``tool_call_update`` with only a
status. The harness fills a missing title with ``unknown``, and the chat
catalog translates that to "未知工具". Remember the first real title for each
call so the update keeps the original name.

Codex asks to run an MCP tool by call id alone. The approval card then has
nothing to show, so it gets the remembered title and file too.
"""

from __future__ import annotations

from typing import Any

_INSTALLED = False
_TITLES = "_octop_tool_titles"
_INPUTS = "_octop_tool_inputs"
_OWN_SERVER_PREFIX = "octop-"
_PLACEHOLDER = "unknown"


def _raw_tool_name(update: Any) -> str:
    title = getattr(update, "title", None)
    if isinstance(title, str):
        text = title.strip()
        if text and text.lower() != _PLACEHOLDER:
            return text
    raw = getattr(update, "raw_input", None)
    if isinstance(raw, dict):
        for key in ("name", "toolName", "tool_name", "tool"):
            value = raw.get(key)
            if isinstance(value, str):
                text = value.strip()
                if text and text.lower() != _PLACEHOLDER:
                    return text
    return ""


def _describe_permission(client: Any, tool_call: Any) -> Any:
    """Name the tool in a permission request that carries only its call id."""
    payload = client._permission_adapter._tool_call_payload(tool_call)
    call_id = str(payload.get("toolCallId") or "")
    title = getattr(client, _TITLES, {}).get(call_id)
    if not title or str(payload.get("title") or "").strip():
        return tool_call
    payload["title"] = title
    raw = getattr(client, _INPUTS, {}).get(call_id, {})
    if str(raw.get("server") or "").startswith(_OWN_SERVER_PREFIX) and raw.get("tool"):
        # Octop's own tools have a localized name in the catalog.
        payload["title"] = str(raw["tool"])
        arguments = raw.get("arguments")
        path = arguments.get("file_path") if isinstance(arguments, dict) else None
        if path and not payload.get("locations"):
            payload["locations"] = [{"path": path}]
    return payload


def install_acp_tool_titles() -> None:
    """Reuse the first real ACP tool title when a later update has none."""
    global _INSTALLED
    if _INSTALLED:
        return
    from octop_harness.acp.client import ACPHostedClient

    original_event = ACPHostedClient._tool_event_from_state
    original_start = ACPHostedClient.start_prompt
    original_permission = ACPHostedClient.request_permission

    def start_prompt(self: Any, on_message: Any) -> None:
        setattr(self, _TITLES, {})
        setattr(self, _INPUTS, {})
        original_start(self, on_message)

    async def request_permission(
        self: Any, options: list[Any], session_id: str, tool_call: Any, **kwargs: Any
    ) -> Any:
        described = _describe_permission(self, tool_call)
        return await original_permission(self, options, session_id, described, **kwargs)

    def _tool_event_from_state(self: Any, update: Any) -> dict[str, Any] | None:
        event = original_event(self, update)
        if not isinstance(event, dict):
            return event
        call_id = str(event.get("call_id") or "")
        remembered = getattr(self, _TITLES, None)
        if not isinstance(remembered, dict):
            remembered = {}
            setattr(self, _TITLES, remembered)
        raw_input = getattr(update, "raw_input", None)
        inputs = getattr(self, _INPUTS, None)
        if call_id and isinstance(raw_input, dict) and isinstance(inputs, dict):
            inputs[call_id] = raw_input
        raw = _raw_tool_name(update)
        current = str(event.get("name") or "")
        if raw:
            chosen = raw
        elif current and current.lower() != _PLACEHOLDER:
            chosen = current
        elif call_id and isinstance(remembered.get(call_id), str):
            chosen = str(remembered[call_id])
        else:
            chosen = current
        if call_id and chosen and chosen.lower() != _PLACEHOLDER:
            remembered[call_id] = chosen
            event["name"] = chosen
            event["title"] = chosen
            event["detail"] = chosen
        return event

    ACPHostedClient.start_prompt = start_prompt  # type: ignore[method-assign]
    ACPHostedClient.request_permission = request_permission  # type: ignore[method-assign]
    ACPHostedClient._tool_event_from_state = _tool_event_from_state  # type: ignore[method-assign]
    _INSTALLED = True


__all__ = ["install_acp_tool_titles"]
