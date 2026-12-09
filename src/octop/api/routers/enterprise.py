"""Enterprise instance: the company's directory and who gets which resource.

Only on an enterprise instance (``OCTOP_BOT_ENTERPRISE=1``); 404 elsewhere. Departments and
members are read-only here. On a Lynxce-hosted instance they are edited in Lynxce's enterprise
space (``docs/octop-bot-enterprise.md`` §9); on a private deployment they come from LDAP
(``docs/ldap.md``, enterprise directory sync).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from octop.api.common.public_base import resolve_public_base
from octop.api.common.sso_cookie import set_sso_state_cookie
from octop.api.deps import current_user, get_server, require_permission
from octop.infra.agents.providers.resolved import list_resolved_models
from octop.infra.desktop import bot_enterprise_enabled, bot_enterprise_org_id
from octop.infra.enterprise import (
    app_login,
    directory,
    distribution,
    expert_library,
    ldap_directory,
    lynxce_app,
    policies,
    watermark,
)
from octop.infra.enterprise.license import license_enforced
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.groups import RESOURCE_EXPERT_TEMPLATE, RESOURCE_MODEL, model_resource_key
from octop.infra.users.identity import User
from octop.infra.users.permissions import ORG_PERMISSION_KEYS, user_has_permission

logger = logging.getLogger(__name__)
router = APIRouter()
_webhook_tasks: set[asyncio.Task[None]] = set()


def _enterprise_only() -> None:
    if not bot_enterprise_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)


class Department(BaseModel):
    department_id: str
    name: str
    parent_id: str | None = Field(None, description="Parent department; null for a root.")
    member_count: int = Field(description="Active members whose main department this is.")
    disabled: bool = Field(
        False, description="The directory no longer lists it (kept so rules naming it stay)."
    )


class MyEnterprise(BaseModel):
    organization_name: str | None = None
    department: Department | None = Field(None, description="My main department.")
    role: str = Field(description="My role template id, e.g. org_owner, org_admin or user.")
    role_name: str | None = None
    employment_status: str = Field(description="active, suspended or left.")
    manages: bool = Field(description="I hold at least one org.* permission.")
    watermark: bool = Field(False, description="Draw the watermark over the chat area.")
    watermark_label: str | None = Field(
        None, description="The watermark's name and account; clients add the time."
    )
    effective_policies: dict[str, Any] = Field(
        default_factory=dict, description="Company policies as they apply to me, by key."
    )
    directory: Literal["lynxce", "ldap"] = Field(
        "lynxce", description="Where departments come from: Lynxce, or LDAP (private deployment)."
    )


class Member(BaseModel):
    id: int
    username: str
    display_name: str | None = None
    role: str
    role_name: str | None = None
    department_id: str | None = None
    employment_status: str
    disabled: bool


class SyncResult(BaseModel):
    organization_name: str | None = None
    departments: int
    members: int = Field(
        description="Lynxce: members listed, signed in here or not. LDAP: accounts checked."
    )
    left: int = Field(default=0, description="LDAP: accounts this sync marked as left.")
    disabled_departments: int = Field(
        default=0, description="LDAP: departments this sync disabled."
    )


def _department(row: Any, counts: dict[str, int]) -> Department:
    return Department(
        department_id=row.department_id,
        name=row.name,
        parent_id=row.parent_id,
        member_count=counts.get(row.department_id, 0),
        disabled=row.disabled_at is not None,
    )


@router.get(
    "/me",
    summary="My place in the company",
    response_model=MyEnterprise,
    dependencies=[Depends(_enterprise_only)],
    description="The signed-in member's company, main department, role and whether they "
    "manage anything. Clients use it to show the enterprise badge and the management section.",
)
async def my_enterprise(
    user: User = Depends(current_user), server: Any = Depends(get_server)
) -> MyEnterprise:
    services = server.services
    row = await asyncio.to_thread(services.user_repo.get, user.id)
    if row is None:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    department = services.org_department_repo.get(row.department_id) if row.department_id else None
    counts = directory.department_member_counts(services) if department is not None else {}
    return MyEnterprise(
        organization_name=directory.organization_name(services),
        department=_department(department, counts) if department is not None else None,
        role=str(row.role),
        role_name=row.role_name,
        employment_status=row.employment_status,
        manages=any(user_has_permission(user, key) for key in ORG_PERMISSION_KEYS),
        watermark=watermark.watermark_enabled(services.repos),
        watermark_label=watermark.watermark_label(row.username, row.display_name),
        effective_policies=policies.member_values(services.repos, user.id),
        directory="ldap" if license_enforced() else "lynxce",
    )


@router.get(
    "/departments",
    summary="List the company's departments",
    response_model=list[Department],
    dependencies=[Depends(_enterprise_only)],
    description="The department tree as Lynxce last reported it, parents before children. "
    "Requires org.members.",
)
async def list_departments(
    _: Any = Depends(require_permission("org.members")), server: Any = Depends(get_server)
) -> list[Department]:
    services = server.services
    counts = await asyncio.to_thread(directory.department_member_counts, services)
    rows = await asyncio.to_thread(services.org_department_repo.list_all)
    return [_department(row, counts) for row in rows]


@router.get(
    "/members",
    summary="List the company's member accounts",
    response_model=list[Member],
    dependencies=[Depends(_enterprise_only)],
    description="Members who have signed in to this instance, with role, main department and "
    "employment status. The operator's administrator accounts are not listed. "
    "Requires org.members.",
)
async def list_members(
    _: Any = Depends(require_permission("org.members")), server: Any = Depends(get_server)
) -> list[Member]:
    rows = await asyncio.to_thread(directory.members, server.services)
    return [
        Member(
            id=row.id,
            username=row.username,
            display_name=row.display_name,
            role=str(row.role),
            role_name=row.role_name,
            department_id=row.department_id,
            employment_status=row.employment_status,
            disabled=bool(row.disabled),
        )
        for row in rows
    ]


@router.post(
    "/directory/sync",
    summary="Refresh departments and members from the company directory",
    response_model=SyncResult,
    dependencies=[Depends(_enterprise_only)],
    description="Lynxce-hosted instance: reads the company directory and applies it "
    "(departments, roles, main departments; members who left are disabled and signed out), "
    "with the company's Lynxce application when configured, otherwise through the caller's "
    "own Lynxce session. Private deployment: reads the LDAP directory (departments from OUs "
    "or groups; accounts gone or disabled there are marked left for handover). An LDAP sync "
    "that would mark at least half of the active accounts as left answers 409 "
    "`ENTERPRISE_DIRECTORY_MASS_LEAVE` without changing anything; repeat with `force=true` "
    "to apply it. Requires org.members.",
)
async def sync_directory(
    response: Response,
    force: bool = Query(False, description="LDAP: apply even a sync that offboards many."),
    user: User = Depends(require_permission("org.members")),
    server: Any = Depends(get_server),
) -> SyncResult:
    response.headers["Cache-Control"] = "no-store"
    if license_enforced():
        summary = await ldap_directory.sync(
            server.services, server.user_manager, actor=user.username, force=force
        )
        return SyncResult(
            departments=summary.departments,
            members=summary.members,
            left=summary.left,
            disabled_departments=summary.disabled_departments,
        )
    result = await directory.sync_now(server.services, server.user_manager, user.id)
    return SyncResult(
        organization_name=result.organization_name,
        departments=len(result.departments),
        members=len(result.members),
    )


@router.get(
    "/login",
    summary="Sign in with the company's Lynxce account (browser)",
    response_class=RedirectResponse,
    status_code=302,
    description="Public. Opens a member's sign-in through the company's Lynxce application: "
    "redirects to Lynxce's authorization page (PKCE, state cookie). Lynxce returns to "
    "`/api/auth/oidc/callback`, which sends a web sign-in to `/login/oidc/complete#code=…` and an "
    "app sign-in (`client=app`, from the iOS/Android system browser sheet) to "
    "`octop-bot://enterprise-login#code=…`; exchange that one-time code at "
    "`POST /api/auth/oidc/exchange`. 404 unless the instance has the company's application.",
)
async def enterprise_login(
    request: Request,
    redirect: str | None = Query(None, description="Dashboard path to open after a web sign-in."),
    client: Literal["web", "app"] = Query("web", description="app: the iOS/Android app."),
    server: Any = Depends(get_server),
) -> RedirectResponse:
    if not app_login.available():
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    url, state = await asyncio.to_thread(
        app_login.start,
        server.services,
        public_base=resolve_public_base(request),
        redirect_after=redirect,
        native=client == "app",
    )
    response = RedirectResponse(url, status_code=302)
    response.headers["Cache-Control"] = "no-store"
    set_sso_state_cookie(response, request, state)
    return response


class WebhookAck(BaseModel):
    received: bool = Field(description="True when the event will be applied; false when ignored.")


async def _apply_event(server: Any, event: lynxce_app.Event) -> None:
    try:
        if event.type == lynxce_app.DEPARTMENTS_EVENT:
            await directory.sync_from_app(server.services, server.user_manager)
        elif event.account_id is not None:
            await directory.apply_member_change(
                server.services, server.user_manager, event.account_id
            )
    except Exception:  # noqa: BLE001 - the 15-minute reconcile applies it instead
        logger.exception("Lynxce webhook %s (%s) not applied", event.id, event.type)


@router.post(
    "/directory/webhook",
    summary="Lynxce member-change webhook",
    response_model=WebhookAck,
    status_code=202,
    dependencies=[Depends(_enterprise_only)],
    description="Called by Lynxce, not by people: signed with the company application's "
    "webhook secret (`X-Lynxce-Signature: t=…,v1=…`, HMAC-SHA256 over `<t>.<body>`, five "
    "minutes either side). Member events read that member back from Lynxce and apply what it "
    "says now; `org.departments.changed` reloads the directory. Applied in the background after "
    "the 202; the 15-minute reconcile catches anything that fails. 401 on a bad signature, 502 "
    "before provisioning set the secret.",
)
async def directory_webhook(request: Request, server: Any = Depends(get_server)) -> WebhookAck:
    secret = lynxce_app.webhook_secret()
    if secret is None:
        # Not provisioned yet: a 5xx makes Lynxce retry later.
        raise OctopError.localized(ErrorCode.ENTERPRISE_DIRECTORY_UNAVAILABLE)
    body = await request.body()
    if not lynxce_app.verify_signature(secret, request.headers.get("X-Lynxce-Signature"), body):
        raise OctopError(ErrorCode.AUTH_FAILED, "bad webhook signature")
    event = lynxce_app.parse_event(body)
    creds = lynxce_app.credentials()
    if (
        event is None
        or event.organization_id != bot_enterprise_org_id()
        or (creds is not None and event.app_id not in (None, creds.client_id))
    ):
        # Signed but not for this company or not understood: acknowledge so Lynxce stops
        # retrying; the reconcile is the record anyway.
        logger.warning("Lynxce webhook ignored: %s", event.type if event else "unreadable body")
        return WebhookAck(received=False)
    if event.type != lynxce_app.DEPARTMENTS_EVENT and event.type not in lynxce_app.MEMBER_EVENTS:
        return WebhookAck(received=False)
    task = asyncio.create_task(_apply_event(server, event))
    _webhook_tasks.add(task)
    task.add_done_callback(_webhook_tasks.discard)
    return WebhookAck(received=True)


class AssignmentRule(BaseModel):
    subject_type: str = Field(description="org, department, group, role or user.")
    subject_id: str = Field(
        "",
        max_length=128,
        description="Department or group id, role name or user id; empty for org.",
    )
    mode: str = Field(description="available, default, required or denied.")
    include_children: bool = Field(True, description="Departments: also their sub-departments.")


class AssignmentsBody(BaseModel):
    resource_type: str = Field(description="model, expert, knowledge_base, skill_package, …")
    resource_key: str = Field(min_length=1, max_length=512)
    rules: list[AssignmentRule] = Field(
        default_factory=list,
        description="Every rule of the resource; an empty list opens it to everyone again.",
    )


class PreviewBody(BaseModel):
    resource_type: str
    rules: list[AssignmentRule] = Field(default_factory=list)


class AssignmentPreview(BaseModel):
    total: int = Field(0, description="Active members counted (administrators excluded).")
    open: int = Field(0, description="No rule names them; the resource stays open to them.")
    hidden: int = Field(0, description="They cannot see the resource.")
    available: int = 0
    default: int = 0
    required: int = 0


class EnterpriseModel(BaseModel):
    key: str = Field(description="provider/model, the key its rules use.")
    provider_name: str
    model: str
    name: str
    rules: list[AssignmentRule]


def _rules(body: list[AssignmentRule]) -> list[distribution.Rule]:
    return [
        distribution.Rule(r.subject_type, r.subject_id, r.mode, r.include_children) for r in body
    ]


def _out(rules: list[distribution.Rule]) -> list[AssignmentRule]:
    return [
        AssignmentRule(
            subject_type=r.subject_type,
            subject_id=r.subject_id,
            mode=r.mode,
            include_children=r.include_children,
        )
        for r in rules
    ]


def _require_distribution(user: User, resource_type: str) -> None:
    key = distribution.PERMISSION_FOR_TYPE.get(resource_type)
    if key is None:
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, "unknown resource type", status=400)
    if not user_has_permission(user, key):
        raise OctopError(ErrorCode.FORBIDDEN, "permission required", details={"permission": key})


@router.get(
    "/assignments",
    summary="Read one resource's distribution rules",
    response_model=list[AssignmentRule],
    dependencies=[Depends(_enterprise_only)],
    description="Who gets the resource and how. Requires the org.* permission of its type "
    "(org.models for models, org.bots for experts, …).",
)
async def get_assignments(
    resource_type: str,
    resource_key: str,
    user: User = Depends(current_user),
    server: Any = Depends(get_server),
) -> list[AssignmentRule]:
    _require_distribution(user, resource_type)
    rows = await asyncio.to_thread(
        server.services.org_assignment_repo.for_resource, resource_type, resource_key
    )
    return _out(distribution.rules_of(rows))


@router.put(
    "/assignments",
    summary="Replace one resource's distribution rules",
    response_model=list[AssignmentRule],
    dependencies=[Depends(_enterprise_only)],
    description="Replaces all rules of the resource. Every named department, group, role and "
    "member must exist. Requires the org.* permission of its type.",
)
async def put_assignments(
    body: AssignmentsBody,
    user: User = Depends(current_user),
    server: Any = Depends(get_server),
) -> list[AssignmentRule]:
    _require_distribution(user, body.resource_type)
    saved = await asyncio.to_thread(
        distribution.save_rules,
        server.services.repos,
        body.resource_type,
        body.resource_key,
        _rules(body.rules),
        by=user.id,
    )
    return _out(saved)


@router.post(
    "/assignments/preview",
    summary="Preview whom distribution rules reach",
    response_model=AssignmentPreview,
    dependencies=[Depends(_enterprise_only)],
    description="Counts the company's active members by the mode they would get, before the "
    "rules are saved. Requires the org.* permission of the resource type.",
)
async def preview_assignments(
    body: PreviewBody,
    user: User = Depends(current_user),
    server: Any = Depends(get_server),
) -> AssignmentPreview:
    _require_distribution(user, body.resource_type)
    repos = server.services.repos

    def run() -> dict[str, int]:
        return distribution.preview(
            repos, distribution.check_rules(repos, body.resource_type, _rules(body.rules))
        )

    return AssignmentPreview(**await asyncio.to_thread(run))


@router.get(
    "/models",
    summary="List models with their distribution rules",
    response_model=list[EnterpriseModel],
    dependencies=[Depends(_enterprise_only)],
    description="Every enabled chat model of this instance and who may use it. A model without "
    "rules is open to every member. Requires org.models.",
)
async def list_enterprise_models(
    _: Any = Depends(require_permission("org.models")), server: Any = Depends(get_server)
) -> list[EnterpriseModel]:
    services = server.services

    def run() -> list[EnterpriseModel]:
        rules = services.org_assignment_repo.by_resource(RESOURCE_MODEL)
        out = []
        for item in list_resolved_models(services.provider_repo.list_all()):
            key = model_resource_key(str(item["provider_name"]), str(item["model"]))
            out.append(
                EnterpriseModel(
                    key=key,
                    provider_name=str(item["provider_name"]),
                    model=str(item["model"]),
                    name=str(item["name"]),
                    rules=_out(distribution.rules_of(rules.get(key, []))),
                )
            )
        return out

    return await asyncio.to_thread(run)


class EnterpriseExpert(BaseModel):
    id: str = Field(description="published_expert_id, the key its rules use.")
    name: str
    description: str
    version: int = Field(description="Bumped each time the template is republished.")
    locked_fields: list[str] = Field(
        description="Parts of a Bot made from it that its member cannot change: persona, skills."
    )
    rules: list[AssignmentRule]
    installed: int = Field(description="Members' Bots made from this template that still exist.")
    current: int = Field(description="Of those, how many carry the current version.")


class LocksBody(BaseModel):
    locked_fields: list[Literal["persona", "skills"]] = Field(max_length=2)


class PushResult(BaseModel):
    updated: int = Field(description="Bots that took the locked parts of the current version.")
    installed: int = Field(description="Bots made for members who should have one but did not.")


def _expert(services: Any, row: Any, rules: list[Any]) -> EnterpriseExpert:
    kept = [
        i
        for i in services.org_install_repo.for_resource(RESOURCE_EXPERT_TEMPLATE, row.id)
        if not i.removed and i.agent_id
    ]
    return EnterpriseExpert(
        id=row.id,
        name=row.name,
        description=row.description,
        version=row.version,
        locked_fields=sorted(row.locked_fields),
        rules=_out(distribution.rules_of(rules)),
        installed=len(kept),
        current=sum(1 for i in kept if i.version >= row.version),
    )


def _template(services: Any, expert_id: str) -> Any:
    row = services.published_expert_repo.get(expert_id)
    if row is None:
        raise OctopError(ErrorCode.NOT_FOUND, f"published expert {expert_id!r} not found")
    return row


@router.get(
    "/experts",
    summary="List company Bot templates with their distribution",
    response_model=list[EnterpriseExpert],
    dependencies=[Depends(_enterprise_only)],
    description="Every published Bot template, who gets it, what is locked, and how many "
    "members' Bots carry its current version. Requires org.bots.",
)
async def list_enterprise_experts(
    _: Any = Depends(require_permission("org.bots")), server: Any = Depends(get_server)
) -> list[EnterpriseExpert]:
    services = server.services

    def run() -> list[EnterpriseExpert]:
        rules = services.org_assignment_repo.by_resource(RESOURCE_EXPERT_TEMPLATE)
        return [
            _expert(services, row, rules.get(row.id, []))
            for row in services.published_expert_repo.list_all()
        ]

    return await asyncio.to_thread(run)


@router.put(
    "/experts/{expert_id}/locks",
    summary="Choose what members cannot change in a company Bot",
    response_model=EnterpriseExpert,
    dependencies=[Depends(_enterprise_only)],
    description="Locked parts of Bots made from this template refuse member edits; a push "
    "brings them up to the template's current version. Requires org.bots.",
)
async def set_enterprise_expert_locks(
    expert_id: str,
    body: LocksBody,
    user: User = Depends(require_permission("org.bots")),
    server: Any = Depends(get_server),
) -> EnterpriseExpert:
    services = server.services
    row = _template(services, expert_id)
    services.published_expert_repo.set_locked_fields(row.id, list(body.locked_fields))
    services.audit_repo.write(
        actor=user.username,
        action="enterprise.expert.locks",
        target=row.id,
        payload=json.dumps({"locked_fields": sorted(set(body.locked_fields))}),
    )
    rules = services.org_assignment_repo.for_resource(RESOURCE_EXPERT_TEMPLATE, row.id)
    return _expert(services, _template(services, row.id), rules)


@router.post(
    "/experts/{expert_id}/push",
    summary="Push a company Bot template to members now",
    response_model=PushResult,
    dependencies=[Depends(_enterprise_only)],
    description="Brings the template's locked parts into members' Bots that carry an older "
    "version, and makes the Bot for members whose rules give it to them by default but who "
    "do not have it yet. Requires org.bots.",
)
async def push_enterprise_expert(
    expert_id: str,
    user: User = Depends(require_permission("org.bots")),
    server: Any = Depends(get_server),
) -> PushResult:
    services = server.services
    assert server.app_runtime is not None
    registry = server.app_runtime.agent_registry
    row = _template(services, expert_id)
    updated = await expert_library.push_template(services, registry, row.id)
    installed = await expert_library.install_for_members(
        services, registry, server.user_manager, only=row.id
    )
    services.audit_repo.write(
        actor=user.username,
        action="enterprise.expert.push",
        target=row.id,
        payload=json.dumps({"version": row.version, "updated": updated, "installed": installed}),
    )
    return PushResult(updated=updated, installed=installed)
