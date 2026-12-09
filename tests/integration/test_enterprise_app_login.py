"""Enterprise instance (E1f): members sign in in the browser through the company's Lynxce
application, and their model key (billed to the company) is renewed with the refresh token."""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from octop.infra.cloud.bot_cloud import accounts
from octop.infra.enterprise import app_login, directory, lynxce_app
from octop.infra.enterprise.roles import seed_enterprise_roles
from octop.infra.errors import OctopError

ORG = "org-acme"
CLIENT_ID = "octop-acme"
ISSUER = lynxce_app.ISSUER
_PRIVATE = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_JWK = {**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_PRIVATE.public_key())), "kid": "k1"}


def _id_token(nonce: str | None, *, sub: str = "lx-ann", org: str = ORG, **extra: Any) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": CLIENT_ID,
        "sub": sub,
        "iat": now,
        "exp": now + 3600,
        "name": "Ann",
        "org_id": org,
        "org_kind": "enterprise",
        "org_role": "admin",
        **extra,
    }
    if nonce is not None:
        claims["nonce"] = nonce
    return jwt.encode(claims, _PRIVATE, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture
def company(env, monkeypatch):
    c, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_ORG_ID", ORG)
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_CLIENT_SECRET", "lcs_test")
    monkeypatch.setenv("OCTOP_BOT_CLOUD", "1")
    monkeypatch.setattr(directory, "_last_sync", 0.0)
    seed_enterprise_roles(srv.services.db)
    state: dict[str, Any] = {
        "members": [
            {"userId": "lx-owner", "role": "owner", "status": "active"},
            {"userId": "lx-ann", "role": "admin", "status": "active"},
        ],
        "nonce": None,
        "id_token": None,
        "issued": 0,
        "refresh_forms": [],
        "refuse_refresh": False,
        "no_key": False,
    }

    def lynxce(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == lynxce_app.TOKEN_PATH:
            assert request.headers["Authorization"].startswith("Basic ")
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["refresh_token"]:
                state["refresh_forms"].append(form)
                if state["refuse_refresh"]:
                    return httpx.Response(400, json={"error": "invalid_grant"})
            else:
                assert form["code"] == ["ssoc_ok"]
                assert form["code_verifier"][0]
            state["issued"] += 1
            n = state["issued"]
            body = {
                "token_type": "Bearer",
                "access_token": f"ssot.{n}",
                "expires_in": 3600,
                "id_token": state["id_token"] or _id_token(state["nonce"]),
                "refresh_token": f"ssorf.{n}",
                "lynxce_api_key": f"sk-member-{n}",
                "lynxce_api_key_expires_in": 3600,
            }
            if state["no_key"]:
                del body["lynxce_api_key"]
            return httpx.Response(200, json=body)
        prefix = lynxce_app.MEMBER_PATH.format(user_id="")
        if path.startswith(prefix):
            for member in state["members"]:
                if member["userId"] == path[len(prefix) :]:
                    return httpx.Response(200, json={"code": 0, "data": member})
            return httpx.Response(404, json={"error": {"code": "member_not_found"}})
        raise AssertionError(path)

    real_client = lynxce_app._client

    def client(creds: lynxce_app.AppCredentials) -> httpx.AsyncClient:
        made = real_client(creds)
        made._transport = httpx.MockTransport(lynxce)
        return made

    def jwks(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == ISSUER + lynxce_app.JWKS_PATH
        return httpx.Response(200, json={"keys": [_JWK]})

    monkeypatch.setattr(lynxce_app, "_client", client)
    monkeypatch.setattr(
        app_login, "_jwks_client", lambda: httpx.Client(transport=httpx.MockTransport(jwks))
    )

    async def accepted(_secret: str) -> bool:
        return False

    monkeypatch.setattr(accounts.lynxce_cloud, "model_key_rejected", accepted)
    return c, srv, auth, state


async def _start(c: Any, state: dict[str, Any], **params: str) -> str:
    r = await c.get("/api/enterprise/login", params=params)
    assert r.status_code == 302, r.text
    location = urlsplit(r.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == (
        ISSUER + lynxce_app.AUTHORIZE_PATH
    )
    query = {k: v[0] for k, v in parse_qs(location.query).items()}
    assert query["client_id"] == CLIENT_ID
    assert query["scope"] == "openid profile org offline_access model"
    assert query["code_challenge_method"] == "S256" and len(query["code_challenge"]) == 43
    assert query["redirect_uri"] == "http://testserver/api/auth/oidc/callback"
    state["nonce"] = query["nonce"]
    return query["state"]


async def _callback(c: Any, login_state: str, **params: str) -> str:
    r = await c.get("/api/auth/oidc/callback", params={"state": login_state, **params})
    assert r.status_code == 302, r.text
    return str(r.headers["location"])


def _fragment(location: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(location).fragment).items()}


async def test_login_is_hidden_without_the_application(env, monkeypatch):
    c, _srv, _auth = env
    assert (await c.get("/api/enterprise/login")).status_code == 404
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_ORG_ID", ORG)
    assert (await c.get("/api/enterprise/login")).status_code == 404
    info = (await c.get("/api/octop-bot/server-info")).json()
    assert "lynxce_browser" not in info["sign_in"]


async def test_web_sign_in_admits_the_member_with_a_company_key(company):
    c, srv, _auth, state = company
    assert (await c.get("/api/octop-bot/server-info")).json()["sign_in"] == ["lynxce_browser"]

    login_state = await _start(c, state, redirect="/bots")
    location = await _callback(c, login_state, code="ssoc_ok")
    assert location.startswith("http://testserver/login/oidc/complete#")
    fragment = _fragment(location)
    assert fragment["redirect"] == "/bots"

    r = await c.post("/api/auth/oidc/exchange", json={"code": fragment["code"]})
    assert r.status_code == 200, r.text
    assert r.json()["cloud"] is True  # the apps open wallet and cloud features on this
    user_id = r.json()["user"]["id"]
    row = srv.services.user_repo.get(user_id)
    assert row.sso_subject == "lx-ann" and row.role == "org_admin"
    key = accounts.load_model_key(srv.services, user_id)
    assert key.secret == "sk-member-1" and key.expires_at > time.time() + 3000
    assert app_login.load_grant(srv.services, user_id)["refresh_token"] == "ssorf.1"
    # The one-time code is spent, and the same Lynxce login cannot be replayed.
    again = await c.post("/api/auth/oidc/exchange", json={"code": fragment["code"]})
    assert again.status_code == 400
    assert "error=state" in await _callback(c, login_state, code="ssoc_ok")


async def test_app_sign_in_returns_to_the_app(company):
    c, _srv, _auth, state = company
    login_state = await _start(c, state, client="app")
    location = await _callback(c, login_state, code="ssoc_ok")
    assert location.startswith("octop-bot://enterprise-login#")
    assert set(_fragment(location)) == {"code"}
    cancelled = await _start(c, state, client="app")
    location = await _callback(c, cancelled, error="access_denied")
    assert location == "octop-bot://enterprise-login#error=denied"


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("other company", "not_member"),
        ("left the company", "not_member"),
        ("wrong nonce", "invalid_token"),
        ("no member key", "exchange"),
    ],
)
async def test_sign_in_refusals(company, case, reason):
    c, srv, _auth, state = company
    login_state = await _start(c, state)
    if case == "other company":
        state["id_token"] = _id_token(state["nonce"], org="org-other")
    elif case == "left the company":
        state["members"] = state["members"][:1]
    elif case == "wrong nonce":
        state["id_token"] = _id_token("replayed")
    else:
        state["no_key"] = True
    location = await _callback(c, login_state, code="ssoc_ok")
    assert location == f"http://testserver/login?oidc_error={reason}"
    row = srv.services.user_repo.get_by_sso(directory.lynxce_provider_id(srv.services), "lx-ann")
    assert row is None or row.disabled
    assert row is None or accounts.load_model_key(srv.services, row.id) is None


async def test_member_key_is_renewed_before_it_expires(company):
    c, srv, _auth, state = company
    login_state = await _start(c, state)
    fragment = _fragment(await _callback(c, login_state, code="ssoc_ok"))
    user_id = (await c.post("/api/auth/oidc/exchange", json={"code": fragment["code"]})).json()[
        "user"
    ]["id"]

    key = await accounts.ensure_model_key(srv.services, user_id, verify=True)
    assert key.secret == "sk-member-1" and state["refresh_forms"] == []

    stale = accounts.load_model_key(srv.services, user_id)
    accounts._save_model_key(
        srv.services, user_id, accounts.replace(stale, expires_at=time.time() + 60)
    )
    from octop.infra.agents.providers.lynxce import cloud_model_key

    assert await cloud_model_key(srv.services, user_id) == "sk-member-2"
    assert state["refresh_forms"][0]["refresh_token"] == ["ssorf.1"]
    assert app_login.load_grant(srv.services, user_id)["refresh_token"] == "ssorf.2"

    # Lynxce refuses the refresh token (left, signed out everywhere): sign in again.
    accounts._save_model_key(
        srv.services, user_id, accounts.replace(stale, expires_at=time.time() - 1)
    )
    state["refuse_refresh"] = True
    with pytest.raises(OctopError) as caught:
        await accounts.ensure_model_key(srv.services, user_id)
    assert caught.value.code == "ENTERPRISE_BROWSER_SIGN_IN"
    assert app_login.load_grant(srv.services, user_id) is None
    assert accounts.load_model_key(srv.services, user_id) is None


async def test_code_sign_in_is_refused_on_a_company_instance(company, monkeypatch):
    _c, srv, _auth, _state = company
    discarded: list[Any] = []

    async def discard(session: Any) -> None:
        discarded.append(session)

    monkeypatch.setattr(accounts.lynxce_cloud, "discard_session", discard)
    session = object()
    with pytest.raises(OctopError) as caught:
        await accounts.provision(srv.services, srv.user_manager, session)  # type: ignore[arg-type]
    assert caught.value.code == "ENTERPRISE_BROWSER_SIGN_IN"
    assert discarded == [session]


async def test_the_first_member_signs_in_before_setup(patched_app_client, monkeypatch):
    c, srv, _home = patched_app_client
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_ORG_ID", ORG)
    assert srv.user_manager.count() == 0
    # Without the company's application the fresh instance stays locked.
    assert (await c.get("/api/enterprise/login")).status_code == 503
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_CLIENT_SECRET", "lcs_test")
    assert (await c.get("/api/enterprise/login")).status_code == 302
    callback = await c.get("/api/auth/oidc/callback", params={"state": "x"})
    assert callback.status_code == 302
    assert (await c.post("/api/enterprise/directory/webhook", content=b"{}")).status_code != 503
    assert (await c.get("/api/enterprise/me")).status_code == 503
