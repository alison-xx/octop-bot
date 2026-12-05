"""Tell a user's phones about something that happened while the app was closed.

Every notification is stored in ``user_notifications`` (phones without a push channel poll it)
and pushed to each registered phone this server holds credentials for.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from octop.i18n import tr
from octop.infra.auth import lynxce_cloud
from octop.infra.db.repos.push_devices import PushDevice
from octop.infra.db.services import RepoBundle, SharedServices
from octop.infra.push.senders import ApnsSender, PushMessage, PushSender, UmengSender
from octop.infra.utils.locale import Locale, resolve_user_locale

logger = logging.getLogger(__name__)

PLATFORMS = ("ios", "android")


@dataclass(frozen=True)
class Notification:
    kind: Literal["cron", "cron_failed", "reply"]
    agent_id: str
    thread_id: str
    waiting: bool = False


def notification_copy(
    kind: str, locale: Locale, *, waiting: bool | None = False
) -> tuple[str, str]:
    """Build phone notification copy without conversation text or user-defined names."""
    if waiting is None and kind in ("reply", "cron"):
        event = "activity_ready"
    elif kind == "reply":
        event = "reply_waiting" if waiting else "reply_ready"
    elif kind == "cron":
        event = "cron_waiting" if waiting else "cron_ready"
    elif kind == "cron_failed":
        event = "cron_failed"
    else:
        event = "activity_ready"
    return tr("octop_bot.push.title", locale), tr(f"octop_bot.push.{event}", locale)


class PushService:
    def __init__(self, senders: Sequence[PushSender]) -> None:
        self._senders = tuple(senders)

    @classmethod
    def from_env(cls) -> PushService:
        senders: list[PushSender] = []
        if apns := ApnsSender.from_env():
            senders.append(apns)
        if umeng := UmengSender.from_env():
            senders.append(umeng)
        return cls(senders)

    def _sender(self, device: PushDevice) -> PushSender | None:
        return next((s for s in self._senders if s.handles(device)), None)

    def can_push(self, device: PushDevice) -> bool:
        return self._sender(device) is not None

    async def notify(self, repos: RepoBundle, user_id: int, note: Notification) -> None:
        locale = await asyncio.to_thread(
            resolve_user_locale, user_repo=repos.user_repo, user_id=user_id
        )
        title, body = notification_copy(note.kind, locale, waiting=note.waiting)
        data = {"kind": note.kind, "agent_id": note.agent_id, "thread_id": note.thread_id}
        notification_id = await asyncio.to_thread(
            repos.user_notification_repo.add,
            user_id,
            kind=note.kind,
            title=title,
            body=body,
            data={**data, "waiting": "true" if note.waiting else "false"},
        )
        message = PushMessage(
            title=title,
            body=body,
            data={**data, "notification_id": str(notification_id)},
            thread=f"{note.agent_id}:{note.thread_id}",
        )
        devices = await asyncio.to_thread(repos.push_device_repo.list_for_user, user_id)
        targets = [(d, s) for d in devices if (s := self._sender(d)) is not None]
        results = await asyncio.gather(
            *(sender.send(device, message) for device, sender in targets),
            return_exceptions=True,
        )
        for (device, _), result in zip(targets, results, strict=True):
            if isinstance(result, BaseException):
                logger.warning("push to %s device failed", device.platform, exc_info=result)
                continue
            if result.unregister:
                await asyncio.to_thread(repos.push_device_repo.delete, device.token)
            if not result.ok:
                logger.info("push to %s device not sent: %s", device.platform, result.reason)


_service: PushService | None = None


def push_service() -> PushService:
    """The process-wide sender set, read from the environment on first use."""
    global _service
    if _service is None:
        _service = PushService.from_env()
    return _service


async def register_device(services: SharedServices, user_id: int, device: PushDevice) -> bool:
    """Save the phone's token; returns whether this server can push to it.

    The token is also given to the user's Lynxce account (when signed in with one), so Lynxce
    itself notifies the phone of friend messages and requests.
    """
    await asyncio.to_thread(
        services.push_device_repo.upsert,
        user_id=user_id,
        platform=device.platform,
        token=device.token,
        bundle_id=device.bundle_id,
        environment=device.environment,
        app_version=device.app_version,
        device_name=device.device_name,
    )
    body = {"platform": device.platform, "token": device.token, "bundleId": device.bundle_id}
    if device.app_version:
        body["appVersion"] = device.app_version
    if device.device_name:
        body["deviceName"] = device.device_name
    await _lynxce_best_effort(services, user_id, "POST", "/api/user/push-devices", body)
    return push_service().can_push(device)


async def unregister_device(services: SharedServices, user_id: int, token: str) -> None:
    await asyncio.to_thread(services.push_device_repo.delete, token, user_id=user_id)
    await _lynxce_best_effort(services, user_id, "DELETE", f"/api/user/push-devices/{token}")


async def _lynxce_best_effort(
    services: SharedServices,
    user_id: int,
    method: str,
    path: str,
    body: dict[str, str] | None = None,
) -> None:
    try:
        await lynxce_cloud.social_call(services, user_id, method, path, json=body)
    except Exception as exc:  # not a Lynxce account, or Lynxce refused this app's token
        logger.debug("Lynxce push device %s skipped: %s", method, exc)
