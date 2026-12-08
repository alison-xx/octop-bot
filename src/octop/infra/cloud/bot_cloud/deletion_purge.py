"""Erase a cloud tenant's data here once their Lynxce account deletion can no longer be undone.

:func:`~octop.infra.cloud.bot_cloud.accounts.delete_account` asks Lynxce to delete the account,
disables the tenant (reason ``DELETION_PENDING``) and records a marker, settings key
``octop_bot:deletion:<user_id>``::

    {"user_id": 12, "username": "...", "requested_at": 1764900000,
     "cooling_days": 7, "purge_after": 1765590400, "attempts": 0}

``purge_after`` is the request time plus Lynxce's cooling-off days plus
:data:`GRACE_MARGIN_SECONDS`. Signing in again before that cancels the deletion: ``provision``
re-enables the tenant and drops the marker. Only accounts with a marker are ever purged, so
deletions requested before this module existed stay as they are
(:func:`unmarked_pending_deletions` counts them for the operator).

The hourly job (:func:`install_purge_job`) purges each due account (:func:`purge_account`):

- removed: the user with their Bots, workspaces, memory, checkpoints, threads, messages, cron
  jobs, channels, connectors, sessions, push devices, notifications, API tokens, avatars and
  every other row that cascades from ``users``; Bot groups they own where nobody else is left;
  their care push records; their per-user and per-Bot settings and secrets; and every object
  under their object-store prefixes (``users/``, ``media/``, ``attachments/``, ``downloads/``).
- handed over: a group they own that other people are in goes to the earliest-joined of them
  (:func:`~octop.infra.bot_groups.people.successor`), with its timeline and files. Group files
  live under the owner (``attachments/<owner>/groups/<group_id>/`` and the local room folder),
  so they are copied to the new owner first, the owner changes, and only then are the old
  copies deleted with the rest of the tenant's prefix.
- left: groups other people own (including those just handed over). The tenant leaves them,
  their Bots with them; what they said there stays, as part of the other members' history.
- anonymized: ``usage_log`` rows keep ids, models, tokens and times for reconciliation, but
  lose the username and Bot name snapshots; ``audit_log`` rows keep their action and time, with
  the username replaced by ``deleted-user:<id>``. Wallet and credits live at Lynxce.

Every step is idempotent: a failed purge keeps its marker and the next pass carries on.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal

from octop.infra.cloud.bot_cloud import files as cloud_files
from octop.infra.cloud.bot_cloud.accounts import DELETION_PENDING
from octop.infra.users.identity import User
from octop.infra.users.manager import DISABLED_REASON_PREFIX
from octop.infra.utils.locale import normalize_locale

if TYPE_CHECKING:
    from octop.infra.cron.manager import CronManager
    from octop.infra.db.services import SharedServices
    from octop.infra.users.manager import UserManager

logger = logging.getLogger(__name__)

MARKER_PREFIX = "octop_bot:deletion:"
DEFAULT_COOLING_DAYS = 7
# After Lynxce's cooling-off period: room for clock skew and for Lynxce's own erase job.
GRACE_MARGIN_SECONDS = 24 * 3600
# Disabled reason while a purge runs: unlike DELETION_PENDING, a sign-in no longer re-enables it.
DELETION_PURGING = "lynxce_deletion_purging"
JOB_ID = "octop-bot-deletion-purge"
JOB_TRIGGER = "cron:23 * * * *"

# Per-user settings keys (``<name><user_id>``) and key prefixes (``<name><user_id>:``).
_USER_KEYS = (
    "octop_bot:chief:",
    "octop_bot:layout:",
    "octop_bot:memory:",
    "octop_bot:onboarding:",
    "octop_bot:lynxce:model:",
    "octop_bot:lynxce:key_owner:",
)
_USER_KEY_PREFIXES = (
    "octop_bot:appearance:",
    "octop_bot:computer:",
    "octop_bot:market:",
    "octop_bot:moved:",
    "octop_bot:shadow:",
    "octop_bot:task_step:",
    "octop:legacy-restore:",
    "bot-room-read:",
    "bot-room-im:",
    "bot-room-im-sent:",
)
# Per-Bot keys. Not ``octop_bot:computer:<agent_id>``: the computer reaper needs that record to
# stop and settle the Bot's computer once the Bot is gone.
_AGENT_KEYS = (
    "octop_bot:approval_rules:",
    "octop_bot:guest_mentions_off:",
    "octop_bot:placement:",
    "octop_bot:private_directory:",
    "octop_bot:shadow:",
)
# Encrypted per-user secrets; each has a ``.fernet`` sibling.
_USER_SECRETS = (
    "lynxce.cloud.model_key.",
    "octop_bot:own_model_keys:",
    "octop_bot.remote_computer.user.",
)

Decision = Literal["wait", "due", "cancelled", "held"]


def marker_key(user_id: int) -> str:
    return f"{MARKER_PREFIX}{int(user_id)}"


@dataclass(frozen=True)
class DeletionMarker:
    user_id: int
    username: str
    requested_at: int
    cooling_days: int
    purge_after: int
    attempts: int = 0

    def dump(self) -> str:
        return json.dumps(
            {
                "user_id": self.user_id,
                "username": self.username,
                "requested_at": self.requested_at,
                "cooling_days": self.cooling_days,
                "purge_after": self.purge_after,
                "attempts": self.attempts,
            },
            ensure_ascii=False,
        )

    @classmethod
    def load(cls, raw: str) -> DeletionMarker | None:
        try:
            data = json.loads(raw)
            return cls(
                user_id=int(data["user_id"]),
                username=str(data.get("username") or ""),
                requested_at=int(data["requested_at"]),
                cooling_days=int(data["cooling_days"]),
                purge_after=int(data["purge_after"]),
                attempts=int(data.get("attempts") or 0),
            )
        except (ValueError, TypeError, KeyError):
            return None


def record_deletion(
    services: SharedServices,
    user_id: int,
    username: str,
    cooling_days: int,
    *,
    now: float | None = None,
) -> DeletionMarker:
    """Mark the tenant for purging once ``cooling_days`` plus the margin have passed."""
    requested = int(time.time() if now is None else now)
    days = cooling_days if cooling_days >= 0 else DEFAULT_COOLING_DAYS
    marker = DeletionMarker(
        user_id=int(user_id),
        username=username,
        requested_at=requested,
        cooling_days=days,
        purge_after=requested + days * 86400 + GRACE_MARGIN_SECONDS,
    )
    services.settings_repo.set(marker_key(user_id), marker.dump())
    return marker


def clear_deletion(services: SharedServices, user_id: int) -> None:
    """The tenant cancelled the deletion (signed in again): nothing is purged."""
    services.settings_repo.delete(marker_key(user_id))


def load_markers(services: SharedServices) -> list[DeletionMarker]:
    found = []
    for key, raw in services.settings_repo.with_prefix(MARKER_PREFIX).items():
        marker = DeletionMarker.load(raw)
        if marker is None or key != marker_key(marker.user_id):
            logger.warning("ignoring a malformed account deletion marker %s", key)
            continue
        found.append(marker)
    return sorted(found, key=lambda m: m.user_id)


@dataclass(frozen=True)
class TenantState:
    """What the users table says about a marked tenant (``None``: the row is gone)."""

    disabled: bool
    reason: str | None


def decide(marker: DeletionMarker, state: TenantState | None, now: float) -> Decision:
    """``cancelled``: signed in again (marker dropped). ``held``: disabled by the operator
    since, so left alone. ``due`` / ``wait``: whether the grace period is over."""
    if state is not None and not state.disabled:
        return "cancelled"
    if state is not None and state.reason not in {DELETION_PENDING, DELETION_PURGING}:
        return "held"
    return "due" if now >= marker.purge_after else "wait"


def due_accounts(
    markers: Iterable[DeletionMarker],
    states: Mapping[int, TenantState | None],
    now: float,
) -> dict[Decision, list[DeletionMarker]]:
    """Sort markers by :func:`decide` (pure; the job loads ``states`` from the database)."""
    out: dict[Decision, list[DeletionMarker]] = {
        "wait": [],
        "due": [],
        "cancelled": [],
        "held": [],
    }
    for marker in markers:
        out[decide(marker, states.get(marker.user_id), now)].append(marker)
    return out


def tenant_state(services: SharedServices, user_id: int) -> TenantState | None:
    row = services.user_repo.get(user_id)
    if row is None:
        return None
    return TenantState(
        disabled=bool(row.disabled),
        reason=services.settings_repo.get(f"{DISABLED_REASON_PREFIX}{int(user_id)}"),
    )


def unmarked_pending_deletions(services: SharedServices) -> list[int]:
    """Tenants disabled by a deletion request but without a marker (requested before markers
    existed). Read-only: the operator reports these; they are never purged automatically."""
    marked = {m.user_id for m in load_markers(services)}
    found = []
    for key, reason in services.settings_repo.with_prefix(DISABLED_REASON_PREFIX).items():
        tail = key[len(DISABLED_REASON_PREFIX) :]
        if reason != DELETION_PENDING or not tail.isdigit() or int(tail) in marked:
            continue
        row = services.user_repo.get(int(tail))
        if row is not None and row.disabled:
            found.append(row.id)
    return sorted(found)


def deletion_overview(services: SharedServices, *, now: float | None = None) -> dict[str, int]:
    """Counts for the operator (no names): marked accounts by decision, and unmarked ones."""
    markers = load_markers(services)
    states = {m.user_id: tenant_state(services, m.user_id) for m in markers}
    sorted_ = due_accounts(markers, states, time.time() if now is None else now)
    counts: dict[str, int] = {name: len(items) for name, items in sorted_.items()}
    counts["unmarked_historical"] = len(unmarked_pending_deletions(services))
    return counts


@dataclass
class PurgeResult:
    user_id: int
    agents: int = 0
    groups_owned: int = 0
    groups_handed_over: int = 0
    groups_left: int = 0
    objects: int = 0
    usage_rows: int = 0
    audit_rows: int = 0


def _user_of(row: Any) -> User:
    return User(
        id=int(row.id),
        username=str(row.username),
        role=str(row.role),
        display_name=row.display_name,
        locale=normalize_locale(row.locale),
    )


def _copy_room(
    services: SharedServices,
    group_id: str,
    owner: int,
    heir: int,
    store: cloud_files.FileStoreConfig | None,
    client: Any | None,
) -> None:
    """Copy a group's files to where ``heir`` keeps them; the originals stay until handed over."""
    from octop.infra.bot_groups.workspace import owner_room_dir  # noqa: PLC0415

    if store is not None:
        cloud_files.copy_prefix(
            cloud_files.group_prefix(store, owner, group_id),
            cloud_files.group_prefix(store, heir, group_id),
            config=store,
            client=client,
        )
    local = owner_room_dir(services, owner, group_id)
    if local.is_dir():
        shutil.copytree(local, owner_room_dir(services, heir, group_id), dirs_exist_ok=True)


