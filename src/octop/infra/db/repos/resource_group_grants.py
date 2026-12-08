"""Which user groups may see one resource.

Since schema v36 these are the ``subject_type = 'group'`` rows of ``org_assignments``.
The legacy ``resource_group_grant`` table was copied there and is no longer written.
"""

from __future__ import annotations

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos.org_assignments import OrgAssignmentRepo

_GROUP = "group"
_AVAILABLE = "available"
_DENIED = "denied"


class ResourceGroupGrantRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._assignments = OrgAssignmentRepo(db)

    def list_all(self) -> list[tuple[str, str, str]]:
        """Return ``(user_group_id, resource_type, resource_key)`` rows."""
        return [
            (row.subject_id, row.resource_type, row.resource_key)
            for row in self._assignments.list_all()
            if row.subject_type == _GROUP and row.mode != _DENIED
        ]

    def group_ids(self, resource_type: str, resource_key: str) -> set[str]:
        return {
            row.subject_id
            for row in self._assignments.for_resource(resource_type, resource_key)
            if row.subject_type == _GROUP and row.mode != _DENIED
        }

    def group_ids_by_resource(self, resource_type: str) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for key, rows in self._assignments.by_resource(resource_type).items():
            groups = {r.subject_id for r in rows if r.subject_type == _GROUP and r.mode != _DENIED}
            if groups:
                out[key] = groups
        return out

    def replace(self, resource_type: str, resource_key: str, group_ids: list[str]) -> None:
        self._assignments.replace_subjects(
            resource_type, resource_key, _GROUP, group_ids, mode=_AVAILABLE
        )

    def delete_resource(self, resource_type: str, resource_key: str) -> None:
        self._assignments.delete_resource(resource_type, resource_key)

    def rename_key(self, resource_type: str, old: str, new: str) -> None:
        self._assignments.rename_key(resource_type, old, new)

    def rewrite_prefix(self, resource_type: str, old_prefix: str, new_prefix: str) -> None:
        """Rewrite ``old_prefix/...`` keys, including an exact ``old_prefix`` key."""
        self._assignments.rewrite_prefix(resource_type, old_prefix, new_prefix)

    def delete_prefix(self, resource_type: str, prefix: str) -> None:
        self._assignments.delete_prefix(resource_type, prefix)
