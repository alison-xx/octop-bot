"""Enterprise instance with the company's own Lynxce application (E1f): directory reads with
the application secret, sign-in admission by single-member reads, and the signed webhook."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
from typing import Any

import httpx
import pytest

from octop.api.routers import enterprise as enterprise_router
from octop.infra.enterprise import directory, lynxce_app
from octop.infra.enterprise.roles import seed_enterprise_roles
from octop.infra.errors import OctopError

ORG = "org-acme"
CLIENT_ID = "octop-acme"
CLIENT_SECRET = "lcs_test"
WEBHOOK_SECRET = "whsec_test"
DEPARTMENTS = [
    {"id": "d-root", "name": "总部", "parentId": None, "sortOrder": 0},
    {"id": "d-sales", "name": "销售部", "parentId": "d-root", "sortOrder": 1},
]


def _member(user_id: str, role: str = "member", department: str | None = None, **kw: Any):
    return {"userId": user_id, "role": role, "status": "active", "departmentId": department, **kw}


@pytest.fixture
def company(env, monkeypatch):
    c, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_ORG_ID", ORG)
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_WEBHOOK_SECRET", WEBHOOK_SECRET)
    monkeypatch.setattr(directory, "_last_sync", 0.0)
    seed_enterprise_roles(srv.services.db)
    state: dict[str, Any] = {"members": [], "org": ORG, "departments": DEPARTMENTS, "calls": []}
    expected_auth = "Basic " + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()

    def lynxce(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "center.lynxce.cn"
        assert request.headers["Authorization"] == expected_auth
        path = request.url.path
        state["calls"].append(path)
        if path == lynxce_app.SNAPSHOT_PATH:
            data = {
                "organization": {"id": state["org"], "name": "Acme"},
                "departments": state["departments"],
                "members": state["members"],
                "generatedAt": "2026-12-09T08:00:00.000Z",
            }
            return httpx.Response(200, json={"code": 0, "data": data})
        prefix = lynxce_app.MEMBER_PATH.format(user_id="")
        if path.startswith(prefix):
            wanted = path[len(prefix) :]
            for member in state["members"]:
                if member["userId"] == wanted:
                    return httpx.Response(200, json={"code": 0, "data": member})
            return httpx.Response(
                404, json={"error": {"code": "member_not_found", "message": "no"}}
            )
        raise AssertionError(path)

    real_client = lynxce_app._client

    def client(creds: lynxce_app.AppCredentials) -> httpx.AsyncClient:
        made = real_client(creds)
        made._transport = httpx.MockTransport(lynxce)
        return made

    monkeypatch.setattr(lynxce_app, "_client", client)

    async def no_member_session(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("the application reads the directory, not a member's session")

    monkeypatch.setattr(directory.lynxce_cloud, "request_cloud", no_member_session)
    return c, srv, auth, state


async def _lynxce_user(srv: Any, subject: str) -> int:
    provider_id = directory.lynxce_provider_id(srv.services)
    user = await srv.user_manager.resolve_or_create_sso_user(
        provider_id=provider_id, subject=subject, claims={"name": subject}
    )
    return int(user.id)


def _signed(body: bytes, *, at: int | None = None, secret: str = WEBHOOK_SECRET) -> str:
    stamp = str(int(time.time()) if at is None else at)
    digest = hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return f"t={stamp},v1={digest}"


def _event(kind: str, user_id: str | None = None, org: str = ORG) -> bytes:
    data: dict[str, Any] = {"organizationId": org}
    if user_id is not None:
        data["userId"] = user_id
    return json.dumps(
        {
            "id": f"evt_{kind}_{user_id}",
            "type": kind,
            "version": "v1",
            "appId": CLIENT_ID,
            "createdAt": "2026-12-09T08:00:00.000Z",
            "data": data,
        }
    ).encode()


async def _post(c: Any, body: bytes, signature: str | None = None) -> Any:
    headers = {"Content-Type": "application/json"}
    if signature is not None:
        headers["X-Lynxce-Signature"] = signature
    return await c.post("/api/enterprise/directory/webhook", content=body, headers=headers)


async def _applied() -> None:
    await asyncio.gather(*list(enterprise_router._webhook_tasks))


def test_signature_rules() -> None:
    body = b'{"id":"evt"}'
    now = 1_800_000_000
    good = _signed(body, at=now)
    assert lynxce_app.verify_signature(WEBHOOK_SECRET, good, body, now=now)
    # During a secret rotation Lynxce sends two signatures; either one is enough.
    rotated = good.replace("v1=", "v1=" + "0" * 64 + ",v1=")
    assert lynxce_app.verify_signature(WEBHOOK_SECRET, rotated, body, now=now)
    assert not lynxce_app.verify_signature(WEBHOOK_SECRET, good, body + b" ", now=now)
    assert not lynxce_app.verify_signature("whsec_other", good, body, now=now)
    assert lynxce_app.verify_signature(WEBHOOK_SECRET, good, body, now=now + 300)
    assert not lynxce_app.verify_signature(WEBHOOK_SECRET, good, body, now=now + 301)
    assert not lynxce_app.verify_signature(WEBHOOK_SECRET, good, body, now=now - 301)
    for broken in (None, "", "v1=abc", f"t=x,{good.split(',')[1]}", f"t={now}"):
        assert not lynxce_app.verify_signature(WEBHOOK_SECRET, broken, body, now=now)


async def test_sync_reads_the_directory_with_the_application(company):
    c, srv, auth, state = company
    owner = await _lynxce_user(srv, "lx-owner")
    leaver = await _lynxce_user(srv, "lx-leaver")
    state["members"] = [_member("lx-owner", "owner", "d-sales")]

    # The operator has no Lynxce session; with the application it needs none.
    r = await c.post("/api/enterprise/directory/sync", headers=auth)
    assert r.status_code == 200, r.text
    assert (r.json()["departments"], r.json()["members"]) == (2, 1)
    repo = srv.services.user_repo
    assert repo.get(owner).role == "org_owner"
    assert repo.get(leaver).disabled and repo.get(leaver).employment_status == "left"


@pytest.mark.parametrize("broken", ["other company", "nobody active"])
async def test_a_broken_snapshot_changes_nothing(company, broken):
    c, srv, auth, state = company
    member = await _lynxce_user(srv, "lx-ann")
    if broken == "other company":
        state["org"], state["members"] = "org-other", [_member("lx-ann")]
    else:
        state["members"] = [_member("lx-ann", status="suspended")]
    r = await c.post("/api/enterprise/directory/sync", headers=auth)
    assert r.status_code == 502, r.text
    assert r.json()["error"]["code"] == "ENTERPRISE_DIRECTORY_UNAVAILABLE"
    assert not srv.services.user_repo.get(member).disabled


async def test_sign_in_reads_only_that_member(company):
    _c, srv, _auth, state = company
    ann = await _lynxce_user(srv, "lx-ann")
    bob = await _lynxce_user(srv, "lx-bob")
    eve = await _lynxce_user(srv, "lx-eve")
    state["members"] = [
        _member("lx-owner", "owner"),
        _member("lx-ann", "admin", "d-sales"),
        _member("lx-eve", status="suspended"),
    ]

    await directory.admit(srv.services, srv.user_manager, ann)
    assert srv.services.user_repo.get(ann).role == "org_admin"
    for refused in (bob, eve):
        with pytest.raises(OctopError) as caught:
            await directory.admit(srv.services, srv.user_manager, refused)
        assert caught.value.code == "ENTERPRISE_NOT_MEMBER"
        assert srv.services.user_repo.get(refused).disabled
    member_reads = [p for p in state["calls"] if p != lynxce_app.SNAPSHOT_PATH]
    assert len(member_reads) == 3


async def test_webhook_refuses_what_lynxce_did_not_sign(company, monkeypatch):
    c, srv, _auth, state = company
    ann = await _lynxce_user(srv, "lx-ann")
    body = _event("org.member.removed", "lx-ann")

    assert (await _post(c, body)).status_code == 401
    assert (await _post(c, body, _signed(body, secret="whsec_guess"))).status_code == 401
    stale = _signed(body, at=int(time.time()) - 600)
    assert (await _post(c, body, stale)).status_code == 401
    assert state["calls"] == [] and not srv.services.user_repo.get(ann).disabled

    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE_WEBHOOK_SECRET")
    r = await _post(c, body, _signed(body))
    assert r.status_code == 502  # not provisioned yet: Lynxce retries later

    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "0")
    assert (await _post(c, body, _signed(body))).status_code == 404


async def test_webhook_applies_member_changes(company):
    c, srv, _auth, state = company
    owner = await _lynxce_user(srv, "lx-owner")
    ann = await _lynxce_user(srv, "lx-ann")
    state["members"] = [_member("lx-owner", "owner"), _member("lx-ann", "member", "d-sales")]
    await directory.sync_from_app(srv.services, srv.user_manager)
    repo = srv.services.user_repo

    # Promoted: Lynxce says admin now. The event is only a hint; the read-back decides.
    state["members"][1]["role"] = "admin"
    body = _event("org.member.role_changed", "lx-ann")
    r = await _post(c, body, _signed(body))
    assert r.status_code == 202 and r.json() == {"received": True}
    await _applied()
    assert repo.get(ann).role == "org_admin"

    # The same event again, or an older one arriving late, changes nothing extra.
    r = await _post(c, body, _signed(body))
    await _applied()
    assert repo.get(ann).role == "org_admin"

    # Removed from the company: disabled and signed out.
    state["members"] = [_member("lx-owner", "owner")]
    body = _event("org.member.removed", "lx-ann")
    assert (await _post(c, body, _signed(body))).status_code == 202
    await _applied()
    assert repo.get(ann).disabled and repo.get(ann).employment_status == "left"
    assert not repo.get(owner).disabled


async def test_webhook_new_department_and_tree_changes_reload_the_directory(company):
    c, srv, _auth, state = company
    await _lynxce_user(srv, "lx-ann")
    state["members"] = [_member("lx-owner", "owner"), _member("lx-ann", "member", "d-sales")]
    await directory.sync_from_app(srv.services, srv.user_manager)

    state["departments"] = [*DEPARTMENTS, {"id": "d-east", "name": "华东", "parentId": "d-sales"}]
    state["members"][1]["departmentId"] = "d-east"
    body = _event("org.member.department_changed", "lx-ann")
    assert (await _post(c, body, _signed(body))).status_code == 202
    await _applied()
    names = {d.name for d in srv.services.org_department_repo.list_all()}
    assert "华东" in names

    state["departments"] = [*DEPARTMENTS, {"id": "d-west", "name": "华西", "parentId": "d-sales"}]
    state["members"][1]["departmentId"] = None
    body = _event("org.departments.changed")
    assert (await _post(c, body, _signed(body))).status_code == 202
    await _applied()
    names = {d.name for d in srv.services.org_department_repo.list_all()}
    assert "华西" in names and "华东" not in names


async def test_webhook_for_another_company_is_acknowledged_and_ignored(company):
    c, srv, _auth, state = company
    ann = await _lynxce_user(srv, "lx-ann")
    body = _event("org.member.removed", "lx-ann", org="org-other")
    r = await _post(c, body, _signed(body))
    assert r.status_code == 202 and r.json() == {"received": False}
    assert state["calls"] == [] and not srv.services.user_repo.get(ann).disabled


async def test_reconcile_job_applies_the_directory(company):
    _c, srv, _auth, state = company
    leaver = await _lynxce_user(srv, "lx-leaver")
    state["members"] = [_member("lx-owner", "owner")]
    jobs: dict[str, Any] = {}

    class Cron:
        def schedule_system_job(self, job_id: str, *, trigger: str, func: Any) -> None:
            jobs[job_id] = (trigger, func)

    directory.install_reconcile_job(Cron(), lambda: srv.services, lambda: srv.app_runtime)
    trigger, run = jobs[directory.RECONCILE_JOB_ID]
    assert trigger == "cron:*/15 * * * *"
    await run()
    assert srv.services.user_repo.get(leaver).disabled
