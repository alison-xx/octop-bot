"""The company directory from LDAP on a private enterprise deployment (``docs/ldap.md``).

On a private deployment (:func:`license_enforced`) the LDAP directory is the source of
departments and of who still works here, for the accounts that sign in with LDAP:

- **Departments** come from the OU tree under ``department_base_dn`` (``department_source``
  ``ou``, the default) or from the groups under it (``group``: a group listed as a member of
  another is its child department). A member's main department is the OU holding their entry,
  or the deepest department group they belong to. Switching between the two keeps every
  department whose name still matches; the others are disabled, never deleted (§13.15).
- **Leaving**: an account whose entry is gone, or that an administrator disabled in the
  directory, is marked ``left``, disabled and signed out everywhere. That puts it on the
  offboarding handover list (E1g); nothing is deleted here. The account comes back when the
  directory lists it as active again.

Only accounts that already exist are synced: listing the directory never creates accounts
(each would take a license seat). A sync that would mark at least half of the active LDAP
accounts as left, or that sees an empty directory, stops before changing anything unless an
administrator confirms it: a wrong base DN must not offboard the company.

Runs on an administrator's request, at each LDAP sign-in (for that member, from the identity
already read), and on a schedule (``directory_sync_hours``, 6 by default, 0 = off).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from octop.infra.auth.ldap.client import (
    LdapDirectoryEntry,
    LdapDirectorySnapshot,
    LdapIdentity,
    normalize_dn,
)
from octop.infra.auth.ldap.config import LdapConfig, config_from_row
from octop.infra.db.repos.org_departments import DepartmentNode, OrgDepartmentRow
from octop.infra.enterprise.directory import ACTIVE, LEFT, LEFT_REASON
from octop.infra.enterprise.license import license_enforced
from octop.infra.errors import ErrorCode, OctopError

if TYPE_CHECKING:
    from octop.infra.cron.manager import CronManager
    from octop.infra.db.services import SharedServices

logger = logging.getLogger(__name__)

SYNC_JOB_ID = "enterprise-ldap-directory-sync"
#: The job wakes hourly and syncs once ``directory_sync_hours`` have passed.
SYNC_JOB_TRIGGER = "interval:3600"
LAST_SYNC_KEY = "enterprise.ldap_sync.last"
#: A sync marking at least this share of the active LDAP accounts as left needs confirming
#: (when it touches at least ``MASS_LEAVE_MIN`` accounts).
MASS_LEAVE_SHARE = 0.5
MASS_LEAVE_MIN = 3
_HOUR = 3600
_KEEP: Any = object()
"""Leave the account's department as it is (no department base DN is configured)."""


@dataclass(frozen=True)
class SyncSummary:
    departments: int
    """Enabled departments after the sync (0 when no department base DN is set)."""
    disabled_departments: int
    """Departments this sync disabled."""
    members: int
    """LDAP accounts checked."""
    left: int
    """Accounts this sync marked as left."""
    returned: int
    """Accounts this sync brought back."""


def _ldap_row(services: SharedServices) -> Any:
    from octop.infra.auth.ldap.config import LDAP_KIND  # noqa: PLC0415

    return services.sso_repo.get_by_kind(LDAP_KIND)


def ldap_config(services: SharedServices) -> tuple[Any, LdapConfig] | None:
    """The LDAP provider row and its config, when the directory sync applies here."""
    if not license_enforced():
        return None
    row = _ldap_row(services)
    if row is None:
        return None
    config = config_from_row(row)
    if not config.enabled or not config.is_configured():
        return None
    return row, config


# --- the directory as departments -------------------------------------------------------


def department_nodes(snapshot: LdapDirectorySnapshot, source: str) -> list[DepartmentNode]:
    """OUs or groups as department nodes, keyed by their normalized DN."""
    keys = {normalize_dn(d.dn): d for d in snapshot.departments}
    parents: dict[str, str] = {}
    if source == "group":
        # A group listed as a member of another department group is its child; with several
        # such parents, the first by name wins so the tree does not change between syncs.
        for key, group in sorted(keys.items(), key=lambda item: (item[1].name, item[0])):
            for value in group.members:
                child = normalize_dn(value)
                if child in keys and child != key:
                    parents.setdefault(child, key)
    else:
        for key in keys:
            parent = _nearest_ancestor(key, keys, include_self=False)
            if parent is not None:
                parents[key] = parent
    return [
        DepartmentNode(
            external_id=key, name=d.name[:120] or key, parent_external_id=parents.get(key)
        )
        for key, d in sorted(keys.items(), key=lambda item: (item[1].name, item[0]))
    ]


def _nearest_ancestor(dn: str, keys: Any, *, include_self: bool) -> str | None:
    parts = dn.split(",")
    for start in range(0 if include_self else 1, len(parts)):
        candidate = ",".join(parts[start:])
        if candidate in keys:
            return candidate
    return None


