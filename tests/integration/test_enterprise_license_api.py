"""Private enterprise deployments: license API, seat limits on account creation, expiry."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from octop.infra.enterprise.codes import add_code
from octop.infra.enterprise.license import sign_license
from octop.infra.enterprise.license import state as license_state
from octop.infra.enterprise.license import token as license_token
from tests.support.app import octop_client
from tests.support.auth import (
    TEST_PASSWORD,
    auth_header,
    bootstrap_admin,
    create_user,
)

DAY = 86400
KEY = Ed25519PrivateKey.generate()
LICENSE = "/api/enterprise/license"


def _issue(**over: Any) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "v": 1,
        "kid": "test",
        "license_id": "lic_api",
        "customer": "示例公司",
        "seats": 5,
        "kind": "subscription",
        "issued_at": now - DAY,
        "expires_at": now + 365 * DAY,
        **over,
    }
    return sign_license(payload, KEY)


@pytest.fixture(autouse=True)
def private_enterprise(monkeypatch: pytest.MonkeyPatch) -> None:
    pem = KEY.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    monkeypatch.setitem(license_token.PUBLIC_KEYS, "test", pem)
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.delenv("OCTOP_BOT_CLOUD", raising=False)
    monkeypatch.delenv("OCTOP_BOT_WEB", raising=False)
    license_state._clear_access_cache()


async def test_seats_license_and_expiry(tmp_octop_home: Path) -> None:
    async with octop_client(tmp_octop_home) as (client, server):
        await bootstrap_admin(client, tmp_octop_home)
        admin = await auth_header(client)

        info = (await client.get("/api/octop-bot/server-info")).json()
        assert info["sign_in"] == ["password"]
        assert info["capabilities"]["enterprise_license"] is True

        body = (await client.get(LICENSE, headers=admin)).json()
        assert (body["state"], body["seat_limit"], body["seats_used"]) == ("unlicensed", 3, 1)

        member = await create_user(client, admin, username="amy")
        await create_user(client, admin, username="bob")
        full = await client.post(
            "/api/users",
            headers=admin,
            json={"username": "cat", "password": TEST_PASSWORD, "role": "user"},
        )
        assert full.status_code == 403
        assert full.json()["error"]["code"] == "ENTERPRISE_SEATS_FULL"
        assert (await client.get(LICENSE, headers=member)).status_code == 403

        bad = await client.put(LICENSE, headers=admin, json={"license": "OCTOPLIC1.x.y"})
        assert (
            bad.status_code == 400 and bad.json()["error"]["code"] == "ENTERPRISE_LICENSE_INVALID"
        )

        put = await client.put(LICENSE, headers=admin, json={"license": _issue(seats=4)})
        assert put.status_code == 200, put.text
        body = put.json()
        assert (body["state"], body["seat_limit"], body["customer"]) == ("valid", 4, "示例公司")
        await create_user(client, admin, username="cat")

        # Disabling frees a seat; enabling again needs one.
        cat_id = server.services.user_repo.get_by_username("cat").id
        off = await client.patch(f"/api/users/{cat_id}", headers=admin, json={"disabled": True})
        assert off.status_code == 200, off.text
        await create_user(client, admin, username="dan")
        again = await client.patch(f"/api/users/{cat_id}", headers=admin, json={"disabled": False})
        assert again.status_code == 403 and again.json()["error"]["code"] == "ENTERPRISE_SEATS_FULL"

        # Past the grace period members lose access; the admin keeps it to renew.
        now = int(time.time())
        server.services.settings_repo.set(
            "enterprise.license", _issue(issued_at=now - 400 * DAY, expires_at=now - 31 * DAY)
        )
        license_state._clear_access_cache()
        blocked = await client.get("/api/auth/me", headers=member)
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "ENTERPRISE_LICENSE_EXPIRED"
        login = await client.post(
            "/api/auth/login", json={"username": "amy", "password": TEST_PASSWORD}
        )
        assert login.status_code == 403
        assert (await client.get(LICENSE, headers=admin)).json()["state"] == "expired"
        renewed = await client.put(LICENSE, headers=admin, json={"license": _issue(seats=10)})
        assert renewed.status_code == 200
        assert (await client.get("/api/auth/me", headers=member)).status_code == 200


async def test_license_api_is_absent_elsewhere(
    tmp_octop_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with octop_client(tmp_octop_home) as (client, _server):
        await bootstrap_admin(client, tmp_octop_home)
        admin = await auth_header(client)
        monkeypatch.delenv("OCTOP_BOT_ENTERPRISE")
        assert (await client.get(LICENSE, headers=admin)).status_code == 404
        info = (await client.get("/api/octop-bot/server-info")).json()
        assert info["capabilities"]["enterprise_license"] is False


async def test_enterprise_code_lookup_is_public_and_cloud_only(
    tmp_octop_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with octop_client(tmp_octop_home) as (client, server):
        await bootstrap_admin(client, tmp_octop_home)
        entry = add_code(
            server.services.settings_repo, origin="https://octop.corp.example/", name="示例公司"
        )
        path = f"/api/octop-bot/enterprise/code/{entry.code.lower()}"
        assert (await client.get(path)).status_code == 404
        monkeypatch.setenv("OCTOP_BOT_CLOUD", "1")
        res = await client.get(path)
        assert res.status_code == 200, res.text
        assert res.json() == {
            "code": f"{entry.code[:4]}-{entry.code[4:]}",
            "origin": "https://octop.corp.example",
            "name": "示例公司",
        }
        assert (await client.get("/api/octop-bot/enterprise/code/ZZZZ-ZZZZ")).status_code == 404
