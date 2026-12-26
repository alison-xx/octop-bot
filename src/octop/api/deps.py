"""FastAPI Depends, JWT helpers, and auth routing."""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, cast

from fastapi import Depends, Header, Query, Request

from octop.infra.auth.agent_access import agent_request_allowed
from octop.infra.auth.tokens import (
    PURPOSE_ACCESS,
    PURPOSE_AGENT,
    PURPOSE_DESKTOP_REMOTE,
    signed_token_purpose,
    token_mfa_version,
    token_password_version,
    token_purpose,
)
from octop.infra.auth.tokens import InvalidToken as InvalidToken
from octop.infra.auth.tokens import TokenExpired as TokenExpired
from octop.infra.auth.tokens import decode_token as decode_token
from octop.infra.auth.tokens import sign_token as sign_token
from octop.infra.enterprise.license import ensure_member_access
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.extensions import extension_public_paths
from octop.infra.users.permissions import PERMISSIONS, user_has_permission

if TYPE_CHECKING:
    from octop.infra.server import OctopServer
    from octop.infra.users.identity import User
else:
    from octop.infra.users.identity import User


# Sliding renew: when remaining life is below this fraction of configured TTL,
# middleware issues a fresh access token via ACCESS_TOKEN_RESPONSE_HEADER.
# 2/3 means a 24h token renews after about 8h of use, so a workday's last
# request still covers the next morning. A full day idle still expires.
ACCESS_TOKEN_RESPONSE_HEADER = "X-Octop-Access-Token"
# Request handlers for cacheable authenticated resources can opt out of sliding
# renewal without coupling the JWT middleware to URL patterns.
SKIP_SLIDING_RENEWAL_ATTR = "octop_skip_sliding_renewal"
_SLIDING_RENEW_REMAINING_FRACTION = 2 / 3


# Paths that bypass JWT middleware (setup wizard, health, login).
_JWT_EXEMPT_PREFIXES = (
    "/api/ops/",  # Dedicated operations key and IP checks apply to the entire router.
    "/api/setup/",
    "/api/i18n/",
    "/api/connectors/oauth/callback",
    "/api/internal/mcp/",
    # Short-lived download links: the unguessable token is the credential.
    "/api/downloads/link/",
    # Read-only conversation links: the unguessable token is the credential.
    "/api/shares/",
    # An open cloud computer screen: the unguessable screen session is the credential.
    "/api/octop-bot/screen-sessions/",
    # Call-voice portraits: fixed public images for the bundled voice catalog (plain <img>).
    "/api/voice-call/avatars/",
    # Personal API tokens: every /api/v1 route authenticates its own token.
    "/api/v1/",
    # The Bot market catalog is static and public (website links, plain <img> portraits).
    "/api/octop-bot/market/",
    # Desktop apps turn a typed enterprise code into an address (cloud only, rate limited).
    "/api/octop-bot/enterprise/code/",
    # External IM platform webhooks (verified by channel signature / verify_token).
    "/api/channels/webhook/",
)
_JWT_EXEMPT_EXACT = (
    "/api/health",
    "/api/health/",
    "/api/memory-mcp/codex-review",  # Checks live Memory credential and per-token model grant.
    "/api/memory-mcp/codex-config",  # Authenticated through the live Memory space token.
    "/api/auth/login",
    # Bot web build: a verified Lynxce account is the credential (router-gated).
    "/api/auth/lynxce/login",
    "/api/auth/lynxce/code",
    "/api/auth/lynxce/code-login",
    "/api/auth/lynxce/session-login",
    "/api/auth/lynxce/token-login",
    "/api/auth/lynxce/status",
    "/api/auth/lynxce/web-login/config",
    "/api/auth/lynxce/web-login/exchange",
    "/api/auth/lynxce/web-login/bind",
    # Octop Bot clients check an address before showing a sign-in form.
    "/api/octop-bot/server-info",
    "/api/octop-bot/market",
    # Desktop shells renew an expired session here; the device token is the
    # credential and the router enforces shell-flag + loopback + digest match.
    "/api/auth/device/token",
    "/api/auth/captcha",
    "/api/auth/mfa/verify",
    "/api/auth/mfa/passkey/options",
    "/api/auth/passkey/status",
    "/api/auth/passkey/login/options",
    "/api/auth/passkey/login/verify",
    "/api/auth/oidc/status",
    "/api/auth/oidc/start",
    "/api/auth/oidc/callback",
    "/api/auth/oidc/exchange",
    "/api/auth/oauth/status",
    "/api/auth/oauth/start",
    "/api/auth/oauth/callback",
    "/api/auth/oauth/exchange",
    "/api/auth/ldap/status",
    "/api/auth/invite/validate",
    "/api/auth/invite/redeem",
    # Lynxce member-change webhook: authenticated by its HMAC signature, not a session.
    "/api/enterprise/directory/webhook",
    # Starts a member's browser sign-in through the company's Lynxce application.
    "/api/enterprise/login",
    "/api/docs",
    "/api/openapi.json",
)


