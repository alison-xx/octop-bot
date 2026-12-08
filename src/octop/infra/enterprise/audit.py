"""The enterprise audit log: browsing and export (``docs/octop-bot-enterprise.md`` §7.8).

Categories are derived when a row is written: ``octop.infra.utils.audit_categories``.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.audit_categories import CATEGORIES, SECURITY

if TYPE_CHECKING:
    from octop.infra.db.repos.audit import AuditRow
    from octop.infra.db.services import SharedServices

__all__ = [
    "CATEGORIES",
    "EXPORT_MAX_ROWS",
    "AuditFilters",
    "browse",
    "csv_lines",
    "export_rows",
    "filters_for",
    "json_lines",
    "labels",
    "record_export",
]

EXPORT_COLUMNS = ("id", "time", "category", "actor", "department_id", "action", "target", "payload")
EXPORT_MAX_ROWS = 50_000
"""The most rows one export returns; narrow the time range for more."""
_EXPORT_BATCH = 1000


@dataclass(frozen=True)
class AuditFilters:
    categories: list[str] | None = None
    actor: str | None = None
    """A username: also matches the ``user:<id>`` actor API-token events write."""
    department_path: str | None = None
    since: int | None = None
    until: int | None = None

    def summary(self) -> dict[str, object]:
        """What the filters were, for the export's own audit row."""
        values: dict[str, object | None] = {
            "categories": self.categories,
            "actor": self.actor,
            "department_path": self.department_path,
            "since": self.since,
            "until": self.until,
        }
        return {key: value for key, value in values.items() if value is not None}


def _query(
    services: SharedServices, filters: AuditFilters, *, before_id: int | None, limit: int
) -> list[AuditRow]:
    return services.audit_repo.query(
        categories=filters.categories,
        actor=filters.actor,
        department_path=filters.department_path,
        since=filters.since,
        until=filters.until,
        before_id=before_id,
        limit=limit,
    )


def filters_for(
    services: SharedServices,
    *,
    categories: list[str] | None,
    actor: str | None,
    department_id: str | None,
    since: int | None,
    until: int | None,
) -> AuditFilters:
    """Filters from request values; an unknown department is NOT_FOUND."""
    department_path: str | None = None
    if department_id:
        department = services.org_department_repo.get(department_id)
        if department is None:
            raise OctopError.localized(ErrorCode.NOT_FOUND)
        department_path = department.path
    return AuditFilters(
        categories=list(categories) if categories else None,
        actor=actor or None,
        department_path=department_path,
        since=since,
        until=until,
    )


def browse(
    services: SharedServices, filters: AuditFilters, *, before_id: int | None, limit: int
) -> tuple[list[AuditRow], int | None]:
    """One page, newest first, and the ``before_id`` of the next page (None on the last)."""
    rows = _query(services, filters, before_id=before_id, limit=limit + 1)
    page = rows[:limit]
    return page, (page[-1].id if len(rows) > limit else None)


def export_rows(services: SharedServices, filters: AuditFilters) -> Iterator[AuditRow]:
    """Every matching row, newest first, at most :data:`EXPORT_MAX_ROWS`."""
    before_id: int | None = None
    sent = 0
    while sent < EXPORT_MAX_ROWS:
        batch = _query(
            services,
            filters,
            before_id=before_id,
            limit=min(_EXPORT_BATCH, EXPORT_MAX_ROWS - sent),
        )
        if not batch:
            return
        yield from batch
        sent += len(batch)
        before_id = batch[-1].id


def record_export(
    services: SharedServices, *, username: str, fmt: str, filters: AuditFilters
) -> None:
    services.audit_repo.write(
        actor=username,
        action="audit.export",
        target=fmt,
        payload=json.dumps(filters.summary(), ensure_ascii=False),
        category=SECURITY,
    )


def labels(services: SharedServices) -> tuple[dict[str, str], dict[str, str]]:
    """Display names by actor (username and ``user:<id>``) and department names by id."""
    names: dict[str, str] = {}
    for row in services.user_repo.list(include_disabled=True):
        if row.display_name:
            names[row.username] = row.display_name
            names[f"user:{row.id}"] = row.display_name
    departments = {row.department_id: row.name for row in services.org_department_repo.list_all()}
    return names, departments


# A spreadsheet runs a cell that starts with one of these as a formula.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: object) -> str:
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(_FORMULA_START) else text


def _iso(ts: int) -> str:
    from datetime import UTC, datetime  # noqa: PLC0415

    return datetime.fromtimestamp(ts, tz=UTC).isoformat().replace("+00:00", "Z")


def export_record(row: AuditRow) -> dict[str, object]:
    return {
        "id": row.id,
        "time": _iso(row.ts),
        "category": row.category,
        "actor": row.actor,
        "department_id": row.department_id,
        "action": row.action,
        "target": row.target,
        "payload": row.payload,
    }


def csv_lines(rows: Iterable[AuditRow]) -> Iterator[str]:
    """CSV with a UTF-8 BOM (so Excel reads Chinese), cells that could run as formulas quoted."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    buffer.write("﻿")
    writer.writerow(EXPORT_COLUMNS)
    for row in rows:
        record = export_record(row)
        writer.writerow([_cell(record[column]) for column in EXPORT_COLUMNS])
        if buffer.tell() > 64_000:
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate()
    yield buffer.getvalue()


def json_lines(rows: Iterable[AuditRow]) -> Iterator[str]:
    """A JSON array, written row by row."""
    yield "["
    for index, row in enumerate(rows):
        yield ("," if index else "") + json.dumps(export_record(row), ensure_ascii=False)
    yield "]"