def _depths(nodes: list[DepartmentNode]) -> dict[str, int]:
    parents = {n.external_id: n.parent_external_id for n in nodes}
    depths: dict[str, int] = {}
    for key in parents:
        depth, seen, current = 0, {key}, parents.get(key)
        while current is not None and current in parents and current not in seen:
            seen.add(current)
            depth += 1
            current = parents.get(current)
        depths[key] = depth
    return depths


def person_department(
    person_dn: str,
    username: str,
    groups: tuple[str, ...] | None,
    snapshot_departments: dict[str, tuple[str, ...]],
    nodes: list[DepartmentNode],
    source: str,
) -> str | None:
    """The external id of a person's main department, or ``None``.

    ``ou``: the nearest OU above their entry. ``group``: the deepest department group that
    lists them (by DN, or by username for ``memberUid``), or that ``groups`` (the identity's
    own ``memberOf``) names; ties go to the first name.
    """
    known = {n.external_id: n for n in nodes}
    if source != "group":
        return _nearest_ancestor(normalize_dn(person_dn), known, include_self=False)
    me, name = normalize_dn(person_dn), username.strip().lower()
    mine = {normalize_dn(g) for g in groups or ()} & set(known)
    for key, members in snapshot_departments.items():
        if key in known and any(
            normalize_dn(v) == me or (name and v.strip().lower() == name) for v in members
        ):
            mine.add(key)
    if not mine:
        return None
    depths = _depths(nodes)
    return min(mine, key=lambda key: (-depths.get(key, 0), known[key].name, key))


# --- applying it ------------------------------------------------------------------------


def _accounts(services: SharedServices, provider_id: int) -> list[Any]:
    return [
        row
        for row in services.user_repo.list(include_disabled=True)
        if row.sso_provider_id == provider_id and row.sso_subject
    ]


def _match(
    accounts: list[Any], people: tuple[LdapDirectoryEntry, ...]
) -> dict[int, LdapDirectoryEntry | None]:
    """Each account's directory entry, by identity key (or DN, for DN-keyed accounts)."""
    by_subject = {p.subject: p for p in people}
    by_dn = {normalize_dn(p.dn): p for p in people}
    return {
        int(row.id): by_subject.get(str(row.sso_subject))
        or by_dn.get(normalize_dn(str(row.sso_subject)))
        for row in accounts
    }


def _leaving(row: Any, person: LdapDirectoryEntry | None) -> bool:
    return person is None or person.disabled


async def sync(
    services: SharedServices, users: Any, *, actor: str, force: bool = False
) -> SyncSummary:
    """Read the whole directory and apply it. ``force`` skips the mass-leave check."""
    found = ldap_config(services)
    if found is None:
        raise OctopError(ErrorCode.LDAP_UNAVAILABLE, "LDAP directory sync is not configured")
    row, config = found
    from octop.infra.auth.ldap.service import LdapAuthService  # noqa: PLC0415

    snapshot = await asyncio.to_thread(LdapAuthService(services, users).directory_snapshot)
    accounts = await asyncio.to_thread(_accounts, services, int(row.id))
    matched = _match(accounts, snapshot.people)
    active = [a for a in accounts if a.employment_status == ACTIVE and not a.disabled]
    leaving = [a for a in active if _leaving(a, matched[int(a.id)])]
    if (
        not force
        and active
        and (
            not snapshot.people
            or (len(leaving) >= MASS_LEAVE_MIN and len(leaving) >= MASS_LEAVE_SHARE * len(active))
        )
    ):
        raise OctopError.localized(
            ErrorCode.ENTERPRISE_DIRECTORY_MASS_LEAVE,
            details={"leaving": len(leaving), "active": len(active)},
        )

    nodes: list[DepartmentNode] = []
    disabled_departments: list[str] = []
    department_ids: dict[str, str] = {}
    if config.department_base_dn.strip():
        nodes = department_nodes(snapshot, config.department_source)
        _, disabled_departments = await asyncio.to_thread(
            services.org_department_repo.sync_tree, nodes
        )
        department_ids = _enabled_ids(services)
    group_members = {normalize_dn(d.dn): d.members for d in snapshot.departments}

    left = returned = 0
    for account in accounts:
        person = matched[int(account.id)]
        department_id: Any = _KEEP
        if nodes and person is not None:
            key = person_department(
                person.dn, person.username, None, group_members, nodes, config.department_source
            )
            department_id = department_ids.get(key) if key else None
        outcome = await _apply_account(services, users, account, person, department_id)
        left += outcome == LEFT
        returned += outcome == ACTIVE
    summary = SyncSummary(
        departments=len(nodes),
        disabled_departments=len(disabled_departments),
        members=len(accounts),
        left=left,
        returned=returned,
    )
    services.settings_repo.set(
        LAST_SYNC_KEY, json.dumps({"at": int(time.time()), **asdict(summary)})
    )
    services.audit_repo.write(
        actor=actor, action="enterprise.directory.ldap_sync", payload=json.dumps(asdict(summary))
    )
    return summary


def _enabled_ids(services: SharedServices) -> dict[str, str]:
    return {
        row.external_id: row.department_id
        for row in services.org_department_repo.list_all()
        if row.external_id and row.disabled_at is None
    }


