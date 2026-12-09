"""Company connectors (``docs/octop-bot-enterprise.md`` §7.4, §12).

An administrator connects a connector with the company's credentials on their own connector
page, then hands it to the company. From then on it is ``org_owned``:

- members get it only through distribution rules (``org_assignments``, type ``connector``);
  with no ``available`` / ``default`` / ``required`` rule nobody but its maintainer sees it;
- ``default`` attaches it to a member's turns unless they pick connectors themselves, and
  ``required`` attaches it to every turn of every Bot of theirs;
- members use it through the instance and never read its credentials: only the maintainer
  (``connectors.user_id``) may open, test or re-authorize it, as before.

``default`` / ``required`` act only on company connectors. A rule on a member's own shared
connector can still narrow who sees it, but never pushes it to anyone (§12: what the company
hands out must be the company's).
"""

from __future__ import annotations

import json
from typing import Any

from octop.infra.connectors.custom_mcp import is_custom_mcp_kind
from octop.infra.enterprise import distribution
from octop.infra.enterprise.assignments import MODE_DEFAULT, MODE_REQUIRED
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.groups import RESOURCE_CONNECTOR
from octop.infra.users.identity import User
from octop.infra.users.permissions import user_has_permission

PERMISSION = "org.connectors"


def turn_modes(repos: Any, user_id: int, rows: list[Any]) -> dict[str, str]:
    """``mcp_server_name`` → ``default`` / ``required`` for the company connectors among
    *rows* (the member's visible connectors) that are active and connected."""
    company = [
        row
        for row in rows
        if getattr(row, "org_owned", False) and row.status == "active" and row.has_credentials
    ]
    if not company:
        return {}
    modes = distribution.modes_for(repos, user_id, RESOURCE_CONNECTOR)
    out: dict[str, str] = {}
    for row in company:
        mode = modes.get(row.instance_id)
        if mode in (MODE_DEFAULT, MODE_REQUIRED):
            out[row.mcp_server_name] = mode
    return out


def company_connector(repos: Any, instance_id: str) -> Any:
    row = repos.connector_repo.get(instance_id)
    if row is None or not row.org_owned:
        raise OctopError(ErrorCode.CONNECTOR_NOT_FOUND, f"instance {instance_id!r} not found")
    return row


def _audit(services: Any, actor: Any, action: str, target: str, payload: Any = None) -> None:
    services.audit_repo.write(
        actor=actor.username,
        action=action,
        target=target,
        payload=json.dumps(payload, ensure_ascii=False) if payload is not None else None,
    )


def adopt(services: Any, actor: Any, instance_id: str) -> Any:
    """Hand one of *actor*'s own connectors to the company. It starts hidden from members."""
    repos = services.repos
    row = repos.connector_repo.get(instance_id)
    if row is None or row.user_id != actor.id:
        # Only a connector you connected yourself: never someone else's account.
        raise OctopError(ErrorCode.CONNECTOR_NOT_FOUND, f"instance {instance_id!r} not found")
    if row.org_owned:
        return row
    if is_custom_mcp_kind(row.kind):
        raise OctopError(
            ErrorCode.CONNECTOR_KIND_UNSUPPORTED,
            "custom MCP servers cannot be handed to the company yet",
        )
    if not repos.connector_repo.set_org_owned(instance_id, True, maintainer=actor.id):
        raise OctopError(ErrorCode.CONNECTOR_NOT_FOUND, f"instance {instance_id!r} not found")
    _audit(services, actor, "connector.enterprise.adopt", instance_id, {"kind": row.kind})
    return repos.connector_repo.get(instance_id)


def release(services: Any, actor: Any, instance_id: str) -> Any:
    """Give a company connector back to its maintainer as a private one; its rules go."""
    repos = services.repos
    row = company_connector(repos, instance_id)
    repos.org_assignment_repo.delete_resource(RESOURCE_CONNECTOR, instance_id)
    repos.connector_repo.set_org_owned(instance_id, False, maintainer=row.user_id)
    _audit(
        services, actor, "connector.enterprise.release", instance_id, {"maintainer": row.user_id}
    )
    return repos.connector_repo.get(instance_id)


def save_rules(services: Any, actor: Any, instance_id: str, rules: list[Any]) -> list[Any]:
    """Replace who gets a company connector, and how."""
    repos = services.repos
    company_connector(repos, instance_id)
    saved = distribution.save_rules(repos, RESOURCE_CONNECTOR, instance_id, rules, by=actor.id)
    _audit(
        services,
        actor,
        "connector.enterprise.rules",
        instance_id,
        [[r.subject_type, r.subject_id, r.mode] for r in saved],
    )
    return saved


def set_enabled(services: Any, actor: Any, instance_id: str, enabled: bool) -> Any:
    repos = services.repos
    company_connector(repos, instance_id)
    repos.connector_repo.update_status(instance_id, "active" if enabled else "disabled")
    _audit(services, actor, "connector.enterprise.enable", instance_id, {"enabled": enabled})
    return repos.connector_repo.get(instance_id)


def set_maintainer(services: Any, actor: Any, instance_id: str, user_id: int) -> Any:
    """Hand maintenance to another active manager who holds ``org.connectors``."""
    repos = services.repos
    row = company_connector(repos, instance_id)
    target = repos.user_repo.get(user_id)
    if (
        target is None
        or target.disabled
        or target.employment_status != "active"
        or not _holds(target)
    ):
        raise OctopError(
            ErrorCode.SLASH_BAD_ARGS,
            "the maintainer must be an active member who holds org.connectors",
            status=400,
        )
    if row.user_id == user_id:
        return row
    if repos.connector_repo.name_exists(user_id, row.display_name, exclude_instance_id=instance_id):
        raise OctopError(
            ErrorCode.CONNECTOR_NAME_TAKEN,
            f"connector name {row.display_name!r} is already in use",
        )
    repos.connector_repo.set_maintainer(instance_id, user_id)
    _audit(
        services,
        actor,
        "connector.enterprise.maintainer",
        instance_id,
        {"from": row.user_id, "to": user_id},
    )
    return repos.connector_repo.get(instance_id)


def _holds(row: Any) -> bool:
    user = User(
        id=row.id,
        username=row.username,
        role=str(row.role),
        display_name=row.display_name,
        permissions=list(row.permissions),
    )
    return user_has_permission(user, PERMISSION)
