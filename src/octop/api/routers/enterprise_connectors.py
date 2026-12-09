"""Enterprise instance: company connectors (``docs/octop-bot-enterprise.md`` §7.4).

A manager connects a connector with the company's credentials on their own connector page,
then hands it to the company here and sets who gets it. Members use a company connector
through this instance; no response here or on the member-facing connector API carries its
credentials. Only on an enterprise instance; requires ``org.connectors``.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from octop.api.deps import get_server, require_permission
from octop.api.routers.connectors import _schedule_connector_reload
from octop.api.routers.enterprise import AssignmentRule, _enterprise_only, _out, _rules
from octop.infra.connectors.custom_mcp import is_custom_mcp_kind
from octop.infra.enterprise import connectors as company
from octop.infra.enterprise import distribution
from octop.infra.users.groups import RESOURCE_CONNECTOR
from octop.infra.users.identity import User

router = APIRouter()


class EnterpriseConnector(BaseModel):
    instance_id: str
    kind: str
    display_name: str
    status: str = Field(description="active or disabled.")
    has_credentials: bool = Field(description="Connected; the credentials themselves stay here.")
    maintainer_user_id: int = Field(description="Who re-authorizes it on their connector page.")
    maintainer_name: str | None = None
    rules: list[AssignmentRule] = Field(
        description="Who gets it. With no available/default/required rule nobody does."
    )


class AdoptableConnector(BaseModel):
    instance_id: str
    kind: str
    display_name: str
    status: str
    has_credentials: bool


class EnterpriseConnectors(BaseModel):
    connectors: list[EnterpriseConnector]
    mine: list[AdoptableConnector] = Field(
        description="My own connectors that I can hand to the company."
    )


class AdoptBody(BaseModel):
    instance_id: str = Field(min_length=1, max_length=128)


class RulesBody(BaseModel):
    rules: list[AssignmentRule] = Field(default_factory=list, max_length=distribution.MAX_RULES)


class PatchBody(BaseModel):
    enabled: bool | None = Field(None, description="Pause or resume it for everyone.")
    maintainer_user_id: int | None = Field(
        None, description="Another active member who holds org.connectors."
    )


def _view(services: Any, row: Any, rules: list[Any] | None = None) -> EnterpriseConnector:
    if rules is None:
        rules = services.org_assignment_repo.for_resource(RESOURCE_CONNECTOR, row.instance_id)
    maintainer = services.repos.user_repo.get(row.user_id)
    return EnterpriseConnector(
        instance_id=row.instance_id,
        kind=row.kind,
        display_name=row.display_name,
        status=row.status,
        has_credentials=row.has_credentials,
        maintainer_user_id=row.user_id,
        maintainer_name=(maintainer.display_name or maintainer.username) if maintainer else None,
        rules=_out(distribution.rules_of(rules)),
    )


def _reload(server: Any, user: User) -> None:
    # Members who gained or lost it load the change on their next turn.
    _schedule_connector_reload(server, user.id, all_users=True)


@router.get(
    "/connectors",
    summary="List the company's connectors",
    response_model=EnterpriseConnectors,
    dependencies=[Depends(_enterprise_only)],
    description="Company connectors with who gets them, and my own connectors that I can "
    "hand to the company. No credentials. Requires org.connectors.",
)
async def list_company_connectors(
    user: User = Depends(require_permission(company.PERMISSION)),
    server: Any = Depends(get_server),
) -> EnterpriseConnectors:
    services = server.services

    def load() -> EnterpriseConnectors:
        repo = services.repos.connector_repo
        rules = services.org_assignment_repo.by_resource(RESOURCE_CONNECTOR)
        return EnterpriseConnectors(
            connectors=[
                _view(services, row, rules.get(row.instance_id, []))
                for row in repo.list_org_owned()
            ],
            mine=[
                AdoptableConnector(
                    instance_id=row.instance_id,
                    kind=row.kind,
                    display_name=row.display_name,
                    status=row.status,
                    has_credentials=row.has_credentials,
                )
                for row in repo.list_by_user(user.id)
                if not row.org_owned and not is_custom_mcp_kind(row.kind)
            ],
        )

    return await asyncio.to_thread(load)


@router.post(
    "/connectors",
    summary="Hand one of my connectors to the company",
    response_model=EnterpriseConnector,
    dependencies=[Depends(_enterprise_only)],
    description="The connector becomes the company's and is hidden from members until rules "
    "give it to them. I stay its maintainer. Custom MCP servers are not supported yet. "
    "Requires org.connectors.",
)
async def adopt_connector(
    body: AdoptBody,
    user: User = Depends(require_permission(company.PERMISSION)),
    server: Any = Depends(get_server),
) -> EnterpriseConnector:
    services = server.services
    row = await asyncio.to_thread(company.adopt, services, user, body.instance_id)
    _reload(server, user)
    return await asyncio.to_thread(_view, services, row)


@router.put(
    "/connectors/{instance_id}/rules",
    summary="Replace who gets a company connector",
    response_model=EnterpriseConnector,
    dependencies=[Depends(_enterprise_only)],
    description="default: attached to members' turns unless they pick connectors themselves. "
    "required: attached to every turn of every Bot of theirs. available: they may pick it. "
    "denied: hidden. Nobody gets it without an available, default or required rule. "
    "Requires org.connectors.",
)
async def put_connector_rules(
    instance_id: str,
    body: RulesBody,
    user: User = Depends(require_permission(company.PERMISSION)),
    server: Any = Depends(get_server),
) -> EnterpriseConnector:
    services = server.services

    def save() -> EnterpriseConnector:
        company.save_rules(services, user, instance_id, _rules(body.rules))
        return _view(services, services.repos.connector_repo.get(instance_id))

    view = await asyncio.to_thread(save)
    _reload(server, user)
    return view


@router.patch(
    "/connectors/{instance_id}",
    summary="Pause a company connector or change its maintainer",
    response_model=EnterpriseConnector,
    dependencies=[Depends(_enterprise_only)],
    description="Requires org.connectors. A new maintainer must be an active member who holds "
    "org.connectors.",
)
async def patch_company_connector(
    instance_id: str,
    body: PatchBody,
    user: User = Depends(require_permission(company.PERMISSION)),
    server: Any = Depends(get_server),
) -> EnterpriseConnector:
    services = server.services

    def save() -> EnterpriseConnector:
        row = None
        if body.maintainer_user_id is not None:
            row = company.set_maintainer(services, user, instance_id, body.maintainer_user_id)
        if body.enabled is not None:
            row = company.set_enabled(services, user, instance_id, body.enabled)
        if row is None:
            row = company.company_connector(services.repos, instance_id)
        return _view(services, row)

    view = await asyncio.to_thread(save)
    _reload(server, user)
    return view


@router.delete(
    "/connectors/{instance_id}",
    summary="Give a company connector back to its maintainer",
    response_model=EnterpriseConnector,
    dependencies=[Depends(_enterprise_only)],
    description="It becomes the maintainer's private connector again and its rules are "
    "removed, so members lose it. Delete it from the maintainer's connector page. "
    "Requires org.connectors.",
)
async def release_connector(
    instance_id: str,
    user: User = Depends(require_permission(company.PERMISSION)),
    server: Any = Depends(get_server),
) -> EnterpriseConnector:
    services = server.services

    def save() -> EnterpriseConnector:
        row = company.release(services, user, instance_id)
        return _view(services, row, [])

    view = await asyncio.to_thread(save)
    _reload(server, user)
    return view
