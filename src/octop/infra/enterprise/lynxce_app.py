"""The company's own Lynxce application on a hosted enterprise instance.

Lynxce registers each enterprise instance as a CenterApp (``octop-<slug>``). With its
application secret the instance reads the company directory (the full snapshot and single
members), and Lynxce pushes signed member-change webhooks to it. Contract: the Lynxce repo's
``docs/integration/octop-enterprise.md`` §5 and §6; design: ``docs/octop-bot-enterprise.md``
§13.13.

Configuration (written by the instance provisioning, never by an administrator here):
``OCTOP_BOT_ENTERPRISE_CLIENT_ID``, ``OCTOP_BOT_ENTERPRISE_CLIENT_SECRET``,
``OCTOP_BOT_ENTERPRISE_WEBHOOK_SECRET`` and optionally ``OCTOP_BOT_ENTERPRISE_ISSUER``
(default ``https://center.lynxce.cn``).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from octop.infra.errors import ErrorCode, OctopError

logger = logging.getLogger(__name__)

ISSUER = "https://center.lynxce.cn"
SNAPSHOT_PATH = "/api/center/octop/directory"
MEMBER_PATH = "/api/center/octop/directory/members/{user_id}"
SIGNATURE_WINDOW = 300
"""Seconds a webhook signature stays valid either side of now (contract §6)."""
_TIMEOUT = 15.0


@dataclass(frozen=True)
class AppCredentials:
    issuer: str
    client_id: str
    client_secret: str


def _env(name: str) -> str | None:
    return (os.environ.get(name) or "").strip() or None


def credentials() -> AppCredentials | None:
    """The company's Lynxce application, or ``None`` before provisioning configured it."""
    client_id = _env("OCTOP_BOT_ENTERPRISE_CLIENT_ID")
    client_secret = _env("OCTOP_BOT_ENTERPRISE_CLIENT_SECRET")
    if client_id is None or client_secret is None:
        return None
    issuer = (_env("OCTOP_BOT_ENTERPRISE_ISSUER") or ISSUER).rstrip("/")
    return AppCredentials(issuer=issuer, client_id=client_id, client_secret=client_secret)


def webhook_secret() -> str | None:
    return _env("OCTOP_BOT_ENTERPRISE_WEBHOOK_SECRET")


def _client(creds: AppCredentials) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=creds.issuer,
        auth=(creds.client_id, creds.client_secret),
        timeout=_TIMEOUT,
        follow_redirects=False,
    )


def _unavailable(reason: str) -> OctopError:
    logger.warning("Lynxce enterprise directory read failed: %s", reason)
    return OctopError.localized(ErrorCode.ENTERPRISE_DIRECTORY_UNAVAILABLE)


