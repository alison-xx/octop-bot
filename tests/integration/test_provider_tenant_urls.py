"""Cloud tenants (enterprise admins included) cannot aim model calls at private hosts."""

from __future__ import annotations

from typing import Any

import pytest

from tests.support.auth import create_user

ADMIN = "/api/admin/providers"


@pytest.fixture
async def tenant(
    env: Any, monkeypatch: pytest.MonkeyPatch
) -> tuple[Any, dict[str, str], dict[str, str]]:
    client, _srv, auth = env
    headers = await create_user(client, auth, username="tenant", permissions=["providers"])
    monkeypatch.setenv("OCTOP_BOT_CLOUD", "1")
    return client, auth, headers


@pytest.mark.parametrize(
    "base_url",
    [
        "http://169.254.169.254/latest",
        "https://127.0.0.1:8088/v1",
        "https://10.0.0.5/v1",
        "http://1.1.1.1/v1",
    ],
)
async def test_tenant_cannot_save_or_probe_a_private_address(tenant: Any, base_url: str) -> None:
    client, _auth, headers = tenant
    res = await client.post(
        ADMIN,
        headers=headers,
        json={"name": "inner", "kind": "openai", "base_url": base_url, "api_key": "sk-x"},
    )
    assert res.status_code == 403, res.text
    for path, body in (
        ("/test-draft", {"model_id": "m"}),
        ("/fetch-models", {}),
    ):
        res = await client.post(
            ADMIN + path,
            headers=headers,
            json={"name": "d", "kind": "openai", "api_key": "sk-x", "base_url": base_url, **body},
        )
        assert res.status_code == 403, (path, res.text)


async def test_tenant_may_save_a_public_https_address(tenant: Any) -> None:
    client, _auth, headers = tenant
    res = await client.post(
        ADMIN,
        headers=headers,
        json={"name": "pub", "kind": "openai", "base_url": "https://1.1.1.1/v1", "api_key": "sk-x"},
    )
    assert res.status_code == 201, res.text
    pid = res.json()["id"]
    res = await client.patch(
        f"{ADMIN}/{pid}", headers=headers, json={"base_url": "http://192.168.1.2/v1"}
    )
    assert res.status_code == 403, res.text


async def test_stored_key_stays_with_its_address(tenant: Any) -> None:
    client, auth, headers = tenant
    res = await client.post(
        ADMIN,
        headers=auth,
        json={
            "name": "house",
            "kind": "openai",
            "base_url": "https://1.1.1.1/v1",
            "api_key": "sk-house",
        },
    )
    assert res.status_code == 201, res.text
    pid = res.json()["id"]
    res = await client.post(
        ADMIN + "/fetch-models",
        headers=headers,
        json={
            "name": "house",
            "kind": "openai",
            "provider_id": pid,
            "base_url": "https://8.8.8.8/v1",
        },
    )
    assert res.status_code == 403, res.text
