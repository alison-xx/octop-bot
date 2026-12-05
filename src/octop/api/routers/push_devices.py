"""Phone push: register a device token, and the notification outbox phones poll.

Wire contract: ``mobile/PROTOCOL.md`` → "N. Notifications". Every route acts on the
signed-in user's own rows only.
"""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel, Field

from octop.api.deps import current_user, get_server
from octop.infra.db.repos.push_devices import PushDevice
from octop.infra.push.service import notification_copy, register_device, unregister_device
from octop.infra.utils.locale import locale_from_user_row

router = APIRouter()

_TOKEN = r"^[A-Za-z0-9_:.-]{16,512}$"


class PushDeviceBody(BaseModel):
    platform: Literal["ios", "android"]
    token: str = Field(..., pattern=_TOKEN, description="APNs device token (hex) or Umeng token.")
    bundle_id: str = Field(
        ..., min_length=1, max_length=200, pattern=r"^[A-Za-z0-9._-]+$", description="App id."
    )
    environment: Literal["production", "sandbox"] = Field(
        "production", description="APNs environment; debug iOS builds get sandbox tokens."
    )
    app_version: str | None = Field(None, max_length=64)
    device_name: str | None = Field(None, max_length=120)


class PushDeviceResult(BaseModel):
    push: bool = Field(
        ...,
        description="Whether this server can push to the device. When false the phone polls "
        "`GET /api/me/notifications` instead.",
    )


class NotificationItem(BaseModel):
    id: int = Field(..., description="Increasing; pass the last one seen as `after`.")
    kind: str = Field(..., description="`cron` for a scheduled task's result or question.")
    title: str
    body: str
    data: dict[str, str] = Field(..., description="Routing fields: agent_id, thread_id.")
    created_at: int = Field(..., description="Unix seconds.")


class NotificationsResult(BaseModel):
    notifications: list[NotificationItem]
    latest_id: int = Field(
        ..., description="The user's newest notification id; a new phone starts polling after it."
    )


@router.post(
    "/me/push-devices",
    summary="Register a phone for push",
    response_model=PushDeviceResult,
    description="Saves the phone's system push token for the signed-in user (a token another "
    "user registered moves to this one). When the user signed in with Lynxce, the token is "
    "registered there too, so Lynxce notifies the phone of friend messages and requests.",
)
async def register_push_device(
    body: PushDeviceBody,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> PushDeviceResult:
    device = PushDevice(
        user_id=user.id,
        platform=body.platform,
        token=body.token,
        bundle_id=body.bundle_id,
        environment=body.environment,
        app_version=body.app_version,
        device_name=body.device_name,
        updated_at=0,
    )
    return PushDeviceResult(push=await register_device(server.services, user.id, device))


@router.delete(
    "/me/push-devices/{token}",
    status_code=204,
    summary="Unregister a phone",
    description="Forget the token, here and on Lynxce. Phones call it when signing out.",
)
async def unregister_push_device(
    token: str = Path(..., pattern=_TOKEN),
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> Response:
    await unregister_device(server.services, user.id, token)
    return Response(status_code=204)


@router.get(
    "/me/notifications",
    summary="Notifications since an id",
    response_model=NotificationsResult,
    description="The user's notifications with an id above `after`, oldest first, at most 20, "
    "from the last three days. Phones that cannot get pushes turn them into local notifications.",
)
async def list_notifications(
    after: int = Query(0, ge=0, description="The last notification id the phone has shown."),
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> NotificationsResult:
    repo = server.services.user_notification_repo
    rows = await asyncio.to_thread(repo.list_after, user.id, after)
    latest = await asyncio.to_thread(repo.latest_id, user.id)
    locale = locale_from_user_row(user)
    notifications = []
    for row in rows:
        # Older versions stored content previews. Do not re-expose them through polling.
        pending = row.data.get("waiting")
        waiting = None if pending is None else pending == "true"
        title, body = notification_copy(row.kind, locale, waiting=waiting)
        notifications.append(
            NotificationItem(
                id=row.id,
                kind=row.kind,
                title=title,
                body=body,
                data={
                    key: row.data[key]
                    for key in ("kind", "agent_id", "thread_id")
                    if key in row.data
                },
                created_at=row.created_at,
            )
        )
    return NotificationsResult(notifications=notifications, latest_id=latest)
