"""Company Bot library: lockable parts, install records and template versions (SQLite + PG)."""

from __future__ import annotations

import pytest

from octop.infra.db.services import RepoBundle
from octop.infra.enterprise.expert_library import part_of_path, parts_of_path


@pytest.mark.parametrize(
    ("path", "part"),
    [
        ("SOUL.md", "persona"),
        ("/IDENTITY.md", "persona"),
        ("./agents/helper.md", "persona"),
        ("agents", "persona"),
        ("skills", "skills"),
        ("skills/report/SKILL.md", "skills"),
        (".octop/skills/x/SKILL.md", "skills"),
        (".octop", None),  # the whole folder: see parts_of_path
        # Other spellings of a locked file are that file.
        (".octop/./skills/x/SKILL.md", "skills"),
        (".octop//skills/x/SKILL.md", "skills"),
        ("notes/../SOUL.md", "persona"),
        ("Soul.md", "persona"),
        ("Skills/x/SKILL.md", "skills"),
        (".octop/agents/helper.md", "persona"),
        (".octop/agents", "persona"),
        (".octop/agents/data.json", None),
        ("USER.md", None),
        ("notes.md", None),
        ("agents/data.json", None),
        ("skillset/a.md", None),
    ],
)
def test_part_of_path(path: str, part: str | None) -> None:
    assert part_of_path(path) == part


def test_the_system_folder_holds_both_parts() -> None:
    assert parts_of_path(".octop") == {"persona", "skills"}
    assert parts_of_path("./.octop/") == {"persona", "skills"}
    assert parts_of_path("notes.md") == frozenset()


def test_install_records_survive_reinstall_and_removal(repos: RepoBundle) -> None:
    user_id = repos.user_repo.create(username="sales", role="user")
    installs = repos.org_install_repo
    installs.record("expert_template", "T1", user_id, "A1", 1)
    got = installs.get("expert_template", "T1", user_id)
    assert got is not None and (got.agent_id, got.version, got.removed) == ("A1", 1, False)
    assert installs.for_agent("A1") is not None

    installs.set_version("A1", 3)
    assert installs.for_resource("expert_template", "T1")[0].version == 3

    installs.mark_removed("A1")
    gone = installs.get("expert_template", "T1", user_id)
    assert gone is not None and gone.removed and gone.agent_id is None
    assert installs.for_agent("A1") is None

    installs.record("expert_template", "T1", user_id, "A2", 3)
    [again] = installs.for_resource("expert_template", "T1")
    assert (again.agent_id, again.removed) == ("A2", False)

    installs.delete_resource("expert_template", "T1")
    assert installs.for_resource("expert_template", "T1") == []


def test_template_version_and_locks(repos: RepoBundle) -> None:
    experts = repos.published_expert_repo
    experts.create(id="T1", slug="desk", name="Desk", created_by="1")
    row = experts.get("T1")
    assert row is not None and row.version == 1 and row.locked_fields == ()
    experts.set_locked_fields("T1", ["skills", "persona", "skills"])
    experts.bump_version("T1")
    row = experts.get("T1")
    assert row is not None and row.version == 2 and row.locked_fields == ("persona", "skills")
