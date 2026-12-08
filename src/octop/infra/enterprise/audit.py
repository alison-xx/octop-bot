"""Export of the enterprise audit log (``docs/octop-bot-enterprise.md`` §7.8).

Categories are derived when a row is written: ``octop.infra.db.repos.audit.category_for``.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable, Iterator

from octop.infra.db.repos.audit import AuditRow

EXPORT_COLUMNS = ("id", "time", "category", "actor", "department_id", "action", "target", "payload")
EXPORT_MAX_ROWS = 50_000
"""The most rows one export returns; narrow the time range for more."""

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
