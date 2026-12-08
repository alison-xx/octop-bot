"""Enterprise audit: browse the audit log by category, person, department and time, and export it.

Only on an enterprise instance; requires ``org.audit`` (``docs/octop-bot-enterprise.md`` §7.8, §9).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from octop.api.deps import get_server, require_permission
from octop.infra.db.repos.audit import CATEGORIES, SECURITY, AuditRow
from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.enterprise.audit import EXPORT_MAX_ROWS, csv_lines, json_lines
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
"""The categories of ``octop.infra.db.repos.audit.CATEGORIES``, for request validation."""

PAGE_MAX = 200
_EXPORT_BATCH = 1000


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
) -> dict[str, Any]:
    department_path: str | None = None
    if department_id:
        department = server.services.org_department_repo.get(department_id)
        if department is None:
            raise OctopError.localized(ErrorCode.NOT_FOUND)
        department_path = department.path
    return {
        "categories": list(category) if category else None,
        "actor": actor or None,
        "department_path": department_path,
        "since": since,
        "until": until,
    }


def _labels(server: Any) -> tuple[dict[str, str], dict[str, str]]:
    services = server.services
    names = {
        row.username: row.display_name
        for row in services.user_repo.list(include_disabled=True)
        if row.display_name
    }
    departments = {row.department_id: row.name for row in services.org_department_repo.list_all()}
    return names, departments


def _item(row: AuditRow, names: dict[str, str], departments: dict[str, str]) -> AuditItem:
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
    return AuditCategories(categories=list(CATEGORIES))


@router.get(
    "/audit",
    summary="Browse the audit log",
    response_model=AuditPage,
    dependencies=[Depends(_enterprise_only)],
    description="Newest first, filtered by category, person, department (including the "
    "departments under it) and time. Page with before_id. Requires org.audit.",
)
async def list_audit(
    filters: dict[str, Any] = Depends(_filters),
    before_id: int | None = Query(None, description="Return rows older than this id."),
    limit: int = Query(50, ge=1, le=PAGE_MAX),
    _: Any = Depends(require_permission("org.audit")),
    server: Any = Depends(get_server),
) -> AuditPage:
    def run() -> AuditPage:
        rows = server.services.audit_repo.query(**filters, before_id=before_id, limit=limit + 1)
        names, departments = _labels(server)
        page = rows[:limit]
        return AuditPage(
            items=[_item(row, names, departments) for row in page],
            next_before_id=page[-1].id if len(rows) > limit else None,
        )

    return await asyncio.to_thread(run)


def _export_rows(server: Any, filters: dict[str, Any]) -> Iterator[AuditRow]:
    repo = server.services.audit_repo
    before_id: int | None = None
    sent = 0
    while sent < EXPORT_MAX_ROWS:
        batch = repo.query(
            **filters,
            before_id=before_id,
            limit=min(_EXPORT_BATCH, EXPORT_MAX_ROWS - sent),
        )
        if not batch:
            return
        yield from batch
        sent += len(batch)
        before_id = batch[-1].id


@router.get(
    "/audit/export",
    summary="Export the audit log",
    response_class=StreamingResponse,
    dependencies=[Depends(_enterprise_only)],
    description=f"The same filters as the list, as CSV (UTF-8 with BOM) or JSON, newest first, "
    f"at most {EXPORT_MAX_ROWS} rows. The export itself is audited. Requires org.audit.",
)
async def export_audit(
    format: Literal["csv", "json"] = Query("csv"),  # noqa: A002
    filters: dict[str, Any] = Depends(_filters),
    user: User = Depends(require_permission("org.audit")),
    server: Any = Depends(get_server),
) -> StreamingResponse:
    await asyncio.to_thread(
        server.services.audit_repo.write,
        actor=user.username,
        action="audit.export",
        target=format,
        payload=json.dumps(
            {key: value for key, value in filters.items() if value is not None},
            ensure_ascii=False,
        ),
        category=SECURITY,
    )
    rows = _export_rows(server, filters)
    body = csv_lines(rows) if format == "csv" else json_lines(rows)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    media = "text/csv; charset=utf-8" if format == "csv" else "application/json"
    return StreamingResponse(
        body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="audit-{stamp}.{format}"'},
    )
