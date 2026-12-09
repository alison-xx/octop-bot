"""Offboarding handover on an enterprise instance (``docs/octop-bot-enterprise.md`` §5.4, §13.11).

Decided by the user on 2026-12-09: when a member leaves, the recipient gets their Bots
(persona, skills, files), knowledge bases and scheduled tasks; their chats do not move.

A Bot's chats are not only its threads: its memory store keeps raw turns, its ``.octop``
folder keeps checkpoints, file checkpoints and run outputs hang off the Bot. So the recipient
gets a **new Bot** built from the leaver's, with only the files in :func:`handed_over` copied.
The leaver's own Bots, chats and memory stay under their disabled account (the archive), and
:func:`purge_due` deletes that account once ``ARCHIVE_DAYS`` have passed, unless the member
came back first.

Also: the leaver's IM channels are disconnected, their personal connectors (and the OAuth
tokens in them) deleted, company connectors they maintained go to the recipient, and every
session and API token is revoked.
"""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from octop.infra.agents.bot_workspace import chief_key
from octop.infra.agents.builtin_skills import is_octop_builtin_skills_path
from octop.infra.agents.settings.profile import parse_id_list_json
from octop.infra.enterprise.directory import ACTIVE, LEFT
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.audit_categories import MEMBERS
from octop.infra.utils.ulid import new_cron_id, new_ulid

if TYPE_CHECKING:
    from octop.infra.agents.manager import AgentManager
    from octop.infra.cron.manager import CronManager
    from octop.infra.db.repos.agents import AgentRow
    from octop.infra.db.repos.org_handovers import OrgHandoverRow
    from octop.infra.db.services import SharedServices
    from octop.infra.gateway.gateway import Gateway
    from octop.infra.users.manager import UserManager

logger = logging.getLogger(__name__)

ARCHIVE_DAYS = 90
_DAY = 86_400

# Folders that hold a Bot's conversations or what it took from them: attachments, generated
# media, daily memory notes, session data. Anything under a dot folder is skipped as well.
_SKIP_DIRS = frozenset(
    {
        "inbound",
        "outbound",
        "uploads",
        "media",
        "generated",
        "daily",
        "memory",
        "sessions",
        "logs",
        "__pycache__",
    }
)
# MEMORY.md and USER.md are what the Bot learned about the leaver.
_SKIP_FILES = frozenset({"MEMORY.md", "USER.md", ".env", "credentials.json"})
# Inside ``.octop`` only the Bot's own skills, sub-agents and avatar are its make-up.
_OCTOP_KEEP = ("skills", "agents")


def handed_over(path: str) -> bool:
    """Whether a workspace file goes to the recipient's copy of the Bot."""
    rel = path.replace("\\", "/").lstrip("/")
    parts = PurePosixPath(rel).parts
    if not parts or rel == "." or is_octop_builtin_skills_path(rel):
        return False
    name = parts[-1]
    if name in _SKIP_FILES or name.startswith("memory.sqlite"):
        return False
    if parts[0] == ".octop":
        if len(parts) == 2:
            return name.startswith("avatar.")
        parts = parts[1:]
        if parts[0] not in _OCTOP_KEEP:
            return False
    return not any(part.startswith(".") or part in _SKIP_DIRS for part in parts)


@dataclass(frozen=True)
class Leaver:
    user_id: int
    username: str
    display_name: str | None
    department_id: str | None
    bots: int
    knowledge_bases: int
    cron_jobs: int


@dataclass
class Summary:
    bots: list[dict[str, str]] = field(default_factory=list)
    """``{"from": old agent id, "to": new agent id, "name": new name}`` per copied Bot."""
    archived_bots: int = 0
    knowledge_bases: list[str] = field(default_factory=list)
    cron_jobs: int = 0
    channels: int = 0
    connectors_deleted: int = 0
    connectors_moved: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "bots": self.bots,
            "archived_bots": self.archived_bots,
            "knowledge_bases": self.knowledge_bases,
            "cron_jobs": self.cron_jobs,
            "channels": self.channels,
            "connectors_deleted": self.connectors_deleted,
            "connectors_moved": self.connectors_moved,
        }


