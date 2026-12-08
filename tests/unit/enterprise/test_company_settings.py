"""Company data switches: a change is always audited with it."""

from __future__ import annotations

import json

import pytest

from octop.infra.db.services import RepoBundle
from octop.infra.enterprise import settings


def test_update_audits_what_changed(repos: RepoBundle, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    assert settings.read(repos) == {"action_recording": False, "watermark": False}
    values = settings.update(
        repos, actor="ops", changes={"action_recording": True, "unknown": True}
    )
    assert values == {"action_recording": True, "watermark": False}
    rows = repos.audit_repo.query(action="enterprise.settings.update", limit=5)
    assert len(rows) == 1 and rows[0].actor == "ops" and rows[0].category == "security"
    assert json.loads(rows[0].payload or "{}") == {"action_recording": True}

    settings.update(repos, actor="ops", changes={"unknown": False})
    assert len(repos.audit_repo.query(action="enterprise.settings.update", limit=5)) == 1
