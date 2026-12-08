"""Enterprise instance: company knowledge bases (``docs/octop-bot-enterprise.md`` §7.3).

The company's knowledge bases are the shared ones. Who reads each is set with the distribution
rules (``/api/enterprise/assignments`` with ``resource_type=knowledge_base``); here a manager
names who may also edit or manage it, and whether readers may open the files at all.
Only on an enterprise instance; requires ``org.knowledge``.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from octop.api.deps import get_server, require_permission
from octop.api.routers.enterprise import AssignmentRule, _enterprise_only, _out
from octop.infra.enterprise import distribution
from octop.infra.enterprise import knowledge as company_knowledge
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.groups import RESOURCE_KNOWLEDGE_BASE
from octop.infra.users.identity import User

router = APIRouter()
_PERMISSION = "org.knowledge"


class KnowledgeGrant(BaseModel):
    subject_type: str = Field(description="org, department, group, role or user.")
    subject_id: str = Field(
        "", max_length=128, description="Department or group id, role name or user id."
    )
    permission: Literal["edit", "manage"] = Field(
        description="edit: upload, rename, folders, reindex. manage: also settings and grants."
    )


class EnterpriseKnowledgeBase(BaseModel):
    id: str
    name: str
    description: str
    owner_user_id: int
    doc_count: int
    member_file_access: str = Field(description="download or cite_only.")
    rules: list[AssignmentRule] = Field(description="Who reads it: its distribution rules.")
    grants: list[KnowledgeGrant] = Field(description="Who may also edit or manage it.")


class GrantsBody(BaseModel):
    grants: list[KnowledgeGrant] = Field(max_length=company_knowledge.MAX_GRANTS)


class FileAccessBody(BaseModel):
    member_file_access: Literal["download", "cite_only"]


def _base(services: Any, kb_id: str) -> Any:
    base = services.knowledge_repo.get_base(kb_id)
    if base is None or not base.shared:
        # Private bases are their owner's business, not the company's.
        raise OctopError.localized(ErrorCode.KNOWLEDGE_NOT_FOUND)
    return base


def _view(services: Any, base: Any, rules: list[Any] | None = None) -> EnterpriseKnowledgeBase:
    if rules is None:
        rules = services.org_assignment_repo.for_resource(RESOURCE_KNOWLEDGE_BASE, base.id)
    return EnterpriseKnowledgeBase(
        id=base.id,
        name=base.name,
        description=base.description,
        owner_user_id=base.owner_user_id,
        doc_count=base.doc_count,
        member_file_access=base.member_file_access,
        rules=_out(distribution.rules_of(rules)),
        grants=[
            KnowledgeGrant(
                subject_type=g.subject_type, subject_id=g.subject_id, permission=g.permission
            )
            for g in services.knowledge_acl_repo.for_base(base.id)
        ],
    )


@router.get(
    "/knowledge",
    summary="List the company's knowledge bases",
    response_model=list[EnterpriseKnowledgeBase],
    dependencies=[Depends(_enterprise_only)],
    description="Shared knowledge bases with their reading rules, editors and file access. "
    "Requires org.knowledge.",
)
async def list_company_knowledge(
    _user: User = Depends(require_permission(_PERMISSION)),
    server: Any = Depends(get_server),
) -> list[EnterpriseKnowledgeBase]:
    services = server.services

    def load() -> list[EnterpriseKnowledgeBase]:
        rules = services.org_assignment_repo.by_resource(RESOURCE_KNOWLEDGE_BASE)
        return [
            _view(services, base, rules.get(base.id, []))
            for base in services.knowledge_repo.list_all()
            if base.shared
        ]

    return await asyncio.to_thread(load)


@router.put(
    "/knowledge/{kb_id}/grants",
    summary="Replace who may edit or manage a company knowledge base",
    response_model=EnterpriseKnowledgeBase,
    dependencies=[Depends(_enterprise_only)],
    description="Replaces every grant. Each department, group, role and member must exist; a "
    "department grant reaches its sub-departments. Requires org.knowledge.",
)
async def put_knowledge_grants(
    kb_id: str,
    body: GrantsBody,
    user: User = Depends(require_permission(_PERMISSION)),
    server: Any = Depends(get_server),
) -> EnterpriseKnowledgeBase:
    services = server.services

    def save() -> EnterpriseKnowledgeBase:
        base = _base(services, kb_id)
        grants = company_knowledge.check_grants(
            services.repos,
            [
                company_knowledge.Grant(g.subject_type, g.subject_id, g.permission)
                for g in body.grants
            ],
        )
        services.knowledge_acl_repo.replace(
            base.id,
            [(g.subject_type, g.subject_id, g.permission) for g in grants],
            created_by=user.id,
        )
        services.audit_repo.write(
            actor=user.username,
            action="enterprise.knowledge.grants",
            target=base.id,
            payload=json.dumps([[g.subject_type, g.subject_id, g.permission] for g in grants]),
        )
        return _view(services, base)

    return await asyncio.to_thread(save)


@router.put(
    "/knowledge/{kb_id}/file-access",
    summary="Set whether readers may open a company knowledge base's files",
    response_model=EnterpriseKnowledgeBase,
    dependencies=[Depends(_enterprise_only)],
    description="cite_only: readers who cannot edit get search passages and their source "
    "only, never the original file, its full text or its chunk list. Requires org.knowledge.",
)
async def put_knowledge_file_access(
    kb_id: str,
    body: FileAccessBody,
    user: User = Depends(require_permission(_PERMISSION)),
    server: Any = Depends(get_server),
) -> EnterpriseKnowledgeBase:
    services = server.services

    def save() -> EnterpriseKnowledgeBase:
        base = _base(services, kb_id)
        services.knowledge_repo.update_base(base.id, member_file_access=body.member_file_access)
        services.audit_repo.write(
            actor=user.username,
            action="enterprise.knowledge.file_access",
            target=base.id,
            payload=json.dumps({"member_file_access": body.member_file_access}),
        )
        return _view(services, _base(services, kb_id))

    return await asyncio.to_thread(save)