def _handed_over_bot(services: SharedServices, row: AgentRow) -> bool:
    """Bots the recipient gets a copy of: not the leaver's own Chief, not a team host, not a
    company Bot (distribution gives the recipient their own)."""
    if row.kind != "expert":
        return False
    if services.settings_repo.get(chief_key(int(row.user_id or 0))) == row.agent_id:
        return False
    return services.org_install_repo.for_agent(row.agent_id) is None


def pending(services: SharedServices) -> list[Leaver]:
    """Members who left and were not handed over yet."""
    out: list[Leaver] = []
    for user in services.user_repo.list(include_disabled=True):
        if user.employment_status != LEFT or services.org_handover_repo.for_user(user.id):
            continue
        bots = [
            r for r in services.agent_repo.list_by_user(user.id) if _handed_over_bot(services, r)
        ]
        out.append(
            Leaver(
                user_id=user.id,
                username=user.username,
                display_name=user.display_name,
                department_id=user.department_id,
                bots=len(bots),
                knowledge_bases=services.knowledge_repo.count_bases_for_owner(user.id),
                cron_jobs=sum(1 for j in services.cron_repo.list_all() if j.user_id == user.id),
            )
        )
    return out


def _free_name(taken: set[str], name: str, leaver: str) -> str:
    if name not in taken:
        return name
    candidate = f"{name} ({leaver})"
    n = 2
    while candidate in taken:
        candidate = f"{name} ({leaver} {n})"
        n += 1
    return candidate


async def _bot_files(registry: AgentManager, agent_id: str) -> list[tuple[str, bytes]]:
    from octop.infra.backup.workspace_archive import _list_file_paths  # noqa: PLC0415

    workspace = await asyncio.to_thread(registry.workspace_for_agent, agent_id)
    if workspace is None:
        return []
    files: list[tuple[str, bytes]] = []
    for rel in await _list_file_paths(workspace):
        if not handed_over(rel):
            continue
        data = await workspace.adownload_bytes(rel)
        if data is not None:
            files.append((rel.lstrip("/"), data))
    return files


async def _copy_bot(
    services: SharedServices,
    registry: AgentManager,
    row: AgentRow,
    to_user_id: int,
    name: str,
    departure: int,
) -> str:
    """The recipient's copy of one Bot. A retry after a failure reuses the copy made before."""
    from octop.infra.agents.manager import AgentCreateSpec  # noqa: PLC0415

    key = f"enterprise.handover.bot:{departure}:{row.agent_id}"
    known = await asyncio.to_thread(services.settings_repo.get, key)
    if known and services.agent_repo.get(known) is not None:
        return known
    files = await _bot_files(registry, row.agent_id)

    async def _seed(_row: Any, workspace: Any) -> None:
        if files:
            await workspace.aupload_many(files)

    new = await registry.create(
        AgentCreateSpec(
            name=name,
            user_id=to_user_id,
            description=row.description,
            persona_mbti=row.persona_mbti,
            default_model=row.default_model,
            system_prompt=row.system_prompt,
            icon=row.icon,
            icon_name=row.icon_name,
            icon_url=row.icon_url,
            color=row.color,
            skill_package_ids=parse_id_list_json(row.skill_package_ids),
            welcome_message=row.welcome_message,
            knowledge_base_ids=parse_id_list_json(row.knowledge_base_ids),
            mcp_servers=parse_id_list_json(row.mcp_servers),
        ),
        workspace_initializer=_seed,
    )
    await asyncio.to_thread(services.settings_repo.set, key, new.agent_id)
    return new.agent_id


def _company_connectors(services: SharedServices, user_id: int) -> list[Any]:
    """Company connectors (E2d ``org_owned``) this member maintains."""
    return [c for c in services.connector_repo.list_by_user(user_id) if getattr(c, "org_owned", 0)]


