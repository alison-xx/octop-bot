"""LdapClient.directory_snapshot: the whole-directory listing behind the enterprise sync."""

from __future__ import annotations

from typing import Any

import pytest
from tests.support.ldap_fake import FakeLdapDirectory, FakeLdapGroup, FakeLdapOu, fake_user

from octop.infra.auth.ldap.client import LdapClient, LdapUnavailable
from octop.infra.auth.ldap.config import LdapConfig

BASE_DN = "dc=example,dc=org"
SERVICE_DN = f"uid=svc-octop,cn=users,{BASE_DN}"
COMPANY = f"ou=company,{BASE_DN}"


def _client(**overrides: Any) -> LdapClient:
    values: dict[str, Any] = {
        "enabled": True,
        "server_url": "ldaps://directory.example.org",
        "bind_dn": SERVICE_DN,
        "user_base_dn": BASE_DN,
        "subject_attribute": "entryUUID",
        **overrides,
    }
    return LdapClient(LdapConfig(**values), "bindpw")


def _person(name: str, **extra: list[str]) -> Any:
    return fake_user(name, "pw", extra={"entryUUID": [f"uuid-{name}"], **extra})


@pytest.fixture
def directory(monkeypatch: pytest.MonkeyPatch) -> FakeLdapDirectory:
    fake = FakeLdapDirectory(bind_dn=SERVICE_DN, bind_password="bindpw")
    return fake.install(monkeypatch)


def test_administrator_disables_count_and_lockouts_do_not(directory: FakeLdapDirectory) -> None:
    directory.add(_person("active"))
    directory.add(_person("ad_on", userAccountControl=["512"]))
    directory.add(_person("ad_off", userAccountControl=["514"]))  # 512 | ACCOUNTDISABLE
    directory.add(_person("ad_lockout", userAccountControl=["528"]))  # 512 | LOCKOUT
    directory.add(_person("ns_locked", nsAccountLock=["TRUE"]))
    directory.add(_person("ns_open", nsAccountLock=["false"]))
    directory.add(_person("pp_locked", pwdAccountLockedTime=["000001010000Z"]))
    # A temporary lockout after failed passwords: someone typing a colleague's name
    # a few times must not offboard them.
    directory.add(_person("pp_lockout", pwdAccountLockedTime=["20261209010203Z"]))

    snapshot = _client().directory_snapshot(source="ou", base_dn="")

    disabled = {p.username: p.disabled for p in snapshot.people}
    assert disabled == {
        "active": False,
        "ad_on": False,
        "ad_off": True,
        "ad_lockout": False,
        "ns_locked": True,
        "ns_open": False,
        "pp_locked": True,
        "pp_lockout": False,
    }
    assert {p.subject for p in snapshot.people} == {f"uuid-{name}" for name in disabled}
    assert snapshot.departments == ()  # no department base DN: departments are not read


def test_people_without_the_identity_attribute_are_keyed_on_their_dn(
    directory: FakeLdapDirectory,
) -> None:
    directory.add(fake_user("dn_only", "pw"))
    (person,) = _client().directory_snapshot(source="ou", base_dn="").people
    assert person.subject == person.dn == f"uid=dn_only,cn=users,{BASE_DN}"


def test_listings_are_read_page_by_page(directory: FakeLdapDirectory) -> None:
    for i in range(5):
        directory.add(_person(f"p{i}"))
    directory.page_size = 2
    snapshot = _client().directory_snapshot(source="ou", base_dn="")
    assert sorted(p.username for p in snapshot.people) == [f"p{i}" for i in range(5)]
    assert len(directory.searches) == 3


def test_a_failed_listing_raises_instead_of_reading_as_empty(
    directory: FakeLdapDirectory,
) -> None:
    directory.add(_person("alice"))
    directory.search_allowed = False
    with pytest.raises(LdapUnavailable):
        _client().directory_snapshot(source="ou", base_dn="")


def test_ou_departments_leave_out_the_base(directory: FakeLdapDirectory) -> None:
    directory.ous = [
        FakeLdapOu(COMPANY, "company"),
        FakeLdapOu(f"ou=engineering,{COMPANY}", "Engineering"),
        FakeLdapOu(f"ou=backend,ou=engineering,{COMPANY}", "Backend"),
    ]
    snapshot = _client().directory_snapshot(source="ou", base_dn=COMPANY)
    assert sorted(d.name for d in snapshot.departments) == ["Backend", "Engineering"]


def test_group_departments_carry_their_members(directory: FakeLdapDirectory) -> None:
    groups = f"ou=departments,{BASE_DN}"
    directory.add_group(
        FakeLdapGroup(f"cn=Engineering,{groups}", "Engineering", members=(f"cn=Backend,{groups}",))
    )
    directory.add_group(
        FakeLdapGroup(f"cn=Sales,{groups}", "Sales", members=("bob",), member_attribute="memberUid")
    )
    snapshot = _client().directory_snapshot(source="group", base_dn=groups)
    members = {d.name: d.members for d in snapshot.departments}
    assert members == {"Engineering": (f"cn=Backend,{groups}",), "Sales": ("bob",)}
