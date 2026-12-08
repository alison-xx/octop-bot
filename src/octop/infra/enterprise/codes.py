"""Enterprise codes: a short code an employee types instead of the company's server address.

Octop Bot cloud (bot.lynxce.cn) keeps the registry. When Lynxce issues a license, the
operator registers the company's code and address here (``octop enterprise code add``);
the desktop app resolves a typed code through the public lookup. An employee computer
without Internet access uses the preconfiguration file or the address instead.

The registry is small (one entry per company), so it is one JSON object in ``settings``.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from octop.infra.errors import ErrorCode, OctopError

if TYPE_CHECKING:
    from octop.infra.db.repos.settings import SettingsRepo

SETTING_KEY = "enterprise.codes"
# No 0/O/1/I/L, so a code read aloud or from paper survives.
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
_CODE_RE = re.compile(f"^[{ALPHABET}]{{6,12}}$")
LOOKUP_BURST = 20
LOOKUP_WINDOW = 60.0


@dataclass(frozen=True)
class EnterpriseCode:
    code: str
    origin: str
    name: str


def normalize_code(text: str) -> str | None:
    """``abcd-2345`` → ``ABCD2345``; ``None`` when it cannot be a code."""
    cleaned = re.sub(r"[\s-]", "", text or "").upper()
    return cleaned if _CODE_RE.fullmatch(cleaned) else None


def format_code(code: str) -> str:
    """``ABCD2345`` → ``ABCD-2345`` for display."""
    return f"{code[:4]}-{code[4:]}" if len(code) == 8 else code


def normalize_origin(text: str) -> str:
    """An ``http(s)://host[:port]`` origin, without path, query or credentials."""
    parts = urlsplit((text or "").strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, "address must be http(s)://host[:port]")
    if parts.username or parts.password or parts.path not in ("", "/") or parts.query:
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, "address must be http(s)://host[:port]")
    return f"{parts.scheme}://{parts.netloc.lower()}"


def _load(settings: SettingsRepo) -> dict[str, dict[str, str]]:
    raw = settings.get(SETTING_KEY)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return {
        code: entry
        for code, entry in (data.items() if isinstance(data, dict) else [])
        if isinstance(entry, dict)
        and isinstance(entry.get("origin"), str)
        and isinstance(entry.get("name"), str)
    }


def list_codes(settings: SettingsRepo) -> list[EnterpriseCode]:
    return [
        EnterpriseCode(code=code, origin=entry["origin"], name=entry["name"])
        for code, entry in sorted(_load(settings).items())
    ]


def lookup_code(settings: SettingsRepo, text: str) -> EnterpriseCode | None:
    code = normalize_code(text)
    if code is None:
        return None
    entry = _load(settings).get(code)
    if entry is None:
        return None
    return EnterpriseCode(code=code, origin=entry["origin"], name=entry["name"])


def add_code(
    settings: SettingsRepo, *, origin: str, name: str, code: str | None = None
) -> EnterpriseCode:
    """Register a company. A new code is generated unless one is given."""
    clean_name = (name or "").strip()
    if not clean_name:
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, "company name is required")
    entries = _load(settings)
    if code is None:
        chosen = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
        while chosen in entries:
            chosen = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    else:
        normalized = normalize_code(code)
        if normalized is None:
            raise OctopError(ErrorCode.SLASH_BAD_ARGS, "code must be 6-12 letters and digits")
        chosen = normalized
    entry = EnterpriseCode(code=chosen, origin=normalize_origin(origin), name=clean_name)
    entries[chosen] = {"origin": entry.origin, "name": entry.name}
    settings.set(SETTING_KEY, json.dumps(entries, ensure_ascii=False, sort_keys=True))
    return entry


def remove_code(settings: SettingsRepo, text: str) -> bool:
    code = normalize_code(text)
    entries = _load(settings)
    if code is None or code not in entries:
        return False
    del entries[code]
    settings.set(SETTING_KEY, json.dumps(entries, ensure_ascii=False, sort_keys=True))
    return True


class LookupLimiter:
    """Per-client burst limit on the public lookup, so codes cannot be enumerated quickly."""

    def __init__(self) -> None:
        self._attempts: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, client_id: str, now: float | None = None) -> None:
        clock = time.monotonic() if now is None else now
        with self._lock:
            bucket = self._attempts.setdefault(client_id, deque())
            while bucket and bucket[0] < clock - LOOKUP_WINDOW:
                bucket.popleft()
            if len(bucket) >= LOOKUP_BURST:
                raise OctopError(ErrorCode.RATE_LIMITED, "too many enterprise code lookups")
            bucket.append(clock)
