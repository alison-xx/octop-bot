"""Octop Bot workspace. Agent and conversation identity stay with the platform."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from octop.i18n import tr
from octop.infra.agents.bot_appearance import (
    appearance_prefix,
    bot_appearance,
    has_chosen_character,
)
from octop.infra.agents.error_display import visible_agent_error
from octop.infra.agents.experts.avatar import display_agent_icon_url
from octop.infra.agents.managed import MANAGED_KIND
from octop.infra.agents.settings.profile import parse_config_json
from octop.infra.db.repos.agents import SHADOW
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.locale import resolve_user_locale
from octop.infra.utils.ulid import new_short_id

if TYPE_CHECKING:
    from octop.infra.agents.manager import AgentManager
    from octop.infra.db.repos.agents import AgentRow
    from octop.infra.db.repos.settings import SettingsRepo
    from octop.infra.db.services import RepoBundle, SharedServices


def chief_key(user_id: int) -> str:
    return f"octop_bot:chief:{user_id}"


def is_private_bot(row: AgentRow | None) -> bool:
    raw = getattr(row, "config_json", None)
    settings = parse_config_json(raw if isinstance(raw, str) else None).get("octop_bot")
    return isinstance(settings, dict) and settings.get("private") is True


def can_join_bot_group(row: AgentRow) -> bool:
    return row.kind in {"expert", "managed"} and not row.is_shared and not is_private_bot(row)


def assert_removable_bot(repos: RepoBundle, row: AgentRow) -> None:
    if row.user_id is None or row.kind == "team":
        return
    if repos.settings_repo.get(chief_key(row.user_id)) == row.agent_id:
        raise OctopError.localized(ErrorCode.FORBIDDEN)
    from octop.infra.bot_groups.service import Group

    for record in repos.bot_group_repo.list_visible(row.user_id):
        group = Group.from_record(record)
        if row.agent_id in group.member_ids:
            raise OctopError(
                ErrorCode.TEAM_MEMBER_INVALID,
                "remove bot from group first",
                status=409,
                details={"group_id": group.group_id},
            )


def require_own_bot(services: SharedServices, user_id: int, agent_id: str) -> AgentRow:
    """My own Bot (not a team, nor a desktop Bot's hidden shadow), or 404 so other people's
    Bots stay invisible."""
    row = services.agent_repo.get(agent_id)
    if row is None or row.user_id != user_id or row.kind in {"team", SHADOW}:
        raise OctopError.localized(ErrorCode.AGENT_NOT_FOUND)
    return row


def _runner_look(
    row: AgentRow, chief_id: str, settings: SettingsRepo, cached: dict[str, str] | None
) -> str | None:
    """The external agent whose logo stands in until the owner picks a look."""
    if row.kind != MANAGED_KIND or has_chosen_character(settings, row, chief_id, cached):
        return None
    runner = parse_config_json(row.config_json).get("managed_runner")
    return runner if isinstance(runner, str) and runner else None


def bot_card(
    row: AgentRow,
    chief_id: str,
    settings: SettingsRepo,
    cached: dict[str, str] | None = None,
    *,
    locale: str = "en",
    is_admin: bool = False,
    desktop_connected: bool = False,
) -> dict[str, Any]:
    from octop.infra.cloud.computers.remote import configured_target
    from octop.infra.desktop import bot_cloud_enabled

    computer = configured_target(row) if desktop_connected and not row.is_shared else "local"
    avatar = bot_appearance(settings, row, chief_id, cached)
    return {
        "agent_id": row.agent_id,
        "computer": "cloud" if bot_cloud_enabled() else computer,
        "name": row.name,
        "description": row.description,
        "avatar": avatar.model_dump(),
        "color": row.color,
        "icon_name": row.icon_name,
        "icon_url": display_agent_icon_url(
            agent_id=row.agent_id, stored=row.icon_url, updated_at=row.updated_at
        )
        if avatar.source == "photo"
        else None,
        "kind": row.kind,
        "runner": _runner_look(row, chief_id, settings, cached)
        if avatar.source == "character"
        else None,
        "is_main": row.agent_id == chief_id,
        "is_private": is_private_bot(row),
        "can_join_group": can_join_bot_group(row),
        "enabled": bool(row.enabled),
        "default_model": row.default_model,
        "state": row.last_state or "unknown",
        "preparing": row.last_state == "starting",
        "last_error": visible_agent_error(
            row.agent_id, row.last_error, is_admin=is_admin, locale=locale
        )
        or None,
    }


def list_bot_cards(
    services: SharedServices, owner: int, chief_id: str, *, include_private: bool = True
) -> list[dict[str, Any]]:
    from octop.infra.auth.lynxce_cloud import has_session
    from octop.infra.desktop import bot_desktop_enabled

    connected = bot_desktop_enabled() and has_session(services, owner)
    cached = services.settings_repo.with_prefix(appearance_prefix(owner))
    locale = resolve_user_locale(user_repo=services.user_repo, user_id=owner)
    owner_row = services.user_repo.get(owner)
    is_admin = owner_row is not None and owner_row.role == "admin"
    return [
        bot_card(
            row,
            chief_id,
            services.settings_repo,
            cached,
            locale=locale,
            is_admin=is_admin,
            desktop_connected=connected,
        )
        for row in services.agent_repo.list_by_user(owner)
        if row.kind != "team" and (include_private or not is_private_bot(row))
    ]


def bot_activity(services: SharedServices, owner: int) -> list[dict[str, Any]]:
    """Unread pushes and latest own-chat activity for every bot in the workspace."""
    ids = [row.agent_id for row in services.agent_repo.list_by_user(owner) if row.kind != "team"]
    unread = services.session_repo.unread_totals_by_agent(owner, ids)
    # A group reply is announced by its group; counting it here would notify twice.
    active = services.thread_repo.latest_activity_by_agent(owner, ids, include_bot_groups=False)
    return [
        {"agent_id": i, "unread_count": unread.get(i, 0), "last_active": active.get(i)} for i in ids
    ]


async def ensure_chief(services: SharedServices, registry: AgentManager, user_id: int) -> str:
    from octop.infra.agents.manager import AgentCreateSpec

    key = chief_key(user_id)
    chief_id = await asyncio.to_thread(services.settings_repo.get, key)
    if not chief_id:
        chief_id = await asyncio.to_thread(
            services.settings_repo.get_or_insert, key, new_short_id(16)
        )
    existing = await asyncio.to_thread(services.agent_repo.get, chief_id)
    if existing is None:
        rows = await asyncio.to_thread(services.agent_repo.list_by_user, user_id)
        names = {row.name for row in rows}
        name = "Chief"
        index = 1
        while name in names:
            index += 1
            name = f"Chief ({index})"
        locale = resolve_user_locale(user_repo=services.user_repo, user_id=user_id)
        from octop.infra.enterprise.policies import company_action  # noqa: PLC0415

        try:
            # The Chief is the server's own Bot for every member, never one they make.
            with company_action():
                existing = await registry.create(
                    AgentCreateSpec(
                        name=name,
                        agent_id=chief_id,
                        user_id=user_id,
                        icon_name="compass",
                        description=tr("octop_bot.chief_description", locale),
                        system_prompt=tr("octop_bot.chief_prompt", locale),
                        welcome_message=tr("octop_bot.chief_welcome", locale),
                    ),
                    defer_bootstrap=True,
                )
        except OctopError as exc:
            if exc.code not in {ErrorCode.AGENT_ID_TAKEN, ErrorCode.AGENT_NAME_TAKEN}:
                raise
            existing = await asyncio.to_thread(services.agent_repo.get, chief_id)
            if existing is None:
                raise
    if existing.user_id != user_id or existing.kind != "expert":
        raise OctopError(ErrorCode.FORBIDDEN, "invalid chief identity")
    return chief_id