def is_jwt_exempt_path(path: str) -> bool:
    if path in _JWT_EXEMPT_EXACT or any(path.startswith(p) for p in _JWT_EXEMPT_PREFIXES):
        return True
    ext = extension_public_paths()
    return path in ext.exact or any(path.startswith(p) for p in ext.prefixes)


def enforce_agent_token_boundary(request: Request, server: OctopServer) -> None:
    """Refuse an ``agent`` token outside its boundary, on every route.

    Runs before the JWT exemptions: sign-in and other public routes ignore the
    bearer token, so they would otherwise accept a request the agent boundary
    forbids.
    """
    raw = extract_raw_token(
        authorization=request.headers.get("authorization"),
        access_token=request.query_params.get("access_token"),
    )
    if not raw or server.services is None:
        return
    secret = server.services.secret_repo.get("jwt")
    if secret is None or signed_token_purpose(secret, raw) != PURPOSE_AGENT:
        return
    if not agent_request_allowed(request.method, request.url.path):
        raise OctopError(ErrorCode.FORBIDDEN, "not available to agents")


_PLUGIN_UI_ASSET_PATH_RE = re.compile(r"^/api/plugins/[A-Za-z0-9][A-Za-z0-9._-]*/ui/.+")


def is_public_branding_request(request: Request) -> bool:
    return request.method == "GET" and request.url.path in (
        "/api/branding",
        "/api/branding/image",
        "/api/branding/manifest.webmanifest",
    )


def is_jwt_exempt_request(request: Request) -> bool:
    if is_public_branding_request(request):
        return True
    if request.method in ("GET", "HEAD") and _PLUGIN_UI_ASSET_PATH_RE.fullmatch(request.url.path):
        # Authenticated inside ``get_plugin_ui_asset`` via Bearer JWT or the
        # path-scoped ``octop_plugin_app_session`` HttpOnly cookie.
        return True
    return is_jwt_exempt_path(request.url.path)


def get_server(request: Request) -> OctopServer:
    server: OctopServer = request.app.state.octop_server
    if not getattr(server, "_started", False):
        raise OctopError(ErrorCode.INTERNAL_ERROR, "server not started")
    return server


def require_database(server: OctopServer) -> None:
    """Raise when the control-plane DB has not been bound yet (deferred setup)."""
    if not server.database_bound:
        raise OctopError(
            ErrorCode.SETUP_REQUIRED,
            "control-plane database not configured yet",
            status=503,
        )


def extract_raw_token(
    *,
    authorization: str | None = None,
    access_token: str | None = None,
) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    from octop.api.common.stream_auth import query_tokens_enabled

    if access_token and query_tokens_enabled():
        return access_token
    return None


def _decode(server: OctopServer, token: str) -> dict[str, Any]:
    assert server.services is not None
    secret = server.services.secret_repo.get("jwt")
    if secret is None:
        raise OctopError(ErrorCode.INTERNAL_ERROR, "jwt secret missing")
    try:
        return decode_token(secret, token)
    except TokenExpired as exc:
        raise OctopError(ErrorCode.TOKEN_EXPIRED, "token expired") from exc
    except InvalidToken as exc:
        raise OctopError(ErrorCode.AUTH_FAILED, "invalid token") from exc


