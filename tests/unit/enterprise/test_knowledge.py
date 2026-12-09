"""Company knowledge bases: editors, cite-only, and default / required opening."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from octop.infra.agents.turn_resources import attach_turn_knowledge
from octop.infra.db.repos._base import now_ts
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise import knowledge as company_knowledge
from octop.infra.enterprise.directory import department_rows
from octop.infra.errors import OctopError
from octop.infra.knowledge.default_open import merge_knowledge_base_ids
from octop.infra.knowledge.service import KnowledgeService


def _member(repos: RepoBundle, name: str, department_id: str | None = None) -> int:
    user_id = repos.user_repo.create(username=name, role="user")
    if department_id is not None:
        repos.user_repo.set_directory_fields(
            user_id, department_id=department_id, employment_status="active"
        )
    return user_id


def _departments(repos: RepoBundle) -> dict[str, str]:
    rows = department_rows(
        [{"id": "sales", "name": "Sales"}, {"id": "east", "name": "East", "parentId": "sales"}],
        {},
    )
    repos.org_department_repo.replace_all(rows)
    return {str(row.external_id): row.department_id for row in rows}


def _rule(repos: RepoBundle, kb_id: str, subject_type: str, subject_id: str, mode: str) -> None:
    with repos.db.transaction() as conn:
        conn.execute(
            "INSERT INTO org_assignments(resource_type, resource_key, subject_type, subject_id,"
            " mode, include_children, created_by, created_at)"
            " VALUES ('knowledge_base', ?, ?, ?, ?, 1, 1, ?)",
            (kb_id, subject_type, subject_id, mode, now_ts()),
        )


def _service(repos: RepoBundle) -> KnowledgeService:
    return KnowledgeService(SimpleNamespace(knowledge_repo=repos.knowledge_repo, repos=repos))


def test_grants_reach_sub_departments_and_rank_manage_over_edit(repos: RepoBundle) -> None:
    owner = _member(repos, "owner")
    ids = _departments(repos)
    seller = _member(repos, "seller", ids["east"])
    lead = _member(repos, "lead", ids["sales"])
    outsider = _member(repos, "outsider")
    base = repos.knowledge_repo.create_base(owner_user_id=owner, name="Handbook", shared=True)
    grants = company_knowledge.check_grants(
        repos,
        [
            company_knowledge.Grant("department", ids["sales"], "edit"),
            company_knowledge.Grant("user", str(lead), "manage"),
        ],
    )
    repos.knowledge_acl_repo.replace(
        base.id, [(g.subject_type, g.subject_id, g.permission) for g in grants], created_by=owner
    )
    service = _service(repos)
    assert service.access_level(base, actor_user_id=seller) == "edit"
    assert service.access_level(base, actor_user_id=lead) == "manage"
    assert service.access_level(base, actor_user_id=outsider) is None
    assert service.access_level(base, actor_user_id=owner) == "manage"
    assert service.access_levels([base], actor_user_id=seller) == {base.id: "edit"}
    assert service.access_levels([base], actor_user_id=outsider) == {base.id: "read"}
    service.get_writable_base(base.id, actor_user_id=seller)
    with pytest.raises(PermissionError):
        service.get_manageable_base(base.id, actor_user_id=seller)
    service.get_manageable_base(base.id, actor_user_id=lead)
    with pytest.raises(PermissionError):
        service.get_writable_base(base.id, actor_user_id=outsider)


def test_an_editor_reaches_a_base_the_reading_rules_hide(repos: RepoBundle) -> None:
    owner = _member(repos, "owner")
    editor = _member(repos, "editor")
    base = repos.knowledge_repo.create_base(owner_user_id=owner, name="Drafts", shared=False)
    repos.knowledge_acl_repo.replace(base.id, [("user", str(editor), "edit")], created_by=owner)
    service = _service(repos)
    assert [b.id for b in service.list_visible_bases(actor_user_id=editor)] == [base.id]
    service.get_readable_base(base.id, actor_user_id=editor)
    # Chat sees it too: a turn that picks it keeps it, and its catalog lists it.
    request: dict[str, Any] = {}
    picked = attach_turn_knowledge(
        request,
        knowledge_repo=repos.knowledge_repo,
        user_id=editor,
        is_admin=False,
        explicit_ids=[base.id],
        extra_ids=None,
        locale="en",
        repos=repos,
    )
    assert picked == [base.id]
    assert request["configurable"]["knowledge_base_ids"] == [base.id]


def test_cite_only_keeps_originals_from_readers_only(repos: RepoBundle) -> None:
    owner = _member(repos, "owner")
    reader = _member(repos, "reader")
    editor = _member(repos, "editor")
    base = repos.knowledge_repo.create_base(owner_user_id=owner, name="Contracts", shared=True)
    repos.knowledge_acl_repo.replace(base.id, [("user", str(editor), "edit")], created_by=owner)
    service = _service(repos)
    service.get_original_readable_base(base.id, actor_user_id=reader)
    repos.knowledge_repo.update_base(base.id, member_file_access="cite_only")
    with pytest.raises(OctopError) as refused:
        service.get_original_readable_base(base.id, actor_user_id=reader)
    assert refused.value.code.value == "KNOWLEDGE_CITE_ONLY"
    service.get_readable_base(base.id, actor_user_id=reader)  # search still works
    service.get_original_readable_base(base.id, actor_user_id=editor)
    service.get_original_readable_base(base.id, actor_user_id=owner)


def test_default_and_required_rules_open_the_base(repos: RepoBundle) -> None:
    owner = _member(repos, "owner")
    member = _member(repos, "member")
    shown = repos.knowledge_repo.create_base(owner_user_id=owner, name="A", shared=True)
    must = repos.knowledge_repo.create_base(owner_user_id=owner, name="B", shared=True)
    _rule(repos, shown.id, "org", "", "default")
    _rule(repos, must.id, "user", str(member), "required")
    default, required = company_knowledge.opened_for(repos, member)
    assert (default, required) == ([shown.id], [must.id])
    visible = repos.knowledge_repo.list_visible(member)
    assert {b.id for b in visible} == {shown.id, must.id}

    implicit = merge_knowledge_base_ids(
        visible,
        None,
        owner_user_id=member,
        company_default_ids=default,
        company_required_ids=required,
    )
    assert set(implicit) == {shown.id, must.id}
    # A turn that names its bases still gets the required one, never the default one.
    explicit = merge_knowledge_base_ids(
        visible,
        [],
        owner_user_id=member,
        company_default_ids=default,
        company_required_ids=required,
    )
    assert explicit == [must.id]


def test_bad_grants_are_refused(repos: RepoBundle) -> None:
    with pytest.raises(OctopError):
        company_knowledge.check_grants(repos, [company_knowledge.Grant("user", "999", "edit")])
    with pytest.raises(OctopError):
        company_knowledge.check_grants(repos, [company_knowledge.Grant("org", "", "own")])


def test_deleting_a_member_drops_their_grants(repos: RepoBundle) -> None:
    owner = _member(repos, "owner")
    editor = _member(repos, "editor")
    base = repos.knowledge_repo.create_base(owner_user_id=owner, name="K", shared=True)
    repos.knowledge_acl_repo.replace(base.id, [("user", str(editor), "edit")], created_by=owner)
    repos.knowledge_acl_repo.delete_subject("user", str(editor))
    assert repos.knowledge_acl_repo.for_base(base.id) == []
