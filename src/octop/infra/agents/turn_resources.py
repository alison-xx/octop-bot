"""Knowledge bases and connectors for one expert turn.

Chat, cron, and team dispatch all resolve a turn through here so the
selection rules stay in one place.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResolvedTurnMcp:
    """Viewer names were requested; harness names are what the model sees."""

    requested: list[str]
    harness: list[str]
    shown: list[str]
    failed: list[str]


def attach_turn_knowledge(
    request: dict[str, Any],
    *,
    knowledge_repo: Any,
    user_id: int,
    is_admin: bool,
    explicit_ids: list[str] | None,
    extra_ids: list[str] | None,
    locale: str,
    repos: Any = None,
) -> list[str]:
    """Stamp this turn's visible knowledge bases onto ``request``.

    With *repos* on an enterprise instance, the company's ``default`` and ``required``
    knowledge-base rules for this member join the selection too.
    """
    from octop.infra.desktop import bot_enterprise_enabled
    from octop.infra.knowledge.default_open import stamp_turn_knowledge_config

    bases = knowledge_repo.list_all() if is_admin else knowledge_repo.list_visible(user_id)
    if not isinstance(bases, list):
        return []
    if not is_admin:
        from octop.infra.enterprise.knowledge import with_granted

        bases = with_granted(repos, user_id, bases)
    company: tuple[list[str], list[str]] = ([], [])
    if repos is not None and bot_enterprise_enabled():
        from octop.infra.enterprise.knowledge import opened_for

        company = opened_for(repos, user_id)
    return stamp_turn_knowledge_config(
        request,
        visible_bases=bases,
        explicit_ids=explicit_ids,
        owner_user_id=user_id,
        extra_ids=extra_ids,
        company_default_ids=company[0],
        company_required_ids=company[1],
        is_admin=is_admin,
        locale=locale,
    )


async def resolve_turn_mcp(
    agent_manager: Any,
    *,
    agent_id: str,
    user_id: int,
    explicit: list[str] | None,
    apply_defaults: bool | None = None,
    owner_turn: bool = False,
) -> ResolvedTurnMcp | None:
    """Merge expert picks with default-open connectors and load their tools.

    On Octop Bot editions the Bot's own connectors join the turn as well when
    ``owner_turn`` is set: the Bot's owner wrote it themselves (their own app,
    dashboard or CLI). IM channels, group guests and team dispatch resolve
    ``user_id`` to the owner too, so they must not pass it. Connectors switched
    off for the agent never join (see ``bot_turn_mcp_servers``).

    ``failed`` lists servers that did not load. Callers that abort on any
    failure ignore ``harness`` when it is non-empty. Team dispatch keeps the
    names that loaded.
    """
    from octop.infra.agents.teams.service import is_team_agent

    row = agent_manager.get_row(agent_id)
    if is_team_agent(row):
        return None
    owner_raw = getattr(row, "user_id", None) if row is not None else None
    owner_id = owner_raw if isinstance(owner_raw, int) else None
    extra_defaults = agent_manager.default_mcp_servers(agent_id)
    merged = agent_manager.merge_turn_mcp_servers(
        user_id,
        explicit,
        apply_defaults=apply_defaults,
        extra_defaults=extra_defaults,
        agent_owner_id=owner_id,
    )
    picked = [str(name) for name in merged or [] if str(name).strip()]
    # "Which Bots can use it": a connector switched off for this agent never
    # joins its turn, whether it was picked, default-open or an expert default.
    off = agent_manager.mcp_servers_off_for_agent(agent_id, user_id)
    if off:
        dropped = [name for name in picked if name in off]
        if dropped:
            logger.info("turn MCP agent=%s: off for this agent %s", agent_id, dropped)
        picked = [name for name in picked if name not in off]
    # Octop Bot: on the owner's own turns every connector this Bot may use comes
    # along, picked or not. Picks are kept as well (union), so choosing one never
    # hides the others. Anyone else talking to the Bot never gets them implicitly.
    implicit = (
        [
            name
            for name in agent_manager.bot_turn_mcp_servers(agent_id, user_id)
            if name not in picked
        ]
        if owner_turn
        else []
    )
    if not picked and not implicit:
        return None
    harness = list(picked)
    shown = list(picked)
    if picked and owner_id is not None and owner_id != user_id:
        harness = list(agent_manager.align_mcp_names_to_harness(owner_id, user_id, picked))
        shown = list(agent_manager.mcp_names_for_chips(owner_id, user_id, picked, harness))
    requested = picked + implicit
    harness = harness + implicit
    from octop.infra.agents.managed import is_managed_agent

    # Managed experts receive these servers on the ACP session. Loading the
    # same tools into the in-process graph is not how that turn runs.
    if is_managed_agent(row):
        return ResolvedTurnMcp(
            requested=requested,
            harness=harness,
            shown=shown,
            failed=[],
        )
    failed = await agent_manager.prepare_chat_mcp(
        agent_id,
        requested,
        connector_user_id=user_id,
    )
    missing = [str(name) for name in failed] if isinstance(failed, list) else list(requested)
    # A connector that came along on its own must not fail the turn: leave it out.
    skipped = [name for name in implicit if name in missing]
    if skipped:
        logger.warning("turn MCP agent=%s: Bot connectors not loaded %s", agent_id, skipped)
        requested = [name for name in requested if name not in skipped]
        harness = [name for name in harness if name not in skipped]
        missing = [name for name in missing if name not in skipped]
        if not requested:
            return None
    return ResolvedTurnMcp(
        requested=requested,
        harness=harness,
        shown=shown,
        failed=missing,
    )


def harness_names_for_ready(
    agent_manager: Any,
    resolved: ResolvedTurnMcp,
    *,
    owner_id: int | None,
    user_id: int,
) -> list[str]:
    """Harness names for the servers that actually loaded."""
    failed = set(resolved.failed)
    ready = [name for name in resolved.requested if name not in failed]
    if not ready:
        return []
    if len(ready) == len(resolved.requested):
        return list(resolved.harness)
    if owner_id is not None and owner_id != user_id:
        aligned = agent_manager.align_mcp_names_to_harness(owner_id, user_id, ready)
        if isinstance(aligned, list):
            return [str(name) for name in aligned if str(name).strip()]
    return ready