def _check(
    services: SharedServices, from_user_id: int, to_user_id: int | None, actor_user_id: int
) -> Any:
    leaver = services.user_repo.get(from_user_id)
    if leaver is None or leaver.employment_status != LEFT:
        raise OctopError.localized(ErrorCode.ENTERPRISE_HANDOVER_NOT_LEFT)
    if services.org_handover_repo.for_user(from_user_id) is not None:
        raise OctopError.localized(ErrorCode.ENTERPRISE_HANDOVER_DONE)
    if to_user_id is not None:
        recipient = services.user_repo.get(to_user_id)
        if (
            recipient is None
            or recipient.id == from_user_id
            or recipient.disabled
            or recipient.employment_status != ACTIVE
        ):
            raise OctopError.localized(ErrorCode.ENTERPRISE_HANDOVER_RECIPIENT)
    # Company connectors go to the acting administrator, whose connector names are unique.
    taken = {
        c.display_name
        for c in services.connector_repo.list_by_user(actor_user_id)
        if c.kind != "custom-mcp"
    }
    clash = sorted(
        c.display_name
        for c in _company_connectors(services, from_user_id)
        if c.kind != "custom-mcp" and c.display_name in taken
    )
    if clash:
        raise OctopError.localized(
            ErrorCode.ENTERPRISE_HANDOVER_CONNECTOR_NAME, details={"names": "、".join(clash)}
        )
    return leaver


async def hand_over(
    services: SharedServices,
    *,
    registry: AgentManager,
    gateway: Gateway,
    cron_manager: CronManager,
    user_manager: UserManager,
    from_user_id: int,
    to_user_id: int | None,
    actor: str,
    actor_user_id: int,
    now: int | None = None,
) -> OrgHandoverRow:
    """Hand a leaver's resources to ``to_user_id``, or archive them all when it is ``None``.

    ``actor_user_id`` becomes the maintainer of the leaver's company connectors: a maintainer
    needs ``org.connectors``, which the recipient may not hold, and moving them now keeps the
    purge from deleting them with the leaver's account. Every step can be retried: a Bot or
    task copied before a failure is not copied again.
    """
    leaver = _check(services, from_user_id, to_user_id, actor_user_id)
    # Earlier departures of a member who came back: copies made for those are not reused.
    departure = services.org_handover_repo.count_for_user(from_user_id)
    summary = Summary()
    user_manager.revoke_sessions(from_user_id, api_tokens=True)

    for channel in [c for c in services.channel_repo.list_all() if c.user_id == from_user_id]:
        await gateway.delete_channel(channel.channel_id)
        summary.channels += 1

    copies: dict[str, str] = {}
    own = services.agent_repo.list_by_user(from_user_id)
    if to_user_id is not None:
        taken = {r.name for r in services.agent_repo.list_by_user(to_user_id)}
        label = leaver.display_name or leaver.username
        for row in own:
            if not _handed_over_bot(services, row):
                continue
            name = _free_name(taken, row.name, label)
            taken.add(name)
            copies[row.agent_id] = await _copy_bot(
                services, registry, row, to_user_id, name, departure
            )
            summary.bots.append({"from": row.agent_id, "to": copies[row.agent_id], "name": name})
    for row in own:
        with suppress(OctopError):
            await registry.stop(row.agent_id)
    summary.archived_bots = len(own)

    for job in [j for j in services.cron_repo.list_all() if j.user_id == from_user_id]:
        target = copies.get(job.agent_id)
        key = f"enterprise.handover.cron:{departure}:{job.cron_id}"
        copied = await asyncio.to_thread(services.settings_repo.get, key)
        if target is not None and to_user_id is not None and not copied:
            from octop.infra.cron.manager import CronCreateSpec  # noqa: PLC0415

            made = await cron_manager.create(
                CronCreateSpec(
                    cron_id=new_cron_id(),
                    agent_id=target,
                    user_id=to_user_id,
                    trigger=job.trigger,
                    prompt=job.prompt,
                    name=job.name,
                    fresh_thread=bool(job.fresh_thread),
                    model=job.model,
                    task_type=job.task_type,
                    mcp_servers=list(job.mcp_servers or []),
                    allow_all=bool(job.allow_all),
                    script_lang=job.script_lang,
                    script_source=job.script_source,
                    script_path=job.script_path,
                    enabled=bool(job.enabled),
                    username=actor,
                )
            )
            await asyncio.to_thread(services.settings_repo.set, key, made.cron_id)
            copied = made.cron_id
        if copied:
            summary.cron_jobs += 1
        if job.enabled:
            await cron_manager.update(job.cron_id, enabled=0)

    if to_user_id is not None:
        summary.knowledge_bases = await asyncio.to_thread(
            services.knowledge_repo.transfer_bases, from_user_id, to_user_id
        )

    for connector in services.connector_repo.list_by_user(from_user_id):
        if getattr(connector, "org_owned", 0):
            # A company connector (E2d): only its maintainer changes.
            services.connector_repo.set_user(connector.instance_id, actor_user_id)
            summary.connectors_moved += 1
        else:
            services.connector_repo.delete(connector.instance_id)
            summary.connectors_deleted += 1

    at = int(time.time()) if now is None else now
    services.org_handover_repo.create(
        handover_id=new_ulid(),
        from_user_id=from_user_id,
        from_username=leaver.username,
        to_user_id=to_user_id,
        summary=summary.as_dict(),
        created_by=actor,
        created_at=at,
        purge_after=at + ARCHIVE_DAYS * _DAY,
    )
    services.audit_repo.write(
        actor=actor,
        action="enterprise.handover",
        target=leaver.username,
        payload=f"to={to_user_id}" if to_user_id is not None else "archive",
        category=MEMBERS,
    )
    record = services.org_handover_repo.for_user(from_user_id)
    assert record is not None
    return record


