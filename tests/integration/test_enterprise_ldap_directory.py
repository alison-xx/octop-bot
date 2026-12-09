"""LDAP directory sync on a private enterprise deployment (docs/ldap.md, E3)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from octop.infra.enterprise import ldap_directory
from octop.infra.enterprise.directory import LEFT_REASON
from octop.infra.enterprise.license import state as license_state
from tests.support.ldap_fake import (
    FakeLdapDirectory,
    FakeLdapGroup,
    FakeLdapOu,
    FakeLdapUser,
)

BASE_DN = "dc=example,dc=org"
SERVICE_DN = f"uid=svc-octop,ou=service,{BASE_DN}"
COMPANY = f"ou=Company,{BASE_DN}"
GROUPS = f"ou=departments,{BASE_DN}"
SYNC = "/api/enterprise/directory/sync"

_CONFIG: dict[str, Any] = {
    "enabled": True,
    "server_url": "ldap://directory.example.org",
    "start_tls": True,
    "bind_dn": SERVICE_DN,
    "bind_password": "bindpw",
    "user_base_dn": BASE_DN,
    "subject_attribute": "entryUUID",
    "auto_provision": True,
    "department_source": "ou",
    "department_base_dn": COMPANY,
}


@pytest.fixture(autouse=True)
def private_enterprise(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.delenv("OCTOP_BOT_CLOUD", raising=False)
    monkeypatch.delenv("OCTOP_BOT_WEB", raising=False)
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE_ORG_ID", raising=False)
    # Seats are covered by test_enterprise_license_api; these cases need more accounts.
    monkeypatch.setattr(license_state, "UNLICENSED_SEATS", 50)
    license_state._clear_access_cache()


def _person(name: str, ou_path: str, **extra: list[str]) -> FakeLdapUser:
    """``ou_path`` like ``"Engineering/Backend"``; empty puts the entry under the company."""
    ous = "".join(f"ou={part}," for part in reversed(ou_path.split("/")) if part)
    return FakeLdapUser(
        dn=f"uid={name},{ous}{COMPANY}",
        password=f"{name}pw",
        username=name,
        display_name=name.title(),
        extra={"entryUUID": [f"uuid-{name}"], **extra},
    )


@pytest.fixture
def directory(monkeypatch: pytest.MonkeyPatch) -> FakeLdapDirectory:
    fake = FakeLdapDirectory(bind_dn=SERVICE_DN, bind_password="bindpw")
    fake.ous = [
        FakeLdapOu(COMPANY, "Company"),
        FakeLdapOu(f"ou=Engineering,{COMPANY}", "Engineering"),
        FakeLdapOu(f"ou=Backend,ou=Engineering,{COMPANY}", "Backend"),
        FakeLdapOu(f"ou=Sales,{COMPANY}", "Sales"),
        FakeLdapOu(f"ou=Marketing,{COMPANY}", "Marketing"),
    ]
    for name, path in (
        ("alice", "Engineering/Backend"),
        ("bob", "Sales"),
        ("carol", ""),
        ("dave", "Engineering"),
    ):
        fake.add(_person(name, path))
    return fake.install(monkeypatch)


async def _setup(client: httpx.AsyncClient, auth: dict[str, str], **over: Any) -> None:
    saved = await client.put("/api/auth/ldap/config", headers=auth, json={**_CONFIG, **over})
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["directory_sync_available"] is True
    assert body["department_source"] == over.get("department_source", "ou")


async def _login(client: httpx.AsyncClient, name: str) -> httpx.Response:
    return await client.post("/api/auth/login", json={"username": name, "password": f"{name}pw"})


def _departments(srv: Any) -> dict[str, Any]:
    return {r.name: r for r in srv.services.org_department_repo.list_all()}


def _member(srv: Any, name: str) -> Any:
    return srv.services.user_repo.get_by_username(name)


async def _sign_everyone_in(client: httpx.AsyncClient, *names: str) -> None:
    for name in names:
        assert (await _login(client, name)).status_code == 200


async def test_ou_departments_members_and_sign_in(env: Any, directory: FakeLdapDirectory) -> None:
    client, srv, auth = env
    await _setup(client, auth)
    await _sign_everyone_in(client, "alice", "bob", "carol", "dave")

    res = await client.post(SYNC, headers=auth)
    assert res.status_code == 200, res.text
    assert res.json() == {
        "organization_name": None,
        "departments": 4,
        "members": 4,
        "left": 0,
        "disabled_departments": 0,
    }
    departments = _departments(srv)
    assert set(departments) == {"Engineering", "Backend", "Sales", "Marketing"}
    assert departments["Backend"].parent_id == departments["Engineering"].department_id
    assert _member(srv, "alice").department_id == departments["Backend"].department_id
    assert _member(srv, "bob").department_id == departments["Sales"].department_id
    assert _member(srv, "carol").department_id is None  # directly under the company
    assert _member(srv, "dave").department_id == departments["Engineering"].department_id

    listed = (await client.get("/api/enterprise/departments", headers=auth)).json()
    assert {d["name"]: d["member_count"] for d in listed}["Backend"] == 1
    me = (await client.get("/api/enterprise/me", headers=auth)).json()
    assert me["directory"] == "ldap"

    # Moving in the directory: the next sign-in follows, with no sync in between.
    directory.users[1].dn = f"uid=bob,ou=Marketing,{COMPANY}"
    assert (await _login(client, "bob")).status_code == 200
    assert _member(srv, "bob").department_id == departments["Marketing"].department_id


async def test_switching_to_groups_keeps_matching_departments(
    env: Any, directory: FakeLdapDirectory
) -> None:
    client, srv, auth = env
    await _setup(client, auth)
    await _sign_everyone_in(client, "alice", "bob")
    assert (await client.post(SYNC, headers=auth)).status_code == 200
    before = {name: row.department_id for name, row in _departments(srv).items()}
    rule = await client.put(
        "/api/enterprise/assignments/model/demo",
        headers=auth,
        json={
            "rules": [
                {"subject_type": "department", "subject_id": before["Sales"], "mode": "available"}
            ]
        },
    )

    alice_dn, bob_dn = directory.users[0].dn, directory.users[1].dn
    directory.groups = [
        FakeLdapGroup(f"cn=Engineering,{GROUPS}", "Engineering", members=(f"cn=Backend,{GROUPS}",)),
        FakeLdapGroup(f"cn=Backend,{GROUPS}", "Backend", members=(alice_dn,)),
        FakeLdapGroup(f"cn=Sales,{GROUPS}", "Sales", members=(bob_dn,)),
        FakeLdapGroup(f"cn=Support,{GROUPS}", "Support"),
    ]
    await _setup(client, auth, department_source="group", department_base_dn=GROUPS)
    res = await client.post(SYNC, headers=auth)
    assert res.status_code == 200, res.text
    assert res.json()["disabled_departments"] == 1  # Marketing: only an OU

    after = _departments(srv)
    for name in ("Engineering", "Backend", "Sales"):
        assert after[name].department_id == before[name], name
        assert after[name].disabled_at is None
    assert after["Marketing"].disabled_at is not None
    assert after["Support"].department_id not in before.values()
    assert after["Backend"].parent_id == after["Engineering"].department_id
    assert _member(srv, "alice").department_id == before["Backend"]
    assert _member(srv, "bob").department_id == before["Sales"]
    if rule.status_code == 200:
        # The rule naming Sales still names the same department.
        rules = (await client.get("/api/enterprise/assignments/model/demo", headers=auth)).json()
        assert before["Sales"] in str(rules)

    listed = {
        d["name"]: d for d in (await client.get("/api/enterprise/departments", headers=auth)).json()
    }
    assert listed["Marketing"]["disabled"] is True
    assert listed["Sales"]["disabled"] is False


@pytest.mark.parametrize(
    "flag",
    [
        {"userAccountControl": ["514"]},  # AD: ACCOUNTDISABLE
        {"nsAccountLock": ["TRUE"]},  # 389 / OpenLDAP
        {"pwdAccountLockedTime": ["000001010000Z"]},  # ppolicy, locked by an administrator
        None,  # deleted from the directory
    ],
)
async def test_leavers_go_to_handover_and_come_back(
    env: Any, directory: FakeLdapDirectory, flag: dict[str, list[str]] | None
) -> None:
    client, srv, auth = env
    await _setup(client, auth)
    await _sign_everyone_in(client, "alice", "bob", "carol", "dave")
    assert (await client.post(SYNC, headers=auth)).status_code == 200
    bob = directory.users[1]
    if flag is None:
        directory.users.remove(bob)
    else:
        bob.extra.update(flag)

    res = await client.post(SYNC, headers=auth)
    assert res.status_code == 200, res.text
    assert res.json()["left"] == 1
    row = _member(srv, "bob")
    assert row.employment_status == "left"  # E1g lists exactly these for handover
    assert row.disabled
    assert srv.user_manager.disabled_reason(row.id) == LEFT_REASON
    assert row.department_id is not None  # kept: the handover shows where they worked
    assert (await _login(client, "bob")).status_code != 200
    assert _member(srv, "alice").employment_status == "active"

    # Back in the directory: the next sync brings them back.
    if flag is None:
        directory.users.append(bob)
    else:
        for key in flag:
            bob.extra.pop(key)
    assert (await client.post(SYNC, headers=auth)).status_code == 200
    assert ldap_directory.last_sync(srv.services)["returned"] == 1  # type: ignore[index]
    row = _member(srv, "bob")
    assert row.employment_status == "active" and not row.disabled
    assert (await _login(client, "bob")).status_code == 200


async def test_a_temporary_lockout_is_not_leaving(env: Any, directory: FakeLdapDirectory) -> None:
    client, srv, auth = env
    await _setup(client, auth)
    await _sign_everyone_in(client, "bob")
    directory.users[1].extra["pwdAccountLockedTime"] = ["20261209010203Z"]
    directory.users[1].extra["userAccountControl"] = ["528"]  # AD LOCKOUT bit only
    assert (await client.post(SYNC, headers=auth)).status_code == 200
    assert _member(srv, "bob").employment_status == "active"
    assert not _member(srv, "bob").disabled


async def test_mass_leaving_needs_confirming(env: Any, directory: FakeLdapDirectory) -> None:
    client, srv, auth = env
    await _setup(client, auth)
    await _sign_everyone_in(client, "alice", "bob", "carol", "dave")
    # A wrong user base DN looks like everyone left.
    directory.users = [u for u in directory.users if u.username == "alice"]

    res = await client.post(SYNC, headers=auth)
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "ENTERPRISE_DIRECTORY_MASS_LEAVE"
    assert res.json()["error"]["details"] == {"leaving": 3, "active": 4}
    assert _member(srv, "bob").employment_status == "active"  # nothing changed
    assert _departments(srv) == {}

    forced = await client.post(SYNC, params={"force": "true"}, headers=auth)
    assert forced.status_code == 200 and forced.json()["left"] == 3
    assert _member(srv, "bob").employment_status == "left"


async def test_an_empty_directory_never_offboards_on_its_own(
    env: Any, directory: FakeLdapDirectory
) -> None:
    client, srv, auth = env
    await _setup(client, auth)
    await _sign_everyone_in(client, "alice")
    directory.users = []
    assert (await client.post(SYNC, headers=auth)).status_code == 409
    assert await ldap_directory.run_if_due(srv.services, srv.user_manager) is False
    assert _member(srv, "alice").employment_status == "active"


async def test_an_administrator_disable_is_not_undone(
    env: Any, directory: FakeLdapDirectory
) -> None:
    client, srv, auth = env
    await _setup(client, auth)
    await _sign_everyone_in(client, "alice", "bob")
    await srv.user_manager.disable("bob")  # the company's own decision, no directory reason
    assert (await client.post(SYNC, headers=auth)).status_code == 200
    assert (await _login(client, "bob")).status_code != 200
    assert _member(srv, "bob").disabled


async def test_schedule(env: Any, directory: FakeLdapDirectory) -> None:
    client, srv, auth = env
    await _setup(client, auth, directory_sync_hours=6)
    await _sign_everyone_in(client, "alice")
    services, users = srv.services, srv.user_manager
    assert await ldap_directory.run_if_due(services, users, now=1_000_000) is True
    last = ldap_directory.last_sync(services)
    assert last is not None and last["departments"] == 4
    at = last["at"]
    assert await ldap_directory.run_if_due(services, users, now=at + 5 * 3600) is False
    assert await ldap_directory.run_if_due(services, users, now=at + 6 * 3600) is True
    await _setup(client, auth, directory_sync_hours=0)
    assert await ldap_directory.run_if_due(services, users, now=at + 99 * 3600) is False


async def test_not_on_other_instances(
    env: Any, directory: FakeLdapDirectory, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, srv, auth = env
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE")
    license_state._clear_access_cache()
    saved = await client.put("/api/auth/ldap/config", headers=auth, json=_CONFIG)
    assert saved.json()["directory_sync_available"] is False
    assert (await _login(client, "alice")).status_code == 200
    assert _member(srv, "alice").department_id is None
    assert srv.services.org_department_repo.list_all() == []
    assert await ldap_directory.run_if_due(srv.services, srv.user_manager) is False


async def test_coming_back_signs_in_before_the_next_sync(
    env: Any, directory: FakeLdapDirectory
) -> None:
    client, srv, auth = env
    await _setup(client, auth)
    await _sign_everyone_in(client, "alice", "bob", "carol", "dave")
    assert (await client.post(SYNC, headers=auth)).status_code == 200
    directory.users[1].extra["nsAccountLock"] = ["TRUE"]
    assert (await client.post(SYNC, headers=auth)).status_code == 200
    assert _member(srv, "bob").employment_status == "left"

    del directory.users[1].extra["nsAccountLock"]
    assert (await _login(client, "bob")).status_code == 200
    row = _member(srv, "bob")
    assert row.employment_status == "active" and not row.disabled
    assert row.department_id == _departments(srv)["Sales"].department_id
