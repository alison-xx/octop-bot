"""Where each company's dedicated instance lives (Octop Bot cloud, ``docs/octop-bot-enterprise.md`` §8.1).

The instance orchestration on the host writes a public index, without credentials, and the
cloud slot reads it from ``OCTOP_BOT_ENTERPRISE_INSTANCES``::

    {"version": 1, "instances": [{"org_id": "…", "url": "https://acme.bot.lynxce.cn",
                                  "status": "active"}]}

``status`` is ``active`` (members can sign in), ``sleeping`` (wakes on the first visit),
``suspended`` (the company space is paused) or ``preparing`` (not open to members yet). A
missing or malformed file, or an entry with another status or a non-https address, means no
instance.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast
from urllib.parse import urlsplit

InstanceStatus = Literal["active", "sleeping", "suspended", "preparing"]
STATUSES: frozenset[str] = frozenset({"active", "sleeping", "suspended", "preparing"})
ENV = "OCTOP_BOT_ENTERPRISE_INSTANCES"


@dataclass(frozen=True)
class Instance:
    url: str
    status: InstanceStatus


_lock = threading.Lock()
_cached: tuple[str, float, int, dict[str, Instance]] | None = None


def _url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 255:
        return None
    parts = urlsplit(value.strip())
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    return f"https://{parts.netloc}"


def parse_index(data: object) -> dict[str, Instance]:
    """The instances an index lists, by Lynxce organization id; bad entries are skipped."""
    rows = data.get("instances") if isinstance(data, dict) else None
    out: dict[str, Instance] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        org_id, status, url = row.get("org_id"), row.get("status"), _url(row.get("url"))
        if (
            not isinstance(org_id, str)
            or not org_id.strip()
            or not isinstance(status, str)
            or status not in STATUSES
            or not url
        ):
            continue
        out[org_id.strip()] = Instance(url=url, status=cast(InstanceStatus, status))
    return out


def _index() -> dict[str, Instance]:
    global _cached
    path = (os.environ.get(ENV) or "").strip()
    if not path:
        return {}
    try:
        stat = Path(path).stat()
    except OSError:
        return {}
    with _lock:
        if _cached and _cached[:3] == (path, stat.st_mtime, stat.st_size):
            return _cached[3]
    try:
        index = parse_index(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        index = {}
    with _lock:
        _cached = (path, stat.st_mtime, stat.st_size, index)
    return index


def instance_for(organization_id: str | None) -> Instance | None:
    """The dedicated instance of a Lynxce organization, if the index lists one."""
    if not organization_id:
        return None
    return _index().get(organization_id)


__all__ = ["ENV", "STATUSES", "Instance", "InstanceStatus", "instance_for", "parse_index"]