async def purge_due(
    services: SharedServices,
    *,
    registry: AgentManager,
    user_manager: UserManager,
    now: int | None = None,
) -> int:
    """Delete the archive of every leaver whose 90 days are over; returns how many."""
    at = int(time.time()) if now is None else now
    purged = 0
    for handover in services.org_handover_repo.due(at):
        user = services.user_repo.get(handover.from_user_id)
        if user is not None and user.employment_status != LEFT:
            # The member came back before the archive expired: their account is theirs again.
            services.org_handover_repo.mark_cancelled(handover.handover_id, at)
            continue
        if user is not None:
            await user_manager.remove(user.username, agent_manager=registry)
        services.org_handover_repo.mark_purged(handover.handover_id, at)
        services.audit_repo.write(
            actor="system",
            action="enterprise.handover.purge",
            target=handover.from_username,
            category=MEMBERS,
        )
        purged += 1
    return purged


PURGE_JOB_ID = "enterprise-handover-purge"
PURGE_JOB_TRIGGER = "cron:41 3 * * *"


def install_purge_job(
    cron_manager: CronManager,
    services: Any,
    runtime: Any,
) -> None:
    """Run :func:`purge_due` daily. ``services`` and ``runtime`` are callables returning the
    current singletons, so the job follows a hot-swapped control plane."""

    async def _run() -> None:
        svc, rt = services(), runtime()
        if svc is None or rt is None:
            return
        try:
            purged = await purge_due(svc, registry=rt.agent_registry, user_manager=rt.user_manager)
        except Exception:  # noqa: BLE001 - tomorrow's run tries again
            logger.exception("enterprise handover purge failed")
            return
        if purged:
            logger.info("enterprise handover purge: %s archives deleted", purged)

    cron_manager.schedule_system_job(PURGE_JOB_ID, trigger=PURGE_JOB_TRIGGER, func=_run)