def _drop_room(
    services: SharedServices,
    group_id: str,
    owner: int,
    store: cloud_files.FileStoreConfig | None,
    client: Any | None,
) -> None:
    from octop.infra.bot_groups.workspace import owner_room_dir  # noqa: PLC0415

    if store is not None:
        cloud_files.delete_prefix(
            cloud_files.group_prefix(store, owner, group_id), config=store, client=client
        )
    shutil.rmtree(owner_room_dir(services, owner, group_id), ignore_errors=True)


def _leave_and_drop_groups(
    services: SharedServices,
    user: User,
    result: PurgeResult,
    store: cloud_files.FileStoreConfig | None = None,
    client: Any | None = None,
) -> None:
    """Hand my groups over to the people still in them, or delete them when nobody is; then
    leave other people's groups (my Bots leave with me)."""
    from octop.infra.bot_groups.people import (  # noqa: PLC0415
        hand_over,
        remove_person,
        successor,
    )

    repo = services.repos.bot_group_repo
    for row in repo.list_by_owner(user.id):
        group_id = row["group_id"]
        heir = successor(services, row, user.id)
        if heir is None:
            repo.delete(group_id, user.id)
            _drop_room(services, group_id, user.id, store, client)
            result.groups_owned += 1
            continue
        _copy_room(services, group_id, user.id, heir, store, client)
        if hand_over(services, row, heir):
            result.groups_handed_over += 1
        _drop_room(services, group_id, user.id, store, client)
    for row in repo.list_visible(user.id):
        if int(row["user_id"]) == user.id:
            continue
        for person in repo.people(row["group_id"]):
            if person["user_id"] == user.id and person["state"] in {"active", "pending"}:
                remove_person(services, user, row, person["lynxce_id"])
                result.groups_left += 1