async def _apply_account(
    services: SharedServices,
    users: Any,
    row: Any,
    person: LdapDirectoryEntry | None,
    department_id: Any,
) -> str | None:
    """Apply one account. Returns ``LEFT`` / ``ACTIVE`` when it left / came back."""
    if row.employment_status == "pending":
        return None  # waiting for an administrator's approval to join (E2h)
    status = LEFT if _leaving(row, person) else ACTIVE
    department = row.department_id if department_id is _KEEP or status == LEFT else department_id
    if department != row.department_id or status != row.employment_status:
        services.user_repo.set_directory_fields(
            row.id, department_id=department, employment_status=status
        )
    if status == LEFT:
        if row.disabled:
            return None
        await users.disable(row.username, reason=LEFT_REASON)
        users.revoke_sessions(row.id, api_tokens=True)
        return LEFT
    if row.disabled and users.disabled_reason(row.id) == LEFT_REASON:
        try:
            await users.enable(row.username)
        except OctopError as exc:
            # No free seat: the account stays disabled; the next sync tries again.
            logger.warning("LDAP directory sync could not re-enable %s: %s", row.username, exc)
            return None
        return ACTIVE
    return None


async def on_login(
    services: SharedServices, users: Any, config: LdapConfig, account: Any, identity: LdapIdentity
) -> None:
    """An LDAP sign-in: this member works here, in the department their entry shows.

    Uses the identity the login already read, so it adds no directory round trip. A member
    the sync marked as left is enabled again (the directory just let them bind), unless the
    entry is disabled in the directory: then the account is marked left and the caller refuses
    the sign-in.
    """
    if not license_enforced():
        return
    if account.employment_status == "pending":
        return
    if identity.disabled:
        # Disabled in the directory but still able to bind (plain OpenLDAP ignores
        # nsAccountLock): this member left, exactly as the next sync would find.
        await _apply_account(services, users, account, None, _KEEP)
        return
    rejoining = bool(account.disabled) and users.disabled_reason(account.id) == LEFT_REASON
    if account.disabled and not rejoining:
        return  # an administrator disabled this account here: the directory does not undo that
    department = account.department_id
    if config.department_base_dn.strip():
        stored = [
            r
            for r in services.org_department_repo.list_all()
            if r.external_id and r.disabled_at is None
        ]
        nodes = [_node(r, stored) for r in stored]
        key = person_department(
            identity.dn, identity.username, identity.groups, {}, nodes, config.department_source
        )
        ids = {r.external_id: r.department_id for r in stored}
        if key is not None:
            department = ids.get(key)
        elif config.department_source != "group":
            department = None  # the entry's OU is authoritative: it is outside every department
        # Group mode with no department group in the login's own group list (no memberOf, or
        # groups searched under another base) keeps the department the last sync found.
    if rejoining:
        await users.enable(account.username)  # takes a seat; raises when none is free
    if department != account.department_id or account.employment_status != ACTIVE:
        services.user_repo.set_directory_fields(
            account.id, department_id=department, employment_status=ACTIVE
        )


def _node(row: OrgDepartmentRow, stored: list[OrgDepartmentRow]) -> DepartmentNode:
    by_id = {r.department_id: r.external_id for r in stored}
    return DepartmentNode(
        external_id=str(row.external_id),
        name=row.name,
        parent_external_id=by_id.get(row.parent_id) if row.parent_id else None,
    )


def last_sync(services: SharedServices) -> dict[str, Any] | None:
    raw = services.settings_repo.get(LAST_SYNC_KEY)
    try:
        value = json.loads(raw) if raw else None
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


# --- schedule ---------------------------------------------------------------------------


async def run_if_due(services: SharedServices, users: Any, *, now: float | None = None) -> bool:
    """The scheduled sync: runs once ``directory_sync_hours`` have passed since the last."""
    found = ldap_config(services)
    if found is None:
        return False
    _, config = found
    if config.directory_sync_hours <= 0:
        return False
    last = (last_sync(services) or {}).get("at")
    clock = time.time() if now is None else now
    if isinstance(last, int) and clock - last < config.directory_sync_hours * _HOUR:
        return False
    try:
        await sync(services, users, actor="schedule")
    except OctopError as exc:
        # A suspicious listing waits for an administrator; an outage waits for the next hour.
        logger.warning("scheduled LDAP directory sync stopped: %s", exc)
        return False
    return True


def install_sync_job(
    cron_manager: CronManager,
    services: Callable[[], Any],
    runtime: Callable[[], Any],
) -> None:
    """Check hourly whether the scheduled sync is due. ``services`` and ``runtime`` return the
    current singletons, so the job follows a hot-swapped control plane."""

    async def _run() -> None:
        svc, rt = services(), runtime()
        if svc is None or rt is None:
            return
        try:
            await run_if_due(svc, rt.user_manager)
        except Exception:  # noqa: BLE001 - the next hour tries again
            logger.exception("scheduled LDAP directory sync failed")

    cron_manager.schedule_system_job(SYNC_JOB_ID, trigger=SYNC_JOB_TRIGGER, func=_run)
