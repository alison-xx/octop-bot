"""Enterprise instance: company policies (``docs/octop-bot-enterprise.md`` §7.6).

Policies are set per scope (the whole company, a department, a user group, a role or one
member) and resolved per member by ``infra/enterprise/policies.py``. Every route needs
``org.policies`` and exists only on an enterprise instance. The server enforces each policy;
``/api/enterprise/me`` only tells clients what to hide.
"""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from octop.api.deps import get_server, require_permission
from octop.infra.desktop import bot_cloud_enabled, bot_enterprise_enabled
from octop.infra.enterprise import computer_policy, policies
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User

router = APIRouter()

ScopeType = Literal["org", "department", "group", "role", "user"]


def _enterprise_only() -> None:
    if not bot_enterprise_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)


class PolicyKeyInfo(BaseModel):
    key: str = Field(description="Policy key, e.g. bots.max or exec.local_ceiling.")
    type: Literal["bool", "int", "enum", "list"]
    default: Any = Field(description="The value for members when no scope sets the key.")
    ceiling: bool = Field(description="Narrower scopes may only make the value stricter.")
    org_only: bool = Field(description="Only the whole company sets this key.")
    options: list[str] = Field(description="For enum keys: every value, strictest first.")
    minimum: int | None = None
    maximum: int | None = Field(None, description="For int keys; null values mean no limit.")


class PolicyEntry(BaseModel):
    key: str
    value: Any = Field(description="JSON value; its shape depends on the key's type.")
    locked: bool = Field(False, description="Narrower scopes cannot change this key.")


class ScopePolicies(BaseModel):
    scope_type: ScopeType
    scope_id: str = Field(description="Empty for the whole company.")
    policies: list[PolicyEntry]


class ScopePoliciesBody(BaseModel):
    policies: list[PolicyEntry] = Field(
        max_length=100, description="All of the scope's policies; keys left out are cleared."
    )


class ScopeSummary(BaseModel):
    scope_type: ScopeType
    scope_id: str
    count: int = Field(description="How many keys this scope sets.")


class EffectivePolicy(BaseModel):
    key: str
    value: Any
    source_type: str | None = Field(
        None, description="The scope that decided the value; null when it is the default."
    )
    source_id: str | None = None
    locked_by: str | None = Field(
        None, description="`scope_type:scope_id` of a locked row narrower scopes cannot change."
    )


class EffectivePolicies(BaseModel):
    user_id: int
    applies: bool = Field(
        description="False for the operator's admin accounts, which policies do not bind."
    )
    policies: list[EffectivePolicy]


_manage = require_permission("org.policies")


@router.get(
    "/policies/catalog",
    summary="List the policy keys",
    response_model=list[PolicyKeyInfo],
    dependencies=[Depends(_enterprise_only), Depends(_manage)],
    description="Every key the server enforces, with its type, default and limits. "
    "Requires org.policies.",
)
async def policy_catalog() -> list[PolicyKeyInfo]:
    return [PolicyKeyInfo(**item) for item in policies.catalog()]


@router.get(
    "/policies/scopes",
    summary="List the scopes that set policies",
    response_model=list[ScopeSummary],
    dependencies=[Depends(_enterprise_only), Depends(_manage)],
    description="Requires org.policies.",
)
async def policy_scopes(server: Any = Depends(get_server)) -> list[ScopeSummary]:
    rows = await asyncio.to_thread(server.services.org_policy_repo.scopes)
    return [ScopeSummary(scope_type=kind, scope_id=sid, count=n) for kind, sid, n in rows]


@router.get(
    "/policies",
    summary="Read one scope's policies",
    response_model=ScopePolicies,
    dependencies=[Depends(_enterprise_only), Depends(_manage)],
    description="Requires org.policies.",
)
async def get_policies(
    scope_type: ScopeType = Query(...),
    scope_id: str = Query("", max_length=200),
    server: Any = Depends(get_server),
) -> ScopePolicies:
    sid = "" if scope_type == "org" else scope_id.strip()
    rows = await asyncio.to_thread(server.services.org_policy_repo.for_scope, scope_type, sid)
    return ScopePolicies(
        scope_type=scope_type,
        scope_id=sid,
        policies=[
            PolicyEntry(key=e.key, value=e.value, locked=e.locked)
            for e in policies.entries_of(rows)
        ],
    )


