"""Company knowledge bases (``docs/octop-bot-enterprise.md`` §7.3).

- **Read** stays with the distribution rules (``org_assignments``, ``knowledge_base``) on a
  shared base, as before. ``default`` and ``required`` rules also open the base in the
  member's chats: ``default`` when a turn names no bases, ``required`` always.
- **Edit** (upload, rename, folders, reindex) and **manage** (settings, portrait, the grant
  list) come from ``knowledge_base_acl``, besides the owner and Octop admins.
- **Cite only** (``member_file_access = cite_only``): readers who cannot edit get search
  passages and their source, never the original file, its full text or its chunk list.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from octop.infra.db.repos.knowledge_acl import PERMISSION_EDIT, PERMISSION_MANAGE, PERMISSIONS
from octop.infra.enterprise.assignments import (
    MODE_AVAILABLE,
    MODE_DEFAULT,
    MODE_REQUIRED,
    Viewer,
    matches,
    viewer_for,
)
from octop.infra.enterprise.distribution import Rule, check_rules, modes_for
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.groups import RESOURCE_KNOWLEDGE_BASE

FILE_ACCESS_DOWNLOAD = "download"
FILE_ACCESS_CITE_ONLY = "cite_only"
FILE_ACCESS = frozenset({FILE_ACCESS_DOWNLOAD, FILE_ACCESS_CITE_ONLY})
ACCESS_READ = "read"
MAX_GRANTS = 200
_RANK = {PERMISSION_EDIT: 1, PERMISSION_MANAGE: 2}


@dataclass(frozen=True)
class Grant:
    subject_type: str
    subject_id: str
    permission: str


def granted(repos: Any, kb_id: str, viewer: Viewer) -> str | None:
    """The strongest ACL permission this account holds on one base, if any."""
    best: str | None = None
    for row in repos.knowledge_acl_repo.for_base(kb_id):
        if matches(row, viewer) and (best is None or _RANK[row.permission] > _RANK[best]):
            best = row.permission
    return best


def access(repos: Any | None, base: Any, user_id: int, *, is_admin: bool) -> str | None:
    """``manage``, ``edit`` or ``None`` (read access is decided by the caller's rules)."""
    if is_admin or int(base.owner_user_id) == int(user_id):
        return PERMISSION_MANAGE
    if repos is None:
        return None
    return granted(repos, base.id, viewer_for(repos, user_id))


def levels(
    repos: Any | None, bases: Sequence[Any], user_id: int, *, is_admin: bool
) -> dict[str, str]:
    """``manage``, ``edit`` or ``read`` for each base, reading the grants once."""
    out = {
        base.id: PERMISSION_MANAGE
        for base in bases
        if is_admin or int(base.owner_user_id) == int(user_id)
    }
    rest = {base.id for base in bases} - set(out)
    if rest and repos is not None:
        viewer = viewer_for(repos, user_id)
        for row in repos.knowledge_acl_repo.list_all():
            stronger = _RANK[row.permission] > _RANK.get(out.get(row.kb_id, ""), 0)
            if row.kb_id in rest and stronger and matches(row, viewer):
                out[row.kb_id] = row.permission
    return {base.id: out.get(base.id, ACCESS_READ) for base in bases}


def granted_base_ids(repos: Any, user_id: int) -> set[str]:
    """Bases this account may edit or manage through ``knowledge_base_acl``."""
    viewer = viewer_for(repos, user_id)
    return {row.kb_id for row in repos.knowledge_acl_repo.list_all() if matches(row, viewer)}


def with_granted(repos: Any | None, user_id: int, bases: list[Any]) -> list[Any]:
    """*bases* plus those this account may edit or manage through a grant.

    The one visibility rule for the base list, a turn's knowledge, retrieval and the
    ids a Bot may keep: a grant reaches a base its reading rules hide.
    """
    if repos is None or getattr(repos, "knowledge_acl_repo", None) is None:
        return bases
    seen = {base.id for base in bases}
    out = list(bases)
    for kb_id in sorted(granted_base_ids(repos, user_id) - seen):
        base = repos.knowledge_repo.get_base(kb_id)
        if base is not None:
            out.append(base)
    return out


def opened_for(repos: Any, user_id: int) -> tuple[list[str], list[str]]:
    """``(default, required)`` base ids the company opens in this member's chats."""
    modes = modes_for(repos, user_id, RESOURCE_KNOWLEDGE_BASE)
    default = sorted(k for k, mode in modes.items() if mode == MODE_DEFAULT)
    required = sorted(k for k, mode in modes.items() if mode == MODE_REQUIRED)
    return default, required


def cite_only_for(base: Any, can_edit: bool) -> bool:
    return not can_edit and getattr(base, "member_file_access", "") == FILE_ACCESS_CITE_ONLY


def assert_originals_allowed(base: Any, can_edit: bool) -> None:
    if cite_only_for(base, can_edit):
        raise OctopError.localized(ErrorCode.KNOWLEDGE_CITE_ONLY)


def check_grants(repos: Any, grants: Sequence[Grant]) -> list[Grant]:
    """Validate grants: known permissions, existing subjects, one row per subject."""
    if len(grants) > MAX_GRANTS:
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, f"at most {MAX_GRANTS} grants", status=400)
    for grant in grants:
        if grant.permission not in PERMISSIONS:
            raise OctopError(
                ErrorCode.SLASH_BAD_ARGS, f"unknown permission: {grant.permission}", status=400
            )
    # Subjects are checked exactly like distribution rules; the mode is only a placeholder.
    cleaned = check_rules(
        repos,
        RESOURCE_KNOWLEDGE_BASE,
        [Rule(g.subject_type, g.subject_id, MODE_AVAILABLE) for g in grants],
    )
    return [
        Grant(rule.subject_type, rule.subject_id, grant.permission)
        for rule, grant in zip(cleaned, grants, strict=True)
    ]


__all__ = [
    "ACCESS_READ",
    "PERMISSION_EDIT",
    "PERMISSION_MANAGE",
    "FILE_ACCESS",
    "FILE_ACCESS_CITE_ONLY",
    "FILE_ACCESS_DOWNLOAD",
    "Grant",
    "access",
    "assert_originals_allowed",
    "check_grants",
    "cite_only_for",
    "granted",
    "granted_base_ids",
    "levels",
    "opened_for",
    "with_granted",
]
