"""Company Bot library: templates a company hands out, and the Bots made from them.

A published expert is a company template on an enterprise instance. Its ``org_assignments``
rows (resource type ``expert_template``) decide who sees it in the library and who gets a Bot
made from it automatically (``default`` / ``required``). Such a Bot is *managed*: it has an
``org_installs`` row, its template may lock parts of it, and a push brings the locked parts of
a newer template version into it. See ``docs/octop-bot-enterprise.md`` §13.3.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
from pathlib import Path
from typing import Any

from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.enterprise.assignments import (
    MODE_DEFAULT,
    MODE_REQUIRED,
    effective_mode,
    viewer_for,
)
from octop.infra.enterprise.distribution import modes_for
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.groups import RESOURCE_EXPERT_TEMPLATE, GroupAccess
from octop.infra.users.permissions import user_has_permission

logger = logging.getLogger(__name__)

PART_PERSONA = "persona"
PART_SKILLS = "skills"
LOCKABLE_PARTS = (PART_PERSONA, PART_SKILLS)

PERSONA_FILES = frozenset(
    {"SOUL.md", "IDENTITY.md", "AGENTS.md", "TOOLS.md", "HEARTBEAT.md", "PROACTIVE.md"}
)
SKILL_ROOTS = ("skills", ".octop/skills")

_install_locks: dict[int, asyncio.Lock] = {}
_tasks: set[asyncio.Task[list[str]]] = set()


def part_of_path(path: str) -> str | None:
    """Which lockable part a workspace-relative path belongs to, if any."""
    rel = path.strip().replace("\\", "/").lstrip("/")
    while rel.startswith("./"):
        rel = rel[2:]
    if (
        rel in PERSONA_FILES
        or rel == "agents"
        or (rel.startswith("agents/") and rel.endswith(".md"))
    ):
        return PART_PERSONA
    if rel == ".octop":  # holds .octop/skills
        return PART_SKILLS
    for root in SKILL_ROOTS:
        if rel == root or rel.startswith(root + "/"):
            return PART_SKILLS
    return None


def can_manage_templates(user: Any) -> bool:
    """Operator admins, and on an enterprise instance anyone who manages the company's Bots."""
    if bool(getattr(user, "is_admin", False)):
        return True
    return bot_enterprise_enabled() and user_has_permission(user, "org.bots")


def template_visible(repos: Any, row: Any, user: Any) -> bool:
    return GroupAccess(repos).allows(
        user_id=int(user.id),
        is_admin=bool(getattr(user, "is_admin", False)) or can_manage_templates(user),
        resource_type=RESOURCE_EXPERT_TEMPLATE,
        resource_key=row.id,
        is_owner=row.created_by == str(user.id),
    )


def visible_templates(repos: Any, rows: list[Any], user: Any) -> list[Any]:
    manager = can_manage_templates(user)
    return GroupAccess(repos).filter_rows(
        rows,
        user_id=int(user.id),
        is_admin=manager,
        resource_type=RESOURCE_EXPERT_TEMPLATE,
        key_of=lambda row: str(row.id),
        is_owner=lambda row: str(row.created_by) == str(user.id),
    )


def assert_template_visible(repos: Any, row: Any, user: Any) -> None:
    if not template_visible(repos, row, user):
        raise OctopError(ErrorCode.NOT_FOUND, f"published expert {row.id!r} not found")


def managed_template(services: Any, agent_id: str) -> Any | None:
    """The template a managed Bot was made from, or ``None`` for an ordinary Bot."""
    if not bot_enterprise_enabled():
        return None
    install = services.org_install_repo.for_agent(agent_id)
    if install is None or install.resource_type != RESOURCE_EXPERT_TEMPLATE:
        return None
    return services.published_expert_repo.get(install.resource_key)


def locked_parts(services: Any, agent_id: str) -> frozenset[str]:
    row = managed_template(services, agent_id)
    return frozenset(row.locked_fields) if row is not None else frozenset()


def assert_unlocked(services: Any, agent_id: str, part: str) -> None:
    if part in locked_parts(services, agent_id):
        raise OctopError.localized(ErrorCode.ENTERPRISE_MANAGED_LOCKED, status=403)


def assert_paths_unlocked(services: Any, agent_id: str, paths: list[str]) -> None:
    locked = locked_parts(services, agent_id)
    if not locked:
        return
    for path in paths:
        if part_of_path(path) in locked:
            raise OctopError.localized(ErrorCode.ENTERPRISE_MANAGED_LOCKED, status=403)


def managed_fields(services: Any, agent_id: str) -> dict[str, Any]:
    """``/api/agents`` row fields for a company Bot; empty for an ordinary Bot."""
    install = services.org_install_repo.for_agent(agent_id) if bot_enterprise_enabled() else None
    if install is None or install.resource_type != RESOURCE_EXPERT_TEMPLATE:
        return {}
    row = services.published_expert_repo.get(install.resource_key)
    if row is None:
        return {}
    rows = services.org_assignment_repo.for_resource(RESOURCE_EXPERT_TEMPLATE, row.id)
    mode = effective_mode(rows, viewer_for(services.repos, install.user_id))
    return {
        "managed_by": "enterprise",
        "managed_template_id": row.id,
        "locked_fields": sorted(row.locked_fields),
        "enterprise_mode": mode,
    }


