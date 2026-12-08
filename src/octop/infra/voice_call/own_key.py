"""A user's own 千问 (DashScope) API key for calls on a local or self-hosted server.

The key is stored encrypted under the user and never leaves the server: clients only see its
last four characters. Calls on it go straight to Alibaba Cloud and are billed there, not in
Lynxce credits. The cloud (bot.lynxce.cn) always calls through Lynxce, so it does not take keys.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from octop.infra.crypto.fernet import decrypt_json, encrypt_json
from octop.infra.desktop import bot_cloud_enabled

if TYPE_CHECKING:
    from octop.infra.db.services import SharedServices

_PURPOSE = "voice_call_own_key"
MAX_KEY_LENGTH = 256
# Where to get a key; shown next to the key field and in the "key required" prompt.
KEY_HELP_URL = "https://bailian.console.aliyun.com/?tab=model#/api-key"


def _store_key(user_id: int) -> str:
    return f"voice_call:own_key:{user_id}"


def allowed() -> bool:
    return not bot_cloud_enabled()


def key_hint(api_key: str) -> str:
    return "****" + api_key[-4:] if len(api_key) > 8 else "****"


def clean(api_key: str) -> str | None:
    """The key as pasted, trimmed; None when it cannot be a key."""
    key = api_key.strip()
    if not key or len(key) > MAX_KEY_LENGTH or any(c.isspace() for c in key):
        return None
    return key


def _load(services: SharedServices, user_id: int) -> str | None:
    blob = services.settings_repo.get(_store_key(user_id))
    if not isinstance(blob, str) or not blob:
        return None
    try:
        data: dict[str, Any] = decrypt_json(services.secret_repo, _PURPOSE, blob.encode("ascii"))
    except Exception:  # noqa: BLE001 - a key sealed under another secret is simply gone
        return None
    key = data.get("api_key")
    return key if isinstance(key, str) and key else None


async def load(services: SharedServices, user_id: int) -> str | None:
    if not allowed():
        return None
    return await asyncio.to_thread(_load, services, user_id)


def _save(services: SharedServices, user_id: int, api_key: str) -> None:
    sealed = encrypt_json(services.secret_repo, _PURPOSE, {"api_key": api_key})
    services.settings_repo.set(_store_key(user_id), sealed.decode("ascii"))


async def save(services: SharedServices, user_id: int, api_key: str) -> None:
    await asyncio.to_thread(_save, services, user_id, api_key)


async def remove(services: SharedServices, user_id: int) -> None:
    await asyncio.to_thread(services.settings_repo.delete, _store_key(user_id))
