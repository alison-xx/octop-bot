"""Only the member-quota write and the member-usage read reach Lynxce's enterprise API."""

from __future__ import annotations

import pytest

from octop.infra.auth import lynxce_cloud
from octop.infra.errors import ErrorCode, OctopError


def test_member_usage_and_quota_paths_are_allowed() -> None:
    assert lynxce_cloud._allowed("GET", "/api/user/enterprise/member-usage", {})
    assert lynxce_cloud._allowed("PATCH", "/api/user/enterprise/members/u-1/quota", {})
    assert not lynxce_cloud._allowed("PATCH", "/api/user/enterprise/members/u-1/role", {})
    assert not lynxce_cloud._allowed("PATCH", "/api/user/enterprise/members/../quota", {})
    assert not lynxce_cloud._allowed("PATCH", "/api/user/enterprise/members/u-1/quota", {"x": 1})
    assert not lynxce_cloud._allowed("DELETE", "/api/user/enterprise/members/u-1/quota", {})


@pytest.mark.parametrize(
    "body",
    [
        None,
        {},
        {"periodQuotaUnits": "5"},
        {"periodQuotaUnits": True},
        {"periodQuotaUnits": 1, "role": "admin"},
    ],
)
async def test_a_quota_write_carries_only_the_quota(body, monkeypatch) -> None:
    monkeypatch.setattr(lynxce_cloud, "_enabled", lambda: True)
    with pytest.raises(OctopError) as refused:
        await lynxce_cloud.request_cloud(
            None, 1, "PATCH", "/api/user/enterprise/members/u-1/quota", json=body
        )
    assert refused.value.code == ErrorCode.FORBIDDEN


def test_quota_bodies() -> None:
    assert lynxce_cloud._quota_body({"periodQuotaUnits": None})
    assert lynxce_cloud._quota_body({"periodQuotaUnits": 0})
    assert lynxce_cloud._quota_body({"periodQuotaUnits": 12.5})
