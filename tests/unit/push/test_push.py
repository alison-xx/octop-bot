"""Phone push: device registry, notification outbox, APNs / Umeng senders, cron hook."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from octop.infra.cron import delivery as cron_delivery
from octop.infra.cron.delivery import CronDeliveryService
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos import user_notifications
from octop.infra.db.repos.push_devices import PushDevice, PushDeviceRepo
from octop.infra.db.repos.user_notifications import UserNotificationRepo
from octop.infra.db.repos.users import UserRepo
from octop.infra.gateway.threads import ThreadRegistry
from octop.infra.push.senders import ApnsSender, PushMessage, SendResult, UmengSender
from octop.infra.push.service import Notification, PushService
from octop.infra.push.umeng_sign import umeng_sign

APNS_TOKEN = "ab" * 32


def _device(**overrides: object) -> PushDevice:
    base: dict[str, object] = {
        "user_id": 1,
        "platform": "ios",
        "token": APNS_TOKEN,
        "bundle_id": "cn.lynxce.octopbot",
        "environment": "sandbox",
        "app_version": "1.0.7",
        "device_name": "iPhone",
        "updated_at": 0,
    }
    base.update(overrides)
    return PushDevice(**base)  # type: ignore[arg-type]


@pytest.fixture
def db(tmp_path: Path) -> SqlitePool:
    pool = SqlitePool(tmp_path / "test.db")
    run_migrations(pool)
    return pool


@pytest.fixture
def users(db: SqlitePool) -> tuple[int, int]:
    repo = UserRepo(db)
    return (
        repo.create(username="alice", password_hash="h", role="user"),
        repo.create(username="bob", password_hash="h", role="user"),
    )


def test_device_token_moves_to_the_last_user(db: SqlitePool, users: tuple[int, int]) -> None:
    alice, bob = users
    repo = PushDeviceRepo(db)
    for uid in (alice, bob):
        repo.upsert(
            user_id=uid,
            platform="ios",
            token=APNS_TOKEN,
            bundle_id="cn.lynxce.octopbot",
            environment="sandbox",
            app_version=None,
            device_name=None,
        )
    assert repo.list_for_user(alice) == []
    assert [d.token for d in repo.list_for_user(bob)] == [APNS_TOKEN]
    assert repo.delete(APNS_TOKEN, user_id=alice) is False
    assert repo.delete(APNS_TOKEN, user_id=bob) is True


def test_outbox_lists_own_recent_notifications(
    db: SqlitePool, users: tuple[int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    alice, bob = users
    repo = UserNotificationRepo(db)
    first = repo.add(alice, kind="cron", title="Chief", body="one", data={"agent_id": "a"})
    second = repo.add(alice, kind="cron", title="Chief", body="two", data={})
    repo.add(bob, kind="cron", title="Bob bot", body="x", data={})
    assert [n.body for n in repo.list_after(alice, 0)] == ["one", "two"]
    assert [n.id for n in repo.list_after(alice, first)] == [second]
    assert repo.list_after(alice, 0)[0].data == {"agent_id": "a"}
    assert repo.latest_id(alice) == second
    # Three days later both are gone, and the next add prunes them.
    real = user_notifications.now_ts()
    monkeypatch.setattr(user_notifications, "now_ts", lambda: real + 4 * 24 * 3600)
    assert repo.list_after(alice, 0) == []
    repo.add(alice, kind="cron", title="Chief", body="three", data={})
    with db.connect() as conn:
        bodies = [
            r[0]
            for r in conn.execute("SELECT body FROM user_notifications WHERE user_id = ?", (alice,))
        ]
    assert bodies == ["three"]


class _FakeSender:
    def __init__(self, result: SendResult, platform: str = "ios") -> None:
        self.result = result
        self.platform = platform
        self.sent: list[tuple[PushDevice, PushMessage]] = []

    def handles(self, device: PushDevice) -> bool:
        return device.platform == self.platform

    async def send(self, device: PushDevice, message: PushMessage) -> SendResult:
        self.sent.append((device, message))
        return self.result


async def test_notify_stores_and_pushes_and_drops_dead_tokens(
    db: SqlitePool, users: tuple[int, int]
) -> None:
    alice, _ = users
    devices = PushDeviceRepo(db)
    for platform, token in (("ios", APNS_TOKEN), ("android", "Aa" * 22)):
        devices.upsert(
            user_id=alice,
            platform=platform,
            token=token,
            bundle_id="x",
            environment="production",
            app_version=None,
            device_name=None,
        )
    repos = SimpleNamespace(
        push_device_repo=devices,
        user_notification_repo=UserNotificationRepo(db),
        user_repo=SimpleNamespace(get=lambda _: SimpleNamespace(locale="en")),
    )
    sender = _FakeSender(SendResult(ok=False, unregister=True, reason="Unregistered"))
    await PushService([sender]).notify(
        repos,  # type: ignore[arg-type]
        alice,
        Notification(kind="cron", agent_id="a1", thread_id="t1"),
    )
    [(device, message)] = sender.sent
    assert device.platform == "ios"
    stored = repos.user_notification_repo.list_after(alice, 0)
    expected = ("Octop Bot", "Scheduled task completed.")
    assert [(n.title, n.body) for n in stored] == [expected]
    assert (message.title, message.body) == expected
    assert message.data == {
        "kind": "cron",
        "agent_id": "a1",
        "thread_id": "t1",
        "notification_id": str(stored[0].id),
    }
    # The dead iOS token is forgotten; the Android one (no sender) stays for polling.
    assert [d.platform for d in devices.list_for_user(alice)] == ["android"]


@pytest.mark.parametrize(
    ("note", "expected"),
    [
        (Notification("reply", "a1", "t1"), "Bot 回复已就绪。"),
        (Notification("reply", "a1", "t1", waiting=True), "在等你回复。"),
        (Notification("cron", "a1", "t1"), "定时任务已完成。"),
        (Notification("cron", "a1", "t1", waiting=True), "定时任务正在等待你的确认。"),
        (Notification("cron_failed", "a1", ""), "定时任务未完成，请打开 Bot 查看详情。"),
    ],
)
async def test_phone_alerts_use_fixed_copy_and_preserve_routing(
    note: Notification, expected: str
) -> None:
    ios = _FakeSender(SendResult(ok=True))
    android = _FakeSender(SendResult(ok=True), "android")
    inbox = MagicMock()
    inbox.add.return_value = 41
    repos = SimpleNamespace(
        push_device_repo=SimpleNamespace(
            list_for_user=lambda _: [_device(), _device(platform="android")]
        ),
        user_notification_repo=inbox,
        user_repo=SimpleNamespace(get=lambda _: SimpleNamespace(locale="zh")),
    )

    await PushService([ios, android]).notify(repos, 1, note)  # type: ignore[arg-type]

    routing = {"kind": note.kind, "agent_id": note.agent_id, "thread_id": note.thread_id}
    inbox_data = {**routing, "waiting": "true" if note.waiting else "false"}
    inbox.add.assert_called_once_with(
        1, kind=note.kind, title="Octop Bot", body=expected, data=inbox_data
    )
    for sender in (ios, android):
        [(_, message)] = sender.sent
        assert (message.title, message.body) == ("Octop Bot", expected)
        assert message.data == {**routing, "notification_id": "41"}


def _p8() -> str:
    key = ec.generate_private_key(ec.SECP256R1())
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()


async def test_apns_request_and_dead_token() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(200)
        return httpx.Response(410, json={"reason": "Unregistered"})

    sender = ApnsSender(
        key_id="KEY123",
        team_id="TEAM456",
        private_key=_p8(),
        bundle_ids=("cn.lynxce.octopbot",),
        transport=httpx.MockTransport(handler),
    )
    assert sender.handles(_device())
    assert not sender.handles(_device(bundle_id="cn.lynxce.app"))
    assert not sender.handles(_device(platform="android"))
    message = PushMessage(title="Chief", body="Done", data={"thread_id": "t1"}, thread="a:t1")
    assert await sender.send(_device(), message) == SendResult(ok=True)
    request = seen[0]
    assert str(request.url) == f"https://api.sandbox.push.apple.com/3/device/{APNS_TOKEN}"
    assert request.headers["apns-topic"] == "cn.lynxce.octopbot"
    assert request.headers["apns-push-type"] == "alert"
    bearer = request.headers["authorization"].removeprefix("bearer ")
    assert jwt.get_unverified_header(bearer)["kid"] == "KEY123"
    assert jwt.decode(bearer, options={"verify_signature": False})["iss"] == "TEAM456"
    assert json.loads(request.content) == {
        "aps": {
            "alert": {"title": "Chief", "body": "Done"},
            "sound": "default",
            "thread-id": "a:t1",
        },
        "thread_id": "t1",
    }
    result = await sender.send(_device(environment="production"), message)
    assert result.unregister and result.reason == "Unregistered"
    assert seen[1].url.host == "api.push.apple.com"


async def test_umeng_signs_and_reports_dead_tokens() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"ret": "FAIL", "data": {"error_code": "2064"}})

    sender = UmengSender(
        app_key="appkey",
        master_secret="secret",
        bundle_ids=("io.github.alisonxx.octopbot",),
        channel_activity="io.github.alisonxx.octopbot.MainActivity",
        transport=httpx.MockTransport(handler),
    )
    device = _device(platform="android", token="Aa" * 22, bundle_id="io.github.alisonxx.octopbot")
    assert sender.handles(device)
    message = PushMessage(title="Chief", body="Done", data={"thread_id": "t1"})
    result = await sender.send(device, message)
    assert result == SendResult(ok=False, unregister=True, reason="umeng_2064")
    body = seen[0].content.decode()
    assert seen[0].url.params["sign"] == sender.sign(body)
    # Umeng's documented scheme: md5("POST" + url + body + master secret), lowercase hex.
    assert umeng_sign("https://x/api/send", "{}", "s") == "647cc4cd8557deb8f98db27acb1efba9"
    parsed = json.loads(body)
    assert parsed["device_tokens"] == "Aa" * 22
    assert parsed["payload"]["extra"] == {"thread_id": "t1"}
    assert parsed["channel_properties"] == {
        "channel_activity": "io.github.alisonxx.octopbot.MainActivity"
    }


def test_senders_off_without_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OCTOP_PUSH_APNS_KEY_ID", "OCTOP_PUSH_UMENG_APP_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert ApnsSender.from_env() is None
    assert UmengSender.from_env() is None
    assert PushService.from_env().can_push(_device()) is False


async def test_cron_notification_reaches_phones(monkeypatch: pytest.MonkeyPatch) -> None:
    pushes = MagicMock()
    pushes.notify = AsyncMock()
    monkeypatch.setattr(cron_delivery, "push_service", lambda: pushes)
    agent_manager = MagicMock()
    agent_manager.get_row = MagicMock(return_value=SimpleNamespace(name="Daily digest"))
    gateway = MagicMock()
    gateway.notify_dashboard_push = AsyncMock()
    repos = MagicMock()
    service = CronDeliveryService(gateway=gateway, agent_manager=agent_manager, repos=repos)
    session = SimpleNamespace(
        channel_type=ThreadRegistry.CHANNEL_DASHBOARD, thread_id="t1", user_id=7
    )
    await service._notify_best_effort(session, "a1", "Here is today's news")  # type: ignore[arg-type]
    pushes.notify.assert_awaited_once_with(
        repos,
        7,
        Notification(
            kind="cron",
            agent_id="a1",
            thread_id="t1",
        ),
    )
    gateway.notify_dashboard_push.assert_awaited_once_with(session, "a1", "Here is today's news")
    pushes.notify.reset_mock()
    await service._notify_best_effort(
        session,
        "a1",
        "Private question",
        waiting=True,  # type: ignore[arg-type]
    )
    pushes.notify.assert_awaited_once_with(
        repos, 7, Notification(kind="cron", agent_id="a1", thread_id="t1", waiting=True)
    )
    # IM channels already deliver to the chat app itself.
    pushes.notify.reset_mock()
    session.channel_type = "feishu"
    await service._notify_best_effort(session, "a1", "x")  # type: ignore[arg-type]
    pushes.notify.assert_not_awaited()