async def _get(creds: AppCredentials, path: str) -> httpx.Response:
    try:
        async with _client(creds) as client:
            return await client.get(path, headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise _unavailable(type(exc).__name__) from exc


def _data(response: httpx.Response) -> Any:
    if response.status_code != 200:
        raise _unavailable(f"HTTP {response.status_code}")
    try:
        body = response.json()
    except ValueError as exc:
        raise _unavailable("not JSON") from exc
    if not isinstance(body, dict) or body.get("code") != 0:
        raise _unavailable("unexpected body")
    return body.get("data")


async def read_snapshot(creds: AppCredentials) -> tuple[dict[str, Any], list[Any]]:
    """The full directory (§5.1) as ``(enterprise, departments)`` in the shape
    :func:`octop.infra.enterprise.directory.parse_directory` reads."""
    data = _data(await _get(creds, SNAPSHOT_PATH))
    if not isinstance(data, dict) or not isinstance(data.get("organization"), dict):
        raise _unavailable("no organization")
    organization = dict(data["organization"])
    members = data.get("members")
    organization["members"] = members if isinstance(members, list) else []
    departments = data.get("departments")
    return (
        {"isEnterprise": True, "organization": organization},
        departments if isinstance(departments, list) else [],
    )


async def read_member(creds: AppCredentials, account_id: str) -> dict[str, Any] | None:
    """One member as Lynxce lists them now (§5.2); ``None`` when they are not a member."""
    response = await _get(creds, MEMBER_PATH.format(user_id=quote(account_id, safe="")))
    if response.status_code == 404:
        return None
    data = _data(response)
    if not isinstance(data, dict):
        raise _unavailable("no member")
    return data


def verify_signature(
    secret: str, header: str | None, body: bytes, now: float | None = None
) -> bool:
    """``X-Lynxce-Signature: t=<unix>,v1=<hex>[,v1=<hex>]`` over ``"<t>.<body>"`` (§6).

    Any ``v1`` may match (two during a secret rotation); a timestamp more than
    :data:`SIGNATURE_WINDOW` seconds away from now is refused.
    """
    if not header:
        return False
    stamp: str | None = None
    signatures: list[str] = []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t":
            stamp = value
        elif key == "v1" and value:
            signatures.append(value.lower())
    if stamp is None or not stamp.isdigit() or not signatures:
        return False
    current = time.time() if now is None else now
    if abs(current - int(stamp)) > SIGNATURE_WINDOW:
        return False
    expected = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    # Compare every candidate so the time taken does not depend on which one matched.
    matched = False
    for signature in signatures:
        matched |= hmac.compare_digest(expected, signature)
    return matched


MEMBER_EVENTS = frozenset(
    {
        "org.member.joined",
        "org.member.removed",
        "org.member.role_changed",
        "org.member.department_changed",
    }
)
DEPARTMENTS_EVENT = "org.departments.changed"


@dataclass(frozen=True)
class Event:
    id: str
    type: str
    app_id: str | None
    organization_id: str | None
    account_id: str | None


def parse_event(body: bytes) -> Event | None:
    """A webhook body (§6, ``version`` v1); ``None`` when it is not one."""
    try:
        raw = json.loads(body)
    except ValueError:
        return None
    if not isinstance(raw, dict) or raw.get("version") != "v1":
        return None
    event_id, kind = raw.get("id"), raw.get("type")
    if not isinstance(event_id, str) or not isinstance(kind, str):
        return None
    data: dict[str, Any] = raw["data"] if isinstance(raw.get("data"), dict) else {}
    organization_id = data.get("organizationId")
    account_id = data.get("userId")
    app_id = raw.get("appId")
    return Event(
        id=event_id[:200],
        type=kind,
        app_id=app_id if isinstance(app_id, str) else None,
        organization_id=organization_id if isinstance(organization_id, str) else None,
        account_id=account_id if isinstance(account_id, str) and account_id else None,
    )


# --- Sign-in through the company's application (contract §3, §4; center-oidc.md) ---------

AUTHORIZE_PATH = "/api/oauth/site/authorize"
TOKEN_PATH = "/api/oauth/site/token"
JWKS_PATH = "/api/oauth/site/jwks"
SCOPES = "openid profile org offline_access model"


class GrantRefused(Exception):
    """Lynxce refused the code or the refresh token (``invalid_grant``): sign in again."""


async def _token(creds: AppCredentials, form: dict[str, str]) -> dict[str, Any]:
    """POST the token endpoint with the application secret, which adds the member's key."""
    try:
        async with _client(creds) as client:
            response = await client.post(
                TOKEN_PATH,
                data={**form, "client_id": creds.client_id},
                headers={"Accept": "application/json"},
            )
    except httpx.HTTPError as exc:
        raise _unavailable(type(exc).__name__) from exc
    try:
        body = response.json()
    except ValueError as exc:
        raise _unavailable(f"token HTTP {response.status_code}, not JSON") from exc
    if not isinstance(body, dict):
        raise _unavailable("token body")
    if response.status_code == 400 and body.get("error") == "invalid_grant":
        raise GrantRefused()
    if response.status_code != 200:
        raise _unavailable(f"token HTTP {response.status_code} {body.get('error')}")
    return body


async def exchange_code(
    creds: AppCredentials, *, code: str, redirect_uri: str, code_verifier: str
) -> dict[str, Any]:
    return await _token(
        creds,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        },
    )


async def refresh(creds: AppCredentials, refresh_token: str) -> dict[str, Any]:
    """A new set: refresh token and member key both rotate, the old ones stop working."""
    return await _token(creds, {"grant_type": "refresh_token", "refresh_token": refresh_token})
