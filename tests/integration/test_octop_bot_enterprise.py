"""Octop Bot cloud tells accounts without an active enterprise plan where to open one."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from octop.infra.auth import lynxce_cloud, lynxce_enterprise
from octop.infra.auth.lynxce_cloud import CloudAccountStatus
from octop.infra.auth.lynxce_enterprise import EnterpriseStatus, enterprise_status
from octop.infra.enterprise import instances
from tests.support.app import octop_client
from tests.support.auth import auth_header, bootstrap_admin

DISCOVER = "/api/octop-bot/enterprise/discover"


def _enterprise(status: str = "active", days: int = 30, role: str = "member") -> dict[str, Any]:
    end = (datetime.now(UTC) + timedelta(days=days)).isoformat()
    return {
        "isEnterprise": True,
        "myRole": role,
        "organization": {
            "id": "org-acme",
            "name": "Acme",
            "members": [{"displayName": "Bo", "phone": "13900001234"}],
            "subscription": {"planName": "标准", "status": status, "currentPeriodEnd": end},
        },
    }


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"isEnterprise": False, "organization": None}, EnterpriseStatus()),
        (
            _enterprise(role="owner"),
            EnterpriseStatus(
                is_enterprise=True,
                active=True,
                can_manage=True,
                organization_name="Acme",
                plan_name="标准",
                organization_id="org-acme",
            ),
        ),
        (
            _enterprise(days=-1),
            EnterpriseStatus(
                is_enterprise=True,
                organization_name="Acme",
                plan_name="标准",
                organization_id="org-acme",
            ),
        ),
        (
            _enterprise(status="canceled"),
            EnterpriseStatus(
                is_enterprise=True,
                organization_name="Acme",
                plan_name="标准",
                organization_id="org-acme",
            ),
        ),
        ({"isEnterprise": True, "organization": None}, EnterpriseStatus(is_enterprise=True)),
    ],
)
async def test_reads_only_standing_from_my_enterprise(
    monkeypatch: pytest.MonkeyPatch, data: dict[str, Any], expected: EnterpriseStatus
) -> None:
    calls: list[tuple[str, str, str | None]] = []

    async def fake_request(
        _services: object, _uid: int, method: str, path: str, **kw: Any
    ) -> dict[str, Any]:
        calls.append((method, path, kw.get("expected_account_id")))
        return data

    monkeypatch.setattr(lynxce_enterprise, "_cache", {})
    monkeypatch.setattr(
        lynxce_cloud, "cloud_status", lambda *_: CloudAccountStatus(connected=True, account_id="a")
    )
    monkeypatch.setattr(lynxce_cloud, "request_cloud", fake_request)
    status = await enterprise_status(object(), 7)  # type: ignore[arg-type]
    assert status == expected
    assert "13900001234" not in status.model_dump_json()
    assert "org-acme" not in status.model_dump_json()
    # Cached per account: a second look does not call Lynxce again.
    assert await enterprise_status(object(), 7) == expected  # type: ignore[arg-type]
    assert calls == [("GET", "/api/user/my-enterprise", "a")]


def test_my_enterprise_is_an_allowed_read() -> None:
    assert lynxce_cloud._allowed("GET", "/api/user/my-enterprise", {})
    assert not lynxce_cloud._allowed("POST", "/api/user/my-enterprise", {})


async def test_discover_offers_a_plan_only_when_switched_on(
    tmp_octop_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from octop.api.routers import bot_enterprise

    standing = EnterpriseStatus()

    async def fake_status(_services: object, _uid: int) -> EnterpriseStatus:
        return standing

    monkeypatch.setattr(bot_enterprise, "enterprise_status", fake_status)
    async with octop_client(tmp_octop_home) as (client, _srv):
        await bootstrap_admin(client, tmp_octop_home)
        headers = await auth_header(client)
        monkeypatch.setenv("OCTOP_BOT_CLOUD", "1")
        assert (await client.get(DISCOVER, headers=headers)).status_code == 404

        monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_OFFER", "1")
        res = await client.get(DISCOVER, headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["offer"] is True and body["is_enterprise"] is False
        assert body["pricing_url"] == "https://octop-bot.lynxce.cn/pricing.html#enterprise"
        assert res.headers["cache-control"] == "private, no-store"
        info = (await client.get("/api/octop-bot/server-info")).json()
        assert info["capabilities"]["enterprise_offer"] is True

        standing = EnterpriseStatus(is_enterprise=True, organization_name="Acme")
        assert (await client.get(DISCOVER, headers=headers)).json()["offer"] is True
        standing = EnterpriseStatus(is_enterprise=True, active=True, organization_name="Acme")
        assert (await client.get(DISCOVER, headers=headers)).json()["offer"] is False


async def test_discover_points_members_at_their_company_instance(
    tmp_octop_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from octop.api.routers import bot_enterprise

    standing = EnterpriseStatus(
        is_enterprise=True, active=True, organization_name="Acme", organization_id="org-acme"
    )

    async def fake_status(_services: object, _uid: int) -> EnterpriseStatus:
        return standing

    index = tmp_path / "index.json"
    row = {"org_id": "org-acme", "url": "https://acme.bot.lynxce.cn", "status": "sleeping"}
    index.write_text(json.dumps({"version": 1, "instances": [row]}), encoding="utf-8")
    monkeypatch.setattr(instances, "_cached", None)
    monkeypatch.setattr(bot_enterprise, "enterprise_status", fake_status)
    async with octop_client(tmp_octop_home) as (client, _srv):
        await bootstrap_admin(client, tmp_octop_home)
        headers = await auth_header(client)
        monkeypatch.setenv("OCTOP_BOT_CLOUD", "1")
        monkeypatch.setenv("OCTOP_BOT_ENTERPRISE_OFFER", "1")
        body = (await client.get(DISCOVER, headers=headers)).json()
        assert body["instance_url"] is None and body["instance_status"] is None
        assert "organization_id" not in body

        monkeypatch.setenv(instances.ENV, str(index))
        body = (await client.get(DISCOVER, headers=headers)).json()
        assert body["instance_url"] == "https://acme.bot.lynxce.cn"
        assert body["instance_status"] == "sleeping"
        assert "organization_id" not in body

        standing = EnterpriseStatus(is_enterprise=True, organization_id="org-other")
        body = (await client.get(DISCOVER, headers=headers)).json()
        assert body["instance_url"] is None and body["instance_status"] is None
