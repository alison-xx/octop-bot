"""Enterprise audit: browse the audit log by category, person, department and time, and export it.

Only on an enterprise instance; requires ``org.audit`` (``docs/octop-bot-enterprise.md`` §7.8, §9).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from octop.api.deps import get_server, require_permission
from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.enterprise import audit
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User

router = APIRouter()

AuditCategory = Literal[
    "auth",
    "members",
    "permissions",
    "resource",
    "models",
    "bots",
    "knowledge",
    "connectors",
    "security",
    "bot_action",
    "system",
    "other",
]
"""The categories of ``octop.infra.enterprise.audit.CATEGORIES``, for request validation."""

PAGE_MAX = 200


def _enterprise_only() -> None:
    if not bot_enterprise_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)


class AuditItem(BaseModel):
    id: int
    ts: int = Field(description="Unix seconds.")
    category: str | None = Field(None, description="One of the audit categories.")
    actor: str | None = Field(None, description="Username, or _system / _admin.")
    actor_name: str | None = Field(None, description="The actor's display name, when known.")
    department_id: str | None = Field(
        None, description="The actor's main department when the row was written."
    )
    department_name: str | None = None
    action: str
    target: str | None = None
    payload: str | None = Field(None, description="Action details as written, usually JSON.")


class AuditPage(BaseModel):
    items: list[AuditItem]
    next_before_id: int | None = Field(
        None, description="Pass as before_id for the next (older) page; null on the last page."
    )


class AuditCategories(BaseModel):
    categories: list[str]


def _filters(
    category: list[AuditCategory] | None = Query(
        None, description="Repeat for several categories; none means all."
    ),
    actor: str | None = Query(None, description="Exact username."),
    department_id: str | None = Query(
        None, description="This department and every department under it."
    ),
    since: int | None = Query(None, description="Unix seconds, inclusive."),
    until: int | None = Query(None, description="Unix seconds, exclusive."),
    server: Any = Depends(get_server),
) -> audit.AuditFilters:
    return audit.filters_for(
        server.services,
        categories=list(category) if category else None,
        actor=actor,
        department_id=department_id,
        since=since,
        until=until,
    )


def _item(row: Any, names: dict[str, str], departments: dict[str, str]) -> AuditItem:
    return AuditItem(
        id=row.id,
        ts=row.ts,
        category=row.category,
        actor=row.actor,
        actor_name=names.get(row.actor or ""),
        department_id=row.department_id,
        department_name=departments.get(row.department_id or ""),
        action=row.action,
        target=row.target,
        payload=row.payload,
    )


@router.get(
    "/audit/categories",
    summary="List audit categories",
    response_model=AuditCategories,
    dependencies=[Depends(_enterprise_only)],
)
async def audit_categories(_: Any = Depends(require_permission("org.audit"))) -> AuditCategories:
    return AuditCategories(categories=list(audit.CATEGORIES))


@router.get(
    "/audit",
    summary="Browse the audit log",
    response_model=AuditPage,
    dependencies=[Depends(_enterprise_only)],
    description="Newest first, filtered by category, person, department (including the "
    "departments under it) and time. Page with before_id. Requires org.audit.",
)
async def list_audit(
    filters: audit.AuditFilters = Depends(_filters),
    before_id: int | None = Query(None, description="Return rows older than this id."),
    limit: int = Query(50, ge=1, le=PAGE_MAX),
    _: Any = Depends(require_permission("org.audit")),
    server: Any = Depends(get_server),
) -> AuditPage:
    def run() -> AuditPage:
        rows, next_before_id = audit.browse(
            server.services, filters, before_id=before_id, limit=limit
        )
        names, departments = audit.labels(server.services)
        return AuditPage(
            items=[_item(row, names, departments) for row in rows],
            next_before_id=next_before_id,
        )

    return await asyncio.to_thread(run)


@router.get(
    "/audit/export",
    summary="Export the audit log",
    response_class=StreamingResponse,
    dependencies=[Depends(_enterprise_only)],
    description=f"The same filters as the list, as CSV (UTF-8 with BOM) or JSON, newest first, "
    f"at most {audit.EXPORT_MAX_ROWS} rows. The export itself is audited. Requires org.audit.",
)
async def export_audit(
    format: Literal["csv", "json"] = Query("csv"),  # noqa: A002
    filters: audit.AuditFilters = Depends(_filters),
    user: User = Depends(require_permission("org.audit")),
    server: Any = Depends(get_server),
) -> StreamingResponse:
    await asyncio.to_thread(
        audit.record_export, server.services, username=user.username, fmt=format, filters=filters
    )
    rows = audit.export_rows(server.services, filters)
    body = audit.csv_lines(rows) if format == "csv" else audit.json_lines(rows)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    media = "text/csv; charset=utf-8" if format == "csv" else "application/json"
    return StreamingResponse(
        body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="audit-{stamp}.{format}"'},
    )