def before_delete(services: Any, user: Any, agent_id: str) -> None:
    """A member cannot delete a Bot the company requires. (Deleting a default one sticks:
    the agent manager marks its install removed.)"""
    install = services.org_install_repo.for_agent(agent_id) if bot_enterprise_enabled() else None
    if install is None:
        return
    modes = modes_for(services.repos, install.user_id, install.resource_type)
    if modes.get(install.resource_key) == MODE_REQUIRED and not can_manage_templates(user):
        raise OctopError.localized(ErrorCode.ENTERPRISE_MANAGED_LOCKED, status=403)


async def install_assigned(services: Any, registry: Any, user: Any) -> list[str]:
    """Make the Bots the company gives this member by default. Returns the new agent ids.

    A ``default`` template the member already removed stays removed; a ``required`` one
    comes back. Runs on every sign-in, so it only installs what is missing.
    """
    from octop.infra.agents.experts.published_creation import (  # noqa: PLC0415
        PublishedExpertInstallOptions,
        install_published_expert,
    )

    if not bot_enterprise_enabled() or bool(getattr(user, "is_admin", False)):
        return []
    lock = _install_locks.setdefault(int(user.id), asyncio.Lock())
    created: list[str] = []
    async with lock:
        modes = modes_for(services.repos, int(user.id), RESOURCE_EXPERT_TEMPLATE)
        for key, mode in sorted(modes.items()):
            if mode not in (MODE_DEFAULT, MODE_REQUIRED):
                continue
            row = services.published_expert_repo.get(key)
            if row is None:
                continue
            prior = services.org_install_repo.get(RESOURCE_EXPERT_TEMPLATE, key, int(user.id))
            if prior is not None:
                if prior.agent_id and services.agent_repo.get(prior.agent_id) is not None:
                    continue
                if prior.removed and mode == MODE_DEFAULT:
                    continue
            try:
                result = await install_published_expert(
                    services=services,
                    registry=registry,
                    user=user,
                    expert_id=key,
                    options=PublishedExpertInstallOptions(name=row.name),
                )
            except Exception:
                logger.warning("company Bot %s not installed for user %s", key, user.id)
                logger.debug("install failure", exc_info=True)
                continue
            agent_id = str(result["agent_id"])
            services.org_install_repo.record(
                RESOURCE_EXPERT_TEMPLATE, key, int(user.id), agent_id, row.version
            )
            created.append(agent_id)
    return created


async def install_for_members(services: Any, registry: Any, users: Any) -> int:
    """Run :func:`install_assigned` for every active member now. Returns Bots made."""
    made = 0
    for row in services.user_repo.list(include_disabled=False):
        if row.role == "admin" or row.employment_status != "active":
            continue
        user = users.get_by_id(row.id)
        if user is not None:
            made += len(await install_assigned(services, registry, user))
    return made


def install_assigned_soon(services: Any, registry: Any, user: Any) -> None:
    """Start :func:`install_assigned` without holding up the sign-in that triggered it."""
    if not bot_enterprise_enabled() or registry is None:
        return
    task = asyncio.get_running_loop().create_task(install_assigned(services, registry, user))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def push_template(services: Any, registry: Any, expert_id: str) -> int:
    """Bring the locked parts of the template's current version into its managed Bots.

    Unlocked parts belong to the member and stay as they are. Returns how many Bots moved
    to the current version.
    """
    from octop.infra.agents.experts.catalog import (  # noqa: PLC0415
        discover_seed_paths,
        seed_expert_directory,
    )
    from octop.infra.agents.experts.snapshot_store import materialize_snapshot  # noqa: PLC0415

    row = services.published_expert_repo.get(expert_id)
    if row is None:
        raise OctopError(ErrorCode.NOT_FOUND, f"published expert {expert_id!r} not found")
    stale = [
        install
        for install in services.org_install_repo.for_resource(RESOURCE_EXPERT_TEMPLATE, row.id)
        if not install.removed and install.agent_id and install.version < row.version
    ]
    if not stale:
        return 0
    staging = Path(tempfile.mkdtemp(prefix="octop-push-"))
    try:
        snapshot_dir = staging / "snapshot"
        found = await asyncio.to_thread(
            materialize_snapshot, services.control_file_repo, row.id, snapshot_dir
        )
        if not found:
            raise OctopError(ErrorCode.NOT_FOUND, f"published expert {expert_id!r} not found")
        locked = set(row.locked_fields)
        paths = [
            path
            for path in await asyncio.to_thread(discover_seed_paths, snapshot_dir)
            if part_of_path(path) in locked
        ]
        moved = 0
        for install in stale:
            workspace = registry.workspace_for_agent(install.agent_id)
            if workspace is None:
                continue
            if paths:
                await seed_expert_directory(
                    expert_dir=snapshot_dir, workspace=workspace, seed_paths=paths
                )
            services.org_install_repo.set_version(install.agent_id, row.version)
            moved += 1
        return moved
    finally:
        await asyncio.to_thread(shutil.rmtree, staging, ignore_errors=True)


def forget_template(services: Any, expert_id: str) -> None:
    """On unpublish: its Bots stay with their members as ordinary Bots."""
    services.org_install_repo.delete_resource(RESOURCE_EXPERT_TEMPLATE, expert_id)
    services.org_assignment_repo.replace_resource(RESOURCE_EXPERT_TEMPLATE, expert_id, [])


__all__ = [
    "LOCKABLE_PARTS",
    "assert_paths_unlocked",
    "assert_template_visible",
    "assert_unlocked",
    "before_delete",
    "can_manage_templates",
    "forget_template",
    "install_assigned",
    "install_for_members",
    "install_assigned_soon",
    "locked_parts",
    "managed_fields",
    "managed_template",
    "part_of_path",
    "push_template",
    "template_visible",
    "visible_templates",
]