def resolve_user_from_token(
    server: OctopServer,
    token: str,
    *,
    desktop_remote: bool = False,
    method: str | None = None,
    path: str | None = None,
) -> User:
    """Resolve the user of an access token.

    ``agent`` tokens (minted by the ``octop_api`` tool) are accepted too, but only
    when the caller passes the request ``method`` and ``path`` and they fall inside
    :func:`octop.infra.auth.agent_access.agent_request_allowed`. ``desktop_remote``
    also accepts the desktop's remote-control tokens.
    """
    payload = _decode(server, token)
    try:
        purpose = token_purpose(payload)
    except InvalidToken as exc:
        raise OctopError(ErrorCode.AUTH_FAILED, "invalid token") from exc
    if purpose == PURPOSE_AGENT and (
        method is None or path is None or not agent_request_allowed(method, path)
    ):
        raise OctopError(ErrorCode.FORBIDDEN, "not available to agents")
    # Fail closed: only access tokens are accepted on normal API paths.
    # Missing purpose ≡ access only while the user's mfa_version is still 0.
    assert server.services is not None
    assert server.user_manager is not None
    user = server.user_manager.get_by_id(int(payload["sub"]))
    if user is None:
        raise OctopError(ErrorCode.USER_DISABLED, "user not active")
    row = server.services.user_repo.get(user.id)
    current_version = int(row.mfa_version) if row is not None else 0
    if purpose is None:
        if current_version != 0:
            raise OctopError(ErrorCode.AUTH_FAILED, "invalid token")
    elif purpose not in (PURPOSE_ACCESS, PURPOSE_AGENT) and not (
        desktop_remote and purpose == PURPOSE_DESKTOP_REMOTE
    ):
        raise OctopError(ErrorCode.AUTH_FAILED, "invalid token")
    try:
        claim_version = token_mfa_version(payload)
        claim_password_version = token_password_version(payload)
    except InvalidToken as exc:
        raise OctopError(ErrorCode.AUTH_FAILED, "invalid token") from exc
    if claim_version != current_version:
        raise OctopError(ErrorCode.AUTH_FAILED, "invalid token")
    current_password_version = int(row.password_version) if row is not None else 0
    if claim_password_version != current_password_version:
        raise OctopError(ErrorCode.AUTH_FAILED, "invalid token")
    try:
        session_version = int(payload.get("sv", 0))
        auth_time = int(payload.get("auth_time", payload["iat"]))
    except (TypeError, ValueError, KeyError) as exc:
        raise OctopError(ErrorCode.AUTH_FAILED, "invalid token") from exc
    if row is None or session_version != row.session_version:
        raise OctopError(ErrorCode.AUTH_FAILED, "invalid token")
    if auth_time > int(time.time()) or int(time.time()) >= auth_time + 30 * 86400:
        raise OctopError(ErrorCode.TOKEN_EXPIRED, "token expired")
    ensure_member_access(server.services, user)
    return user


