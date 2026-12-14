"""Owners and admins manage members and quotas on the shared Octop Bot cloud."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from octop.infra.auth import lynxce_cloud
from octop.infra.enterprise import cloud_manage
from octop.infra.errors import ErrorCode, OctopError
from tests.support.app import octop_client
from tests.support.auth import auth_header, bootstrap_admin

BASE = "/api/octop-bot/enterprise/cloud"


def _enterprise(role: str = "admin", status: str = "active", days: int = 30) -> dict[str, Any]:
    end = (datetime.now(UTC) + timedelta(days=days)).isoformat()
    return {
        "isEnterprise": True,
        "myRole": role,
        "organization": {
            "id": "org-acme",
            "name": "Acme",
            "subscription": {"planName": "年", "status": status, "currentPeriodEnd": end},
            "members": [
                {
                    "userId": "u-owner",
                    "displayName": "Ann",
                    "phone": "13900001234",
                    "role": "owner",
                    "departmentId": "d-1",
                },
                {
                    "userId": "u-bo",
                    "displayName": "Bo",
                    "phone": "13900005678",
                    "role": "member",
                    "status": "suspended",
                    "departmentId": "d-2",
                },
            ],
        },
    }


DEPARTMENTS = [{"id": "d-1", "name": "总部"}, {"id": "d-2", "name": "研发", "parentId": "d-1"}]
MEMBER_USAGE = {
    "periodStart": "2026-12-01T00:00:00Z",
    "members": [
        {"userId": "u-owner", "periodUnits": 12.5, "quotaUsedUnits": 0, "callCount": 3},
        {
            "userId": "u-bo",
            "periodUnits": 4,
            "quotaUsedUnits": 4,
            "periodQuotaUnits": 100,
            "callCount": 1,
        },
    ],
}


def _fake(enterprise: dict[str, Any], calls: list[tuple[str, str]]) -> Any:
    async def fake_request(_services: object, _uid: int, method: str, path: str, **kw: Any) -> Any:
        calls.append((method, path))
        if path == "/api/user/my-enterprise":
            return enterprise
        if path == "/api/user/enterprise/departments":
            return DEPARTMENTS
        if path == "/api/user/enterprise/member-usage":
            return MEMBER_USAGE
        if method == "PATCH":
            if "u-owner" in path:
                raise OctopError.localized(ErrorCode.BOT_CLOUD_REQUEST_REJECTED, status=403)
            return {}
        raise AssertionError(path)

    return fake_request


def test_parse_hides_contact_details_and_counts_departments() -> None:
    found = cloud_manage.parse(_enterprise(), DEPARTMENTS)
    assert found.organization_name == "Acme" and found.my_role == "admin"
    assert [m.account_id for m in found.members] == ["u-owner", "u-bo"]
    assert found.members[1].status == "suspended"
    assert {d.department_id: d.member_count for d in found.departments} == {"d-1": 1, "d-2": 0}
    assert "13900001234" not in repr(found)


@pytest.mark.parametrize(
    ("enterprise", "code"),
    [
        (_enterprise(role="member"), ErrorCode.FORBIDDEN),
        (_enterprise(status="canceled"), ErrorCode.NOT_FOUND),
        (_enterprise(days=-1), ErrorCode.NOT_FOUND),
        ({"isEnterprise": False}, ErrorCode.NOT_FOUND),
    ],
)
def test_only_managers_of_an_active_plan(enterprise: dict[str, Any], code: ErrorCode) -> None:
    with pytest.raises(OctopError) as caught:
        cloud_manage.parse(enterprise, DEPARTMENTS)
    assert caught.value.code is code


async def test_cloud_manage_endpoints(
    tmp_octop_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []
    enterprise = _enterprise()
    monkeypatch.setattr(lynxce_cloud, "request_cloud", _fake(enterprise, calls))
    async with octop_client(tmp_octop_home) as (client, _srv):
        await bootstrap_admin(client, tmp_octop_home)
        headers = await auth_header(client)
        monkeypatch.setenv("OCTOP_BOT_CLOUD", "1")
        # Off until the cloud sells enterprise plans.
        assert (await client.get(f"{BASE}/directory", headers=headers)).status_code == 404
        monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_OFFER", "1")

        res = await client.get(f"{BASE}/directory", headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert [m["name"] for m in body["members"]] == ["Ann", "Bo"]
        assert "13900001234" not in res.text and "org-acme" not in res.text
        assert res.headers["cache-control"] == "private, no-store"

        res = await client.get(f"{BASE}/quota", headers=headers)
        assert res.status_code == 200, res.text
        rows = {m["account_id"]: m for m in res.json()["members"]}
        assert rows["u-bo"]["name"] == "Bo" and rows["u-bo"]["monthly_credits"] == 100
        assert rows["u-owner"]["role"] == "owner" and rows["u-owner"]["user_id"] is None

        res = await client.put(
            f"{BASE}/quota",
            headers=headers,
            json={"account_ids": ["u-bo", "u-owner"], "monthly_credits": 50},
        )
        assert res.status_code == 200, res.text
        assert res.json() == {"updated": ["u-bo"], "refused": ["u-owner"]}
        assert ("PATCH", "/api/user/enterprise/members/u-bo/quota") in calls

        # A member who is no longer an admin is refused, even right after being one.
        enterprise["myRole"] = "member"
        calls.clear()
        assert (await client.get(f"{BASE}/directory", headers=headers)).status_code == 403
        res = await client.put(
            f"{BASE}/quota", headers=headers, json={"account_ids": ["u-bo"], "monthly_credits": 1}
        )
        assert res.status_code == 403
        assert not any(method == "PATCH" for method, _ in calls)

        # A dedicated instance manages through /api/enterprise instead.
        enterprise["myRole"] = "admin"
        monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
        assert (await client.get(f"{BASE}/directory", headers=headers)).status_code == 404