def _drop_bot_state(services: SharedServices, user_id: int) -> None:
    """Per-Bot and per-thread state the Bot delete leaves behind, and the Chief pointer (which
    would block deleting the Chief)."""
    repos = services.repos
    agents = [a.agent_id for a in repos.agent_repo.list_by_user(user_id, include_shadows=True)]
    threads = {thread_id for _agent, thread_id in repos.thread_repo.list_for_user(user_id)}
    for agent_id in agents:
        threads |= repos.thread_repo.list_ids_for_agent(agent_id)
    keys = [f"{name}{agent_id}" for agent_id in agents for name in _AGENT_KEYS]
    keys += [f"octop_bot:tasks:{thread_id}" for thread_id in sorted(threads)]
    keys.append(f"octop_bot:chief:{user_id}")
    services.settings_repo.set_many({}, delete=keys)
    repos.care_push_repo.delete_for_agents(agents)


def _drop_user_keys(services: SharedServices, user_id: int) -> None:
    uid = int(user_id)
    settings = services.settings_repo
    exact = [f"{name}{uid}" for name in _USER_KEYS]
    exact.append(f"{DISABLED_REASON_PREFIX}{uid}")
    settings.set_many({}, delete=exact)
    for name in _USER_KEY_PREFIXES:
        settings.delete_with_prefix(f"{name}{uid}:")
    for name in _USER_SECRETS:
        services.secret_repo.delete(f"{name}{uid}")
        services.secret_repo.delete(f"{name}{uid}.fernet")


