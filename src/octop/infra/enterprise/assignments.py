"""Resolve how one account gets one resource (``docs/octop-bot-enterprise.md`` §6).

Every ``org_assignments`` row ties a resource to a subject with a mode. For one account:

1. A matching ``denied`` row hides the resource.
2. Otherwise, a resource with no other rows keeps its usual audience.
3. Otherwise the account needs a matching row; the highest of
   ``required`` > ``default`` > ``available`` is its mode.

Owners and admins are decided by the caller (``GroupAccess``), not here. A self-hosted
instance only has ``group`` + ``available`` rows, which is exactly the old user-group layer.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

SUBJECT_ORG = "org"
SUBJECT_DEPARTMENT = "department"
SUBJECT_GROUP = "group"
SUBJECT_ROLE = "role"
SUBJECT_USER = "user"
SUBJECT_TYPES = frozenset(
    {SUBJECT_ORG, SUBJECT_DEPARTMENT, SUBJECT_GROUP, SUBJECT_ROLE, SUBJECT_USER}
)

MODE_AVAILABLE = "available"
MODE_DEFAULT = "default"
MODE_REQUIRED = "required"
MODE_DENIED = "denied"
MODES = frozenset({MODE_AVAILABLE, MODE_DEFAULT, MODE_REQUIRED, MODE_DENIED})
_GRANT_RANK = {MODE_AVAILABLE: 1, MODE_DEFAULT: 2, MODE_REQUIRED: 3}


@dataclass(frozen=True)
class Viewer:
    """What an assignment row can match on one account."""

    user_id: int
    role: str | None = None
    group_ids: frozenset[str] = field(default_factory=frozenset)
    """Enabled groups only: a disabled group grants nothing."""
    department_id: str | None = None
    """The account's main department."""
    department_path: frozenset[str] = field(default_factory=frozenset)
    """The main department and every department above it."""


def matches(row: Any, viewer: Viewer) -> bool:
    """Whether an ``org_assignments`` row names this account."""
    kind = row.subject_type
    subject = str(row.subject_id)
    if kind == SUBJECT_ORG:
        return True
    if kind == SUBJECT_USER:
        return subject == str(viewer.user_id)
    if kind == SUBJECT_ROLE:
        return viewer.role is not None and subject == viewer.role
    if kind == SUBJECT_GROUP:
        return subject in viewer.group_ids
    if kind == SUBJECT_DEPARTMENT:
        if subject == viewer.department_id:
            return True
        return bool(getattr(row, "include_children", True)) and subject in viewer.department_path
    return False


def effective_mode(rows: Iterable[Any], viewer: Viewer) -> str | None:
    """The account's mode for one resource, or ``None`` when no row matches it."""
    best: str | None = None
    for row in rows:
        if not matches(row, viewer):
            continue
        if row.mode == MODE_DENIED:
            return MODE_DENIED
        rank = _GRANT_RANK.get(row.mode)
        if rank is not None and (best is None or rank > _GRANT_RANK[best]):
            best = row.mode
    return best


def visible(rows: Sequence[Any], viewer: Viewer) -> bool:
    """Whether the account may see one resource, before owner and admin rules."""
    mode = effective_mode(rows, viewer)
    if mode == MODE_DENIED:
        return False
    if mode is not None:
        return True
    return not any(row.mode != MODE_DENIED for row in rows)


def viewer_for(repos: Any, user_id: int) -> Viewer:
    """Build the account's ``Viewer`` from its role and its enabled groups."""
    user = repos.user_repo.get(user_id)
    enabled = {row.user_group_id for row in repos.user_group_repo.list_all() if row.enabled}
    member = repos.user_group_member_repo.group_ids_for_user(user_id)
    department_id = getattr(user, "department_id", None) if user is not None else None
    department = repos.org_department_repo.get(department_id) if department_id else None
    return Viewer(
        user_id=user_id,
        role=getattr(user, "role", None) if user is not None else None,
        group_ids=frozenset(set(member) & enabled),
        department_id=department_id or None,
        department_path=(
            frozenset(department.ancestors_and_self()) if department is not None else frozenset()
        ),
    )


def assignment_visibility_sql(resource_type: str, key_expr: str) -> str:
    """SQL twin of :func:`visible` for list queries. Binds the user id once (``?``).

    ``resource_type`` and ``key_expr`` are fixed by the caller, not request data.
    A department row matches the account's main department, and also every department below
    it when ``include_children`` is set: the main department's ``path`` holds the row's id.
    Department ids are ULIDs; the row must also name a real department, so an id carrying a
    ``LIKE`` wildcard can never widen the match.
    """
    match = (
        "(a.subject_type = 'org'"
        " OR (a.subject_type = 'user' AND a.subject_id = CAST(u.id AS TEXT))"
        " OR (a.subject_type = 'role' AND a.subject_id = u.role)"
        " OR (a.subject_type = 'group' AND a.subject_id IN ("
        "SELECT m.user_group_id FROM user_group_member m"
        " JOIN user_group ug ON ug.user_group_id = m.user_group_id AND ug.enabled = 1"
        " WHERE m.user_id = u.id))"
        " OR (a.subject_type = 'department' AND u.department_id IS NOT NULL AND ("
        "a.subject_id = u.department_id"
        " OR (a.include_children = 1 AND EXISTS (SELECT 1 FROM org_departments d"
        " WHERE d.department_id = u.department_id"
        " AND d.path LIKE '%/' || a.subject_id || '/%'"
        " AND EXISTS (SELECT 1 FROM org_departments x WHERE x.department_id = a.subject_id))))))"
    )
    resource = f"a.resource_type = '{resource_type}' AND a.resource_key = {key_expr}"
    return (
        "EXISTS (SELECT 1 FROM users u WHERE u.id = ?"
        " AND NOT EXISTS (SELECT 1 FROM org_assignments a"
        f" WHERE {resource} AND a.mode = 'denied' AND {match})"
        " AND (NOT EXISTS (SELECT 1 FROM org_assignments a"
        f" WHERE {resource} AND a.mode <> 'denied')"
        " OR EXISTS (SELECT 1 FROM org_assignments a"
        f" WHERE {resource} AND a.mode <> 'denied' AND {match})))"
    )
