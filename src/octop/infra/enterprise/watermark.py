"""The company watermark over the chat area (``docs/octop-bot-enterprise.md`` §7.8).

On an enterprise instance that turned it on, web and desktop clients draw the member's name and
account with the current time over the chat area. The switch is the company-wide policy
``data.watermark`` and is read only here.
"""

from __future__ import annotations

from octop.infra.db.services import RepoBundle
from octop.infra.enterprise import policies

_MAX_LABEL = 60


def watermark_enabled(repos: RepoBundle) -> bool:
    return bool(policies.company_value(repos, policies.DATA_WATERMARK))


def set_watermark(repos: RepoBundle, on: bool, *, by: int | None = None) -> None:
    policies.set_company_value(repos, policies.DATA_WATERMARK, on, by=by)


def watermark_label(username: str, display_name: str | None) -> str:
    """「姓名 · 账号」, or just the account when there is no other name."""
    name = (display_name or "").strip()
    label = f"{name} · {username}" if name and name != username else username
    return label[:_MAX_LABEL]