def maybe_sliding_renew_token(server: OctopServer, token: str, user: User) -> str | None:
    """Return a fresh access token when ``token`` is past the sliding renew threshold.

    Threshold is two-thirds of ``access_token_ttl_seconds`` remaining. Active clients
    that pick up ``ACCESS_TOKEN_RESPONSE_HEADER`` stay signed in without re-login.
    """
    assert server.services is not None
    payload = _decode(server, token)
    try:
        purpose = token_purpose(payload)
    except InvalidToken as exc:
        raise OctopError(ErrorCode.AUTH_FAILED, "invalid token") from exc
    if purpose is not None and purpose != PURPOSE_ACCESS:
        return None
    if purpose is None:
        row = server.services.user_repo.get(user.id)
        if row is not None and int(row.mfa_version) != 0:
            return None
    resolve_user_from_token(server, token)
    auth_time = int(payload.get("auth_time", payload["iat"]))
    ttl = min(
        int(server.services.config.access_token_ttl_seconds),
        auth_time + 30 * 86400 - int(time.time()),
    )
    remaining = int(payload["exp"]) - int(time.time())
    threshold = max(1, int(ttl * _SLIDING_RENEW_REMAINING_FRACTION))
    if remaining >= threshold:
        return None
    secret = server.services.secret_repo.get("jwt")
    if secret is None:
        raise OctopError(ErrorCode.INTERNAL_ERROR, "jwt secret missing")
    row = server.services.user_repo.get(user.id)
    mfa_version = int(row.mfa_version) if row is not None else 0
    password_version = int(row.password_version) if row is not None else 0
    return sign_token(
        secret,
        sub=user.id,
        uname=user.username,
        role=user.role,
        purpose=PURPOSE_ACCESS,
        ttl_seconds=ttl,
        mfa_version=mfa_version,
        password_version=password_version,
        session_version=int(row.session_version) if row is not None else 0,
        auth_time=auth_time,
    )


def authenticate_request(request: Request, server: OctopServer) -> User:
    from octop.api.common.stream_auth import consume_ticket

    authorization = request.headers.get("authorization")
    ticket = request.query_params.get("ticket")
    ticket_route = request.method == "GET" and (
        request.url.path == "/api/mcp/agents"
        or re.fullmatch(r"/api/agents/[^/]+/threads/[^/]+/trajectory/stream", request.url.path)
        is not None
    )
    if ticket and not authorization and ticket_route:
        user = cast("User", consume_ticket(server, ticket, "sse"))
        request.state.octop_ticket_authenticated = True
        return user
    raw = extract_raw_token(
        authorization=authorization,
        access_token=request.query_params.get("access_token"),
    )
    if not raw:
        raise OctopError(ErrorCode.MISSING_CREDENTIALS, "missing credentials")
    return resolve_user_from_token(server, raw, method=request.method, path=request.url.path)


async def current_user(
    request: Request,
    server: OctopServer = Depends(get_server),
    authorization: str | None = Header(None),
    access_token: str | None = Query(None),
) -> User:
    cached = getattr(request.state, "octop_user", None)
    if cached is not None:
        return cast("User", cached)
    return authenticate_request(request, server)


async def desktop_remote_user(request: Request, server: OctopServer = Depends(get_server)) -> User:
    raw = extract_raw_token(authorization=request.headers.get("authorization"))
    if not raw:
        raise OctopError(ErrorCode.MISSING_CREDENTIALS, "missing credentials")
    return resolve_user_from_token(server, raw, desktop_remote=True)


def require_permission(key: str) -> Callable[..., Awaitable[User]]:
    """Dependency factory: require the module permission ``key``.

    ``admin`` is bypassed inside ``user_has_permission``. Unknown keys fail
    fast at construction so typos cannot silently grant access.
    """
    if key not in PERMISSIONS:
        raise RuntimeError(f"unknown permission key: {key}")

    async def _dep(user: User = Depends(current_user)) -> User:
        if not user_has_permission(user, key):
            raise OctopError(
                ErrorCode.FORBIDDEN,
                "permission required",
                details={"permission": key},
            )
        return user

    return _dep


def require_any_permission(*keys: str) -> Callable[..., Awaitable[User]]:
    """Dependency factory: require at least one of ``keys``."""
    for key in keys:
        if key not in PERMISSIONS:
            raise RuntimeError(f"unknown permission key: {key}")

    async def _dep(user: User = Depends(current_user)) -> User:
        if not any(user_has_permission(user, key) for key in keys):
            raise OctopError(
                ErrorCode.FORBIDDEN,
                "permission required",
                details={"permission": keys[0] if keys else ""},
            )
        return user

    return _dep


def require_admin() -> Callable[..., Awaitable[User]]:
    """Dependency factory: require the admin role (no module key)."""

    async def _dep(user: User = Depends(current_user)) -> User:
        if not user.is_admin:
            raise OctopError(ErrorCode.FORBIDDEN, "admin required")
        return user

    return _dep
