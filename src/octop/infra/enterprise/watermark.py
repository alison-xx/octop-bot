"""The company watermark over the chat area (``docs/octop-bot-enterprise.md`` §7.8).

On an enterprise instance that turned it on, web and desktop clients draw the member's name and
account with the current time over the chat area. The switch is read only here: the policy
engine (E2a) moves it to ``data.watermark``.
"""

from __future__ import annotations

from octop.infra.db.services import RepoBundle
from octop.infra.desktop import bot_enterprise_enabled

SETTING_KEY = "enterprise.watermark"
_MAX_LABEL = 60


def watermark_enabled(repos: RepoBundle) -> bool:
    if not bot_enterprise_enabled():
        return False
    return repos.settings_repo.get(SETTING_KEY) == "1"


def set_watermark(repos: RepoBundle, on: bool) -> None:
    repos.settings_repo.set(SETTING_KEY, "1" if on else "0")


def watermark_label(username: str, display_name: str | None) -> str:
    """「姓名 · 账号」, or just the account when there is no other name."""
    name = (display_name or "").strip()
    label = f"{name} · {username}" if name and name != username else username
    return label[:_MAX_LABEL]
