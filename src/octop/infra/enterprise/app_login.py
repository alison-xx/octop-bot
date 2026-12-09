"""Members sign in through the company's own Lynxce application, in the browser (E1f).

On an enterprise instance whose provisioning configured the company's CenterApp
(:mod:`lynxce_app`), members no longer type a Lynxce code into the app. They authorize in a
browser (web page, desktop window, iOS/Android system sheet) with PKCE, Lynxce sends them
back to ``/api/auth/oidc/callback``, and this module:

1. exchanges the code with the application secret and verifies the id_token (signature,
   issuer, audience, nonce) and that ``org_id`` is this company;
2. finds or creates the member's account (``sub`` = Lynxce user id, the same link the
   directory uses) and admits it through the directory, so a member who left stays out and
   one who rejoined is enabled again;
3. keeps the refresh token and the member's 1-hour model key, encrypted. The key bills the
   company wallet within the member's quota; it is renewed with the refresh token before it
   expires, one renewal per member at a time (both rotate, and reusing an old refresh token
   after 10 seconds signs the member out of this application);
4. hands the browser a one-time login code, which the web page (``/login/oidc/complete``) or
   the app (``octop-bot://enterprise-login``) exchanges for a session as for any SSO sign-in.

Contract: Lynxce ``docs/integration/octop-enterprise.md`` §3, §4 and ``center-oidc.md``.
Design: ``docs/octop-bot-enterprise.md`` §13.14.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt

from octop.infra.auth.grant_lock import grant_lock
from octop.infra.auth.sso.id_token import verify_id_token
from octop.infra.auth.sso.pkce import new_pkce_pair
from octop.infra.auth.sso.public_base import build_redirect_uri
from octop.infra.auth.sso.redirect_after import sanitize_redirect_after
from octop.infra.crypto.fernet import decrypt_json, encrypt_json
from octop.infra.db.services import SharedServices
from octop.infra.desktop import bot_enterprise_enabled, bot_enterprise_org_id
from octop.infra.enterprise import lynxce_app
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.async_tasks import finish

logger = logging.getLogger(__name__)

CALLBACK_PATH = "/api/auth/oidc/callback"
APP_RETURN = "octop-bot://enterprise-login"
"""Where a sign-in started by the iOS/Android app returns (the app's own URL scheme)."""
NATIVE = "app"
"""``redirect_after`` of a login state the app started."""
STATE_TTL = 10 * 60
CODE_TTL = 2 * 60
RENEW_MARGIN = 5 * 60
"""Renew a member's key when it has less than this many seconds left."""


def available() -> bool:
    """Whether members of this instance sign in through the company's application."""
    return (
        bot_enterprise_enabled()
        and bot_enterprise_org_id() is not None
        and lynxce_app.credentials() is not None
    )


def _creds() -> lynxce_app.AppCredentials:
    creds = lynxce_app.credentials()
    if not bot_enterprise_enabled() or creds is None or bot_enterprise_org_id() is None:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    return creds


def start(
    services: SharedServices, *, public_base: str, redirect_after: str | None, native: bool
) -> tuple[str, str]:
    """Open a sign-in: ``(authorization_url, state)``. The caller sets the state cookie."""
    from octop.infra.enterprise.directory import lynxce_provider_id  # noqa: PLC0415

    creds = _creds()
    services.sso_repo.delete_expired()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier, challenge = new_pkce_pair()
    services.sso_repo.create_login_state(
        state=state,
        provider_id=lynxce_provider_id(services),
        nonce=nonce,
        code_verifier=verifier,
        redirect_after=NATIVE if native else sanitize_redirect_after(redirect_after),
        expires_at=int(time.time()) + STATE_TTL,
    )
    query = urlencode(
        {
            "response_type": "code",
            "client_id": creds.client_id,
            "redirect_uri": build_redirect_uri(public_base, CALLBACK_PATH),
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "scope": lynxce_app.SCOPES,
            "nonce": nonce,
        }
    )
    return f"{creds.issuer}{lynxce_app.AUTHORIZE_PATH}?{query}", state


def _return_url(public_base: str, native: bool, params: dict[str, str]) -> str:
    if native:
        return f"{APP_RETURN}#{urlencode(params)}"
    if "error" in params:
        return f"{public_base.rstrip('/')}/login?{urlencode({'oidc_error': params['error']})}"
    return f"{public_base.rstrip('/')}/login/oidc/complete#{urlencode(params)}"


async def complete(
    services: SharedServices,
    users: Any,
    *,
    code: str | None,
    state: str | None,
    error: str | None,
    public_base: str,
) -> str:
    """Finish a sign-in Lynxce sent back; the URL to send the browser to."""
    from octop.infra.enterprise.directory import lynxce_provider_id  # noqa: PLC0415

    login_state = (
        await asyncio.to_thread(services.sso_repo.take_login_state, state) if state else None
    )
    native = login_state is not None and login_state.redirect_after == NATIVE

    def fail(reason: str) -> str:
        return _return_url(public_base, native, {"error": reason})

    if login_state is None or login_state.provider_id != await asyncio.to_thread(
        lynxce_provider_id, services
    ):
        return fail("state")
    if error is not None:
        return fail("denied" if error == "access_denied" else "generic")
    if not code:
        return fail("generic")
    creds = _creds()
    try:
        tokens = await lynxce_app.exchange_code(
            creds,
            code=code,
            redirect_uri=build_redirect_uri(public_base, CALLBACK_PATH),
            code_verifier=login_state.code_verifier,
        )
        claims = await asyncio.to_thread(
            _verify, creds, str(tokens.get("id_token") or ""), login_state.nonce
        )
    except jwt.InvalidTokenError:
        logger.warning("enterprise sign-in: id_token refused", exc_info=True)
        return fail("invalid_token")
    except (lynxce_app.GrantRefused, OctopError, httpx.HTTPError, ValueError):
        logger.warning("enterprise sign-in: token exchange failed", exc_info=True)
        return fail("exchange")
    subject = claims.get("sub")
    key = tokens.get("lynxce_api_key")
    refresh_token = tokens.get("refresh_token")
    if (
        not isinstance(subject, str)
        or not subject
        or claims.get("org_id") != bot_enterprise_org_id()
    ):
        return fail("not_member")
    if not isinstance(key, str) or not key.startswith("sk-") or not isinstance(refresh_token, str):
        logger.error("enterprise sign-in: Lynxce sent no member key or refresh token")
        return fail("exchange")
    name = claims.get("name")
    try:
        user = await _admit(services, users, subject, name if isinstance(name, str) else "")
    except OctopError as exc:
        if exc.code is ErrorCode.ENTERPRISE_NOT_MEMBER:
            return fail("not_member")
        if exc.code is ErrorCode.USER_DISABLED:
            return fail("disabled")
        logger.warning("enterprise sign-in refused: %s", exc.code)
        return fail("generic")
    await finish(_keep(services, user.id, tokens))
    login_code = secrets.token_urlsafe(32)
    await asyncio.to_thread(
        services.sso_repo.attach_login_code,
        login_state.state,
        login_code,
        user.id,
        int(time.time()) + CODE_TTL,
    )
    params = {"code": login_code}
    if not native:
        params["redirect"] = login_state.redirect_after
    return _return_url(public_base, native, params)


def _jwks_client() -> httpx.Client:
    return httpx.Client(timeout=15.0, follow_redirects=False)


def _verify(creds: lynxce_app.AppCredentials, id_token: str, nonce: str) -> dict[str, Any]:
    with _jwks_client() as client:
        return verify_id_token(
            id_token,
            jwks_uri=creds.issuer + lynxce_app.JWKS_PATH,
            issuer=creds.issuer,
            client_id=creds.client_id,
            nonce=nonce,
            httpx=client,
        )


async def _admit(services: SharedServices, users: Any, subject: str, name: str) -> Any:
    """Find or create the member's account; the directory decides whether they get in."""
    from octop.infra.enterprise.directory import lynxce_provider_id  # noqa: PLC0415

    provider_id = await asyncio.to_thread(lynxce_provider_id, services)
    existing = await asyncio.to_thread(services.user_repo.get_by_sso, provider_id, subject)
    if existing is None:
        return await _admit_locked(services, users, provider_id, subject, name, None)
    # One sign-in per member at a time, so a failed one only ever undoes its own re-enable.
    async with grant_lock(services, existing.id, "enterprise-admit"):
        return await _admit_locked(services, users, provider_id, subject, name, existing)


async def _admit_locked(
    services: SharedServices,
    users: Any,
    provider_id: int,
    subject: str,
    name: str,
    existing: Any,
) -> Any:
    from octop.infra.cloud.bot_cloud.accounts import _still_left  # noqa: PLC0415
    from octop.infra.enterprise import directory  # noqa: PLC0415

    rejoining: Any = None
    if (
        existing is not None
        and existing.disabled
        and await asyncio.to_thread(users.disabled_reason, existing.id) == directory.LEFT_REASON
    ):
        # A member who left may have rejoined: the directory check below decides again.
        await users.enable(existing.username)
        rejoining = existing
    try:
        user = await users.resolve_or_create_sso_user(
            provider_id=provider_id, subject=subject, claims={"name": name}
        )
        await directory.admit(services, users, user.id)
    except Exception:
        await _still_left(users, rejoining)
        raise
    return user


# --- The member's refresh token and model key ----------------------------------------------


def _grant_ref(user_id: int) -> str:
    return f"enterprise.lynxce.grant.{user_id}"


def load_grant(services: SharedServices, user_id: int) -> dict[str, str] | None:
    repo = services.secret_repo
    ref = _grant_ref(user_id)
    blob = repo.get(ref)
    if not blob:
        return None
    data = decrypt_json(repo, ref + ".fernet", blob)
    token = data.get("refresh_token")
    if not isinstance(token, str) or not token:
        return None
    return {"refresh_token": token, "id_token": str(data.get("id_token") or "")}


def _save_grant(services: SharedServices, user_id: int, refresh_token: str, id_token: str) -> None:
    repo = services.secret_repo
    ref = _grant_ref(user_id)
    repo.put(
        ref,
        encrypt_json(repo, ref + ".fernet", {"refresh_token": refresh_token, "id_token": id_token}),
    )


def forget(services: SharedServices, user_id: int) -> None:
    """Drop the member's refresh token and key (left the company, or Lynxce refused them)."""
    from octop.infra.cloud.bot_cloud.accounts import forget_model_key  # noqa: PLC0415

    services.secret_repo.delete(_grant_ref(user_id))
    forget_model_key(services, user_id)


def _key_lock(services: SharedServices, user_id: int) -> Any:
    return grant_lock(services, user_id, "cloud-key")


def _store(services: SharedServices, user_id: int, tokens: dict[str, Any], id_token: str) -> Any:
    """Keep the refresh token, then the key, from a token response; ``None`` when it lacks
    either. The refresh token goes first: once Lynxce answered, the old one is spent."""
    from octop.infra.cloud.bot_cloud.accounts import (  # noqa: PLC0415
        KEY_SCOPES,
        ModelKey,
        _save_model_key,
    )

    key = tokens.get("lynxce_api_key")
    refresh_token = tokens.get("refresh_token")
    if not isinstance(key, str) or not key.startswith("sk-") or not isinstance(refresh_token, str):
        return None
    fresh_id_token = tokens.get("id_token")
    _save_grant(
        services,
        user_id,
        refresh_token,
        fresh_id_token if isinstance(fresh_id_token, str) else id_token,
    )
    lifetime = tokens.get("lynxce_api_key_expires_in")
    seconds = lifetime if isinstance(lifetime, int) and lifetime > 0 else 3600
    model_key = ModelKey(
        key_id="enterprise",
        secret=key,
        scopes=KEY_SCOPES,
        uncapped=True,
        expires_at=time.time() + seconds,
    )
    _save_model_key(services, user_id, model_key)
    return model_key


async def _keep(services: SharedServices, user_id: int, tokens: dict[str, Any]) -> None:
    async with _key_lock(services, user_id):
        await asyncio.to_thread(_store, services, user_id, tokens, "")


async def member_key(services: SharedServices, user_id: int, *, verify: bool = False) -> Any:
    """The member's key, renewed with their refresh token when it is about to expire (or,
    with ``verify``, when the gateway refuses it). Raises when the member must sign in again."""
    from octop.infra.auth import lynxce_cloud  # noqa: PLC0415
    from octop.infra.cloud.bot_cloud.accounts import load_model_key  # noqa: PLC0415

    async with _key_lock(services, user_id):
        key = await asyncio.to_thread(load_model_key, services, user_id)
        if (
            key is not None
            and key.expires_at is not None
            and key.expires_at - time.time() > RENEW_MARGIN
            and not (verify and await lynxce_cloud.model_key_rejected(key.secret))
        ):
            return key
        grant = await asyncio.to_thread(load_grant, services, user_id)
        if grant is None:
            raise OctopError.localized(ErrorCode.ENTERPRISE_BROWSER_SIGN_IN)
        return await finish(_renew(services, user_id, grant))


async def _renew(services: SharedServices, user_id: int, grant: dict[str, str]) -> Any:
    """Runs under the member's key lock: refresh tokens rotate, so never two at once."""
    try:
        tokens = await lynxce_app.refresh(_creds(), grant["refresh_token"])
    except lynxce_app.GrantRefused:
        # Left the company, signed out everywhere, or the application was stopped.
        await asyncio.to_thread(forget, services, user_id)
        raise OctopError.localized(ErrorCode.ENTERPRISE_BROWSER_SIGN_IN) from None
    model_key = await asyncio.to_thread(_store, services, user_id, tokens, grant["id_token"])
    if model_key is None:
        logger.error("enterprise key renewal: Lynxce sent no member key or refresh token")
        raise OctopError.localized(ErrorCode.ENTERPRISE_DIRECTORY_UNAVAILABLE)
    return model_key