def _drop_objects(
    user_id: int, store: cloud_files.FileStoreConfig | None, client: Any | None
) -> int:
    if store is None:
        return 0
    return sum(
        cloud_files.delete_prefix(prefix, config=store, client=client)
        for prefix in cloud_files.user_prefixes(store, user_id)
    )


async def purge_account(
    services: SharedServices,
    users: UserManager,
    agent_manager: Any,
    marker: DeletionMarker,
    *,
    store: cloud_files.FileStoreConfig | None = None,
    client: Any | None = None,
    now: float | None = None,
) -> PurgeResult | None:
    """Remove one tenant's data (see the module docstring); the marker goes last.

    ``agent_manager`` unloads the tenant's running Bots before their workspaces go. ``store``
    is the object store (``None``: nothing stored there). Returns ``None`` without touching
    anything when the account is not due (any more). Raises on a failed step; the marker
    stays and a retry continues where this stopped.
    """
    uid = marker.user_id
    state = await asyncio.to_thread(tenant_state, services, uid)
    if decide(marker, state, time.time() if now is None else now) != "due":
        return None
    result = PurgeResult(user_id=uid)
    row = await asyncio.to_thread(services.user_repo.get, uid)
    username = marker.username or (row.username if row is not None else "")
    if row is not None:
        if await asyncio.to_thread(users.disabled_reason, uid) != DELETION_PURGING:
            # From here a sign-in no longer re-enables the account (see accounts.provision).
            await users.disable(row.username, reason=DELETION_PURGING)
        user = _user_of(row)
        await asyncio.to_thread(_leave_and_drop_groups, services, user, result, store, client)
        await asyncio.to_thread(_drop_bot_state, services, uid)
        result.agents = len(
            await asyncio.to_thread(services.agent_repo.list_by_user, uid, include_shadows=True)
        )
        # Group folders follow the user's workspace-root policy, which goes with the user.
        from octop.infra.bot_groups.workspace import owner_rooms_dir  # noqa: PLC0415

        rooms = await asyncio.to_thread(owner_rooms_dir, services, uid)
        await asyncio.to_thread(shutil.rmtree, rooms, ignore_errors=True)
        await users.remove(row.username, agent_manager=agent_manager)
    await asyncio.to_thread(_drop_user_keys, services, uid)
    await asyncio.to_thread(
        shutil.rmtree, services.paths.root / "bot-groups" / str(uid), ignore_errors=True
    )
    result.objects = await asyncio.to_thread(_drop_objects, uid, store, client)
    result.usage_rows = await asyncio.to_thread(services.repos.usage_repo.anonymize_user, uid)
    if username:
        result.audit_rows = await asyncio.to_thread(
            services.audit_repo.rename_party, username, f"deleted-user:{uid}"
        )
    await asyncio.to_thread(clear_deletion, services, uid)
    return result


