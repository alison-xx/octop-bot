"""Distribution rules on SQLite and PostgreSQL: save, preview and the company default model."""

from __future__ import annotations

import pytest

from octop.infra.db.services import RepoBundle
from octop.infra.enterprise import distribution
from octop.infra.enterprise.distribution import Rule
from octop.infra.errors import OctopError


def _member(repos: RepoBundle, name: str) -> int:
    return repos.user_repo.create(username=name, role="user")


def test_rules_replace_preview_and_default(repos: RepoBundle) -> None:
    ann = _member(repos, "ann")
    bob = _member(repos, "bob")
    repos.user_repo.create(username="root", role="admin")

    distribution.save_rules(repos, "model", "p/fast", [Rule("org", "x", "default")], by=ann)
    saved = repos.org_assignment_repo.for_resource("model", "p/fast")
    assert [(r.subject_type, r.subject_id, r.mode) for r in saved] == [("org", "", "default")]

    mine = [Rule("user", str(ann), "required"), Rule("user", str(bob), "denied")]
    distribution.save_rules(repos, "model", "p/smart", mine, by=ann)
    distribution.save_rules(repos, "model", "p/smart", mine, by=ann)  # replaces, never doubles
    assert len(repos.org_assignment_repo.for_resource("model", "p/smart")) == 2

    assert distribution.preview(repos, mine) == {"required": 1, "hidden": 1, "total": 2}
    assert distribution.modes_for(repos, ann, "model") == {
        "p/fast": "default",
        "p/smart": "required",
    }
    assert distribution.default_model(repos, ann) == "p/smart"
    assert distribution.default_model(repos, bob) == "p/fast"

    distribution.save_rules(repos, "model", "p/smart", [], by=ann)
    assert repos.org_assignment_repo.for_resource("model", "p/smart") == []


def test_rules_must_name_real_subjects(repos: RepoBundle) -> None:
    for bad in (
        Rule("department", "nope", "available"),
        Rule("group", "nope", "available"),
        Rule("role", "ghost", "available"),
        Rule("user", "12345", "available"),
        Rule("user", "x", "available"),
        Rule("org", "", "everything"),
        Rule("team", "", "available"),
    ):
        with pytest.raises(OctopError):
            distribution.check_rules(repos, "model", [bad])
    with pytest.raises(OctopError):
        distribution.check_rules(repos, "spaceship", [])
    assert distribution.check_rules(repos, "model", [Rule("role", "user", "default")])