@router.put(
    "/policies",
    summary="Replace one scope's policies",
    response_model=ScopePolicies,
    dependencies=[Depends(_enterprise_only)],
    description="The body is all of the scope's policies: keys left out are cleared and fall "
    "back to wider scopes. The scope must exist and every value must fit its key. Audited as "
    "enterprise.policies.update. Requires org.policies.",
)
async def put_policies(
    body: ScopePoliciesBody,
    scope_type: ScopeType = Query(...),
    scope_id: str = Query("", max_length=200),
    user: User = Depends(_manage),
    server: Any = Depends(get_server),
) -> ScopePolicies:
    entries = [policies.Entry(p.key, p.value, p.locked) for p in body.policies]
    cleaned = await asyncio.to_thread(
        policies.save_scope,
        server.services.repos,
        scope_type,
        scope_id,
        entries,
        by=user.id,
        actor=user.username,
    )
    return ScopePolicies(
        scope_type=scope_type,
        scope_id="" if scope_type == "org" else scope_id.strip(),
        policies=[PolicyEntry(key=e.key, value=e.value, locked=e.locked) for e in cleaned],
    )


@router.get(
    "/policies/effective/{user_id}",
    summary="A member's effective policies",
    response_model=EffectivePolicies,
    dependencies=[Depends(_enterprise_only), Depends(_manage)],
    description="Every key as it applies to one member, with the scope that decided it. "
    "Requires org.policies.",
)
async def effective_policies(user_id: int, server: Any = Depends(get_server)) -> EffectivePolicies:
    repos = server.services.repos

    def run() -> EffectivePolicies:
        if repos.user_repo.get(user_id) is None:
            raise OctopError.localized(ErrorCode.NOT_FOUND)
        resolved = policies.effective(repos, user_id)
        return EffectivePolicies(
            user_id=user_id,
            applies=policies.applies(repos, user_id),
            policies=[
                EffectivePolicy(
                    key=item.key,
                    value=item.value,
                    source_type=item.source_type,
                    source_id=item.source_id,
                    locked_by=":".join(item.locked_by) if item.locked_by else None,
                )
                for item in resolved.values()
            ],
        )

    return await asyncio.to_thread(run)


# ---------------------------------------------------------------- members' cloud computers

_computers = require_permission("org.computers")


class MemberComputerInfo(BaseModel):
    agent_id: str
    bot_name: str
    user_id: int
    username: str
    state: Literal["running", "paused", "none"] = Field(
        description="`none`: set up, but no instance right now."
    )
    spec: str
    running_since: float | None = Field(None, description="Unix time; null unless running.")


class ComputerBatch(BaseModel):
    agent_ids: list[str] = Field(min_length=1, max_length=computer_policy.MAX_BULK)


class ComputerBatchResult(BaseModel):
    done: list[str]
    failed: list[str] = Field(description="Not a member's computer, or the provider refused.")


def _computer_manager(server: Any) -> Any:
    from octop.infra.cloud.computers.manager import computer_manager  # noqa: PLC0415

    return computer_manager(server.services) if bot_cloud_enabled() else None


@router.get(
    "/computers",
    summary="List members' cloud computers",
    response_model=list[MemberComputerInfo],
    dependencies=[Depends(_enterprise_only), Depends(_computers)],
    description="Every member's cloud computer, running ones first. Requires org.computers.",
)
async def list_computers(server: Any = Depends(get_server)) -> list[MemberComputerInfo]:
    def run() -> list[MemberComputerInfo]:
        manager = _computer_manager(server)
        if manager is None:
            return []
        return [
            MemberComputerInfo(**vars(c))
            for c in computer_policy.member_computers(server.services.repos, manager)
        ]

    return await asyncio.to_thread(run)


async def _batch(server: Any, user: User, action: str, body: ComputerBatch) -> ComputerBatchResult:
    def run() -> ComputerBatchResult:
        manager = _computer_manager(server)
        if manager is None:
            return ComputerBatchResult(done=[], failed=list(dict.fromkeys(body.agent_ids)))
        done, failed = computer_policy.bulk(
            server.services.repos, manager, action, body.agent_ids, actor=user.username
        )
        return ComputerBatchResult(done=done, failed=failed)

    return await asyncio.to_thread(run)


@router.post(
    "/computers/pause",
    summary="Pause members' cloud computers",
    response_model=ComputerBatchResult,
    dependencies=[Depends(_enterprise_only)],
    description="Pauses each listed computer; files stay and the Bot resumes it on next use. "
    "Audited as enterprise.computers.pause. Requires org.computers.",
)
async def pause_computers(
    body: ComputerBatch, user: User = Depends(_computers), server: Any = Depends(get_server)
) -> ComputerBatchResult:
    return await _batch(server, user, "pause", body)


@router.post(
    "/computers/delete",
    summary="Delete members' cloud computers",
    response_model=ComputerBatchResult,
    dependencies=[Depends(_enterprise_only)],
    description="Deletes each listed computer and its files for good; the Bot gets a new one "
    "on its next use if policy allows. Audited as enterprise.computers.delete. Requires "
    "org.computers.",
)
async def delete_computers(
    body: ComputerBatch, user: User = Depends(_computers), server: Any = Depends(get_server)
) -> ComputerBatchResult:
    return await _batch(server, user, "delete", body)