@dataclass
class PurgeSummary:
    waiting: int = 0
    held: int = 0
    cancelled: int = 0
    purged: list[PurgeResult] = field(default_factory=list)
    failed: int = 0


def _note_attempt(services: SharedServices, marker: DeletionMarker) -> None:
    current = services.settings_repo.get(marker_key(marker.user_id))
    if current is not None:
        services.settings_repo.set(
            marker_key(marker.user_id), replace(marker, attempts=marker.attempts + 1).dump()
        )


async def run_due_purges(
    services: SharedServices,
    users: UserManager,
    agent_manager: Any,
    *,
    now: float | None = None,
    store: cloud_files.FileStoreConfig | None = None,
    client: Any | None = None,
) -> PurgeSummary:
    """One pass: drop cancelled markers, purge due accounts one by one, count the rest."""
    when = time.time() if now is None else now
    markers = await asyncio.to_thread(load_markers, services)
    states = {
        m.user_id: await asyncio.to_thread(tenant_state, services, m.user_id) for m in markers
    }
    sorted_ = due_accounts(markers, states, when)
    summary = PurgeSummary(
        waiting=len(sorted_["wait"]),
        held=len(sorted_["held"]),
        cancelled=len(sorted_["cancelled"]),
    )
    for marker in sorted_["cancelled"]:
        await asyncio.to_thread(clear_deletion, services, marker.user_id)
    for marker in sorted_["due"]:
        await asyncio.to_thread(_note_attempt, services, marker)
        try:
            done = await purge_account(
                services, users, agent_manager, marker, store=store, client=client, now=when
            )
        except Exception:  # noqa: BLE001 - the marker stays; the next pass retries
            summary.failed += 1
            logger.exception("purging deleted account %s failed; will retry", marker.user_id)
            continue
        if done is not None:
            summary.purged.append(done)
    return summary


def install_purge_job(
    cron_manager: CronManager,
    services: Callable[[], SharedServices | None],
    runtime: Callable[[], Any],
) -> None:
    """Run :func:`run_due_purges` hourly (Octop Bot cloud only)."""

    async def _run() -> None:
        svc, rt = services(), runtime()
        if svc is None or rt is None:
            return
        try:
            summary = await run_due_purges(
                svc,
                rt.user_manager,
                rt.agent_registry,
                store=cloud_files.raw_store_config(),
            )
        except Exception:  # noqa: BLE001 - the next hour tries again
            logger.exception("account deletion purge pass failed")
            return
        for done in summary.purged:
            logger.info(
                "purged deleted account %s: %s Bots, %s owned groups deleted, %s handed over, "
                "%s groups left, "
                "%s stored objects, %s usage rows and %s audit rows anonymized",
                done.user_id,
                done.agents,
                done.groups_owned,
                done.groups_handed_over,
                done.groups_left,
                done.objects,
                done.usage_rows,
                done.audit_rows,
            )
        if summary.purged or summary.failed or summary.cancelled or summary.held:
            logger.info(
                "account deletion purge: %s purged, %s failed, %s waiting, %s cancelled, %s held",
                len(summary.purged),
                summary.failed,
                summary.waiting,
                summary.cancelled,
                summary.held,
            )

    cron_manager.schedule_system_job(JOB_ID, trigger=JOB_TRIGGER, func=_run)
