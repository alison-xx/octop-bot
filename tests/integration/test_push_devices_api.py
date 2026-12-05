"""POST/DELETE /api/me/push-devices and GET /api/me/notifications."""

from __future__ import annotations

import httpx

from octop.infra.server import OctopServer
from octop.infra.utils.locale import locale_from_user_row

TOKEN = "0f" * 32


async def test_register_poll_and_unregister(
    env_admin_alice: tuple[httpx.AsyncClient, OctopServer, dict[str, str], dict[str, str]],
) -> None:
    client, srv, admin, alice = env_admin_alice
    assert srv.services is not None
    alice_row = srv.services.user_repo.get_by_username("alice")
    assert alice_row is not None
    devices = srv.services.push_device_repo
    old = srv.services.user_notification_repo.add(
        alice_row.id,
        kind="cron",
        title="Private project name",
        body="PRIVATE-RESULT",
        data={"kind": "cron", "agent_id": "bot-1", "thread_id": "original-chat"},
    )
    waiting = srv.services.user_notification_repo.add(
        alice_row.id,
        kind="reply",
        title="Octop Bot",
        body="Stored but never trusted by polling",
        data={"kind": "reply", "agent_id": "bot-1", "thread_id": "waiting-chat", "waiting": "true"},
    )

    body = {
        "platform": "ios",
        "token": TOKEN,
        "bundle_id": "cn.lynxce.octopbot",
        "environment": "sandbox",
    }
    r = await client.post("/api/me/push-devices", headers=alice, json=body)
    assert r.status_code == 200, r.text
    # No APNs key in tests: the phone is told to poll.
    assert r.json() == {"push": False}
    [device] = devices.list_for_user(alice_row.id)
    assert (device.platform, device.environment) == ("ios", "sandbox")

    r = await client.get("/api/me/notifications", headers=alice, params={"after": 0})
    assert r.status_code == 200, r.text
    item, pending = r.json()["notifications"]
    zh = locale_from_user_row(alice_row) == "zh"
    assert r.json()["latest_id"] == waiting
    assert item["id"] == old
    assert item["title"] == "Octop Bot"
    assert item["body"] == (
        "打开 Octop Bot 查看更新。" if zh else "Open Octop Bot to view the update."
    )
    assert pending["id"] == waiting
    assert pending["body"] == ("在等你回复。" if zh else "Waiting for your answer.")
    assert pending["data"] == {"kind": "reply", "agent_id": "bot-1", "thread_id": "waiting-chat"}
    assert "PRIVATE-RESULT" not in r.text
    assert "Private project name" not in r.text
    assert item["data"] == {"kind": "cron", "agent_id": "bot-1", "thread_id": "original-chat"}
    assert (
        await client.get("/api/me/notifications", headers=alice, params={"after": waiting})
    ).json() == {"notifications": [], "latest_id": waiting}
    assert (await client.get("/api/me/notifications", headers=admin)).json() == {
        "notifications": [],
        "latest_id": 0,
    }

    # Only the owner can remove the token.
    assert (await client.delete(f"/api/me/push-devices/{TOKEN}", headers=admin)).status_code == 204
    assert len(devices.list_for_user(alice_row.id)) == 1
    assert (await client.delete(f"/api/me/push-devices/{TOKEN}", headers=alice)).status_code == 204
    assert devices.list_for_user(alice_row.id) == []


async def test_push_device_validation_and_auth(
    env_admin_alice: tuple[httpx.AsyncClient, OctopServer, dict[str, str], dict[str, str]],
) -> None:
    client, _srv, _admin, alice = env_admin_alice
    for bad in (
        {"platform": "web", "token": TOKEN, "bundle_id": "x"},
        {"platform": "ios", "token": "short", "bundle_id": "x"},
        {"platform": "ios", "token": "a/" * 10, "bundle_id": "x"},
    ):
        assert (
            await client.post("/api/me/push-devices", headers=alice, json=bad)
        ).status_code == 422
    assert (await client.get("/api/me/notifications")).status_code == 401
    assert (await client.post("/api/me/push-devices", json={})).status_code == 401
