"""The company's data switches on an enterprise instance (``docs/octop-bot-enterprise.md`` §7.8).

Changing a switch and auditing the change happen together here, so no entry point can turn one
on without a record. The policy engine (E2a) later serves the same switches from
``org_policies``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import TYPE_CHECKING

from octop.infra.enterprise import action_recording, watermark
from octop.infra.utils.audit_categories import SECURITY

if TYPE_CHECKING:
    from octop.infra.db.services import RepoBundle

_SETTERS: dict[str, Callable[[RepoBundle, bool], None]] = {
    "action_recording": action_recording.set_action_recording,
    "watermark": watermark.set_watermark,
}


def read(repos: RepoBundle) -> dict[str, bool]:
    return {
        "action_recording": action_recording.action_recording_enabled(repos),
        "watermark": watermark.watermark_enabled(repos),
    }


def update(repos: RepoBundle, *, actor: str, changes: dict[str, bool]) -> dict[str, bool]:
    """Apply the known switches in ``changes``, audit them as one row, return all switches."""
    applied = {key: bool(value) for key, value in changes.items() if key in _SETTERS}
    for key, value in applied.items():
        _SETTERS[key](repos, value)
    if applied:
        repos.audit_repo.write(
            actor=actor,
            action="enterprise.settings.update",
            target="settings",
            payload=json.dumps(applied),
            category=SECURITY,
        )
    return read(repos)
