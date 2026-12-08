"""Distribution rules: who gets a resource, and how (``docs/octop-bot-enterprise.md`` §6).

The enterprise console edits all ``org_assignments`` rows of one resource at once. This module
checks such an edit, previews whom it reaches, and answers the member-side question "which
model does the company give me by default".
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from octop.infra.db.repos.user_roles import UserRoleRepo
from octop.infra.enterprise.assignments import (
    MODE_DEFAULT,
    MODE_REQUIRED,
    MODES,
    SUBJECT_DEPARTMENT,
    SUBJECT_GROUP,
    SUBJECT_ORG,
    SUBJECT_ROLE,
    SUBJECT_TYPES,
    effective_mode,
    viewer_for,
    viewers_for,
    visible,
)
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.groups import (
    RESOURCE_BRIDGE,
    RESOURCE_CONNECTOR,
    RESOURCE_EXPERT,
    RESOURCE_EXPERT_TEMPLATE,
    RESOURCE_KNOWLEDGE_BASE,
    RESOURCE_MODEL,
    RESOURCE_PLUGIN,
    RESOURCE_SKILL_PACKAGE,
    RESOURCE_STORAGE_BACKEND,
)

PERMISSION_FOR_TYPE = {
    RESOURCE_MODEL: "org.models",
    RESOURCE_EXPERT: "org.bots",
    RESOURCE_EXPERT_TEMPLATE: "org.bots",
    RESOURCE_BRIDGE: "org.bots",
    RESOURCE_KNOWLEDGE_BASE: "org.knowledge",
    RESOURCE_SKILL_PACKAGE: "org.skills",
    RESOURCE_PLUGIN: "org.skills",
    RESOURCE_CONNECTOR: "org.connectors",
    RESOURCE_STORAGE_BACKEND: "org.computers",
}
"""The ``org.*`` key that lets a manager edit one resource type's distribution."""

MAX_RULES = 200


@dataclass(frozen=True)
class Rule:
    subject_type: str
    subject_id: str
    mode: str
    include_children: bool = True


def _bad(message: str) -> OctopError:
    return OctopError(ErrorCode.SLASH_BAD_ARGS, message, status=400)


def check_rules(repos: Any, resource_type: str, rules: Sequence[Rule]) -> list[Rule]:
    """Validate one resource's rules; every subject must exist. Returns them cleaned."""
    if resource_type not in PERMISSION_FOR_TYPE:
        raise _bad(f"unknown resource type: {resource_type}")
    if len(rules) > MAX_RULES:
        raise _bad(f"at most {MAX_RULES} rules per resource")
    # A role rule matches ``users.role``: the built-in "user" or a role template's id.
    roles = {"user"} | {row.user_role_id for row in UserRoleRepo(repos.db).list_all()}
    seen: set[tuple[str, str]] = set()
    out: list[Rule] = []
    for rule in rules:
        kind, subject, mode = rule.subject_type, rule.subject_id.strip(), rule.mode
        if kind not in SUBJECT_TYPES:
            raise _bad(f"unknown subject type: {kind}")
        if mode not in MODES:
            raise _bad(f"unknown mode: {mode}")
        if kind == SUBJECT_ORG:
            subject = ""
        elif kind == SUBJECT_DEPARTMENT:
            exists = repos.org_department_repo.get(subject) is not None
        elif kind == SUBJECT_GROUP:
            exists = repos.user_group_repo.get(subject) is not None
        elif kind == SUBJECT_ROLE:
            exists = subject in roles
        else:
            exists = subject.isdigit() and repos.user_repo.get(int(subject)) is not None
        if kind != SUBJECT_ORG and not exists:
            raise _bad(f"{kind} not found: {subject}")
        if (kind, subject) in seen:
            raise _bad(f"duplicate rule for {kind} {subject}")
        seen.add((kind, subject))
        out.append(Rule(kind, subject, mode, rule.include_children))
    return out


def save_rules(
    repos: Any, resource_type: str, resource_key: str, rules: Sequence[Rule], *, by: int
) -> list[Rule]:
    cleaned = check_rules(repos, resource_type, rules)
    repos.org_assignment_repo.replace_resource(
        resource_type,
        resource_key,
        [(r.subject_type, r.subject_id, r.mode, r.include_children) for r in cleaned],
        created_by=by,
    )
    return cleaned


def rules_of(rows: Sequence[Any]) -> list[Rule]:
    return [Rule(r.subject_type, r.subject_id, r.mode, r.include_children) for r in rows]


def preview(repos: Any, rules: Sequence[Rule]) -> dict[str, int]:
    """How the company's active members would get a resource under *rules*.

    Counts per mode, plus ``hidden`` (cannot see it) and ``open`` (no rule names them, but
    the resource stays open to everyone). Owners and the operator's admins are not counted.
    """
    counts: Counter[str] = Counter()
    members = [
        row
        for row in repos.user_repo.list(include_disabled=False)
        if row.role != "admin" and row.employment_status == "active"
    ]
    viewers = viewers_for(repos, members)
    for row in members:
        viewer = viewers[row.id]
        mode = effective_mode(rules, viewer)
        if not visible(rules, viewer):
            counts["hidden"] += 1
        elif mode is None:
            counts["open"] += 1
        else:
            counts[mode] += 1
    counts["total"] = sum(counts.values())
    return dict(counts)


def modes_for(repos: Any, user_id: int, resource_type: str) -> dict[str, str]:
    """This member's mode for every resource of one type that has rules naming them."""
    viewer = viewer_for(repos, user_id)
    out: dict[str, str] = {}
    for key, rows in repos.org_assignment_repo.by_resource(resource_type).items():
        mode = effective_mode(rows, viewer)
        if mode is not None:
            out[key] = mode
    return out


def default_model(repos: Any, user_id: int) -> str | None:
    """The model the company sets up for this member: a ``required`` one first, then a
    ``default`` one; the earliest rule wins a tie. ``None`` when the company sets none."""
    viewer = viewer_for(repos, user_id)
    best: tuple[int, int, str] | None = None
    for key, rows in repos.org_assignment_repo.by_resource(RESOURCE_MODEL).items():
        mode = effective_mode(rows, viewer)
        if mode not in (MODE_REQUIRED, MODE_DEFAULT):
            continue
        rank = (0 if mode == MODE_REQUIRED else 1, min(r.created_at for r in rows), key)
        if best is None or rank < best:
            best = rank
    return best[2] if best is not None else None


__all__ = [
    "PERMISSION_FOR_TYPE",
    "Rule",
    "check_rules",
    "default_model",
    "modes_for",
    "preview",
    "rules_of",
    "save_rules",
]
