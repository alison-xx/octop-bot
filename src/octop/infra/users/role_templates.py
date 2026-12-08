"""Role templates are referenced, not copied (``docs/octop-bot-enterprise.md`` §5.2).

A user's stored ``permissions`` are the template's keys plus that user's own additions,
minus the template keys removed for that user. When a template changes, every holder is
recomputed from the new template with the same additions and removals, so editing a
template reaches everyone who holds it without undoing per-user choices.
"""

from __future__ import annotations

from collections.abc import Sequence

from octop.infra.users.permissions import expand_permission_grants


def reapply_template(
    old_template: Sequence[str],
    new_template: Sequence[str],
    current: Sequence[str],
) -> list[str]:
    """A holder's permissions after their template changes from *old* to *new*."""
    old = set(expand_permission_grants(list(old_template)))
    mine = set(expand_permission_grants(list(current)))
    added = mine - old
    removed = old - mine
    keys = (set(expand_permission_grants(list(new_template))) | added) - removed
    return expand_permission_grants(sorted(keys))


def user_managers_after(
    rows: Sequence[object],
    user_role_id: str,
    old_template: Sequence[str],
    new_template: Sequence[str],
) -> int:
    """How many enabled accounts could still manage users after a template edit."""
    count = 0
    for row in rows:
        if bool(getattr(row, "disabled", False)):
            continue
        role = str(getattr(row, "role", ""))
        if role == "admin":
            count += 1
            continue
        keys: list[str] = list(getattr(row, "permissions", None) or [])
        if role == user_role_id:
            keys = reapply_template(old_template, new_template, keys)
        if "users" in keys:
            count += 1
    return count
