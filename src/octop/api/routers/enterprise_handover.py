"""Offboarding handover: list members who left, hand their resources to a colleague or archive
them, and see past handovers.

Only on an enterprise instance; requires ``org.handover`` (``docs/octop-bot-enterprise.md``
§5.4, §13.11). Chats never move to the recipient: they stay in the leaver's archive, which is
deleted 90 days after the handover.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from octop.api.deps import get_server, require_permission
from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.enterprise import handover
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User

router = APIRouter()


def _enterprise_only() -> None:
    if not bot_enterprise_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)


class PendingLeaver(BaseModel):
    user_id: int
    username: str
    display_name: str | None = None
    department_id: str | None = None
    bots: int = Field(description="Bots the recipient would get a copy of.")
    knowledge_bases: int = Field(description="Knowledge bases the member owns.")
    cron_jobs: int = Field(description="Scheduled tasks the member made.")


class CopiedBot(BaseModel):
    from_: str = Field(alias="from", description="The leaver's Bot, kept in the archive.")
    to: str = Field(description="The recipient's new Bot.")
    name: str

    model_config = {"populate_by_name": True}


class HandoverRecord(BaseModel):
    handover_id: str
    from_user_id: int
    from_username: str
    to_user_id: int | None = Field(None, description="Null when everything was archived.")
    created_by: str
    created_at: int = Field(description="Unix seconds.")
    purge_after: int = Field(
        description="Unix seconds; the leaver's archive (chats included) is deleted after this."
    )
    purged_at: int | None = None
    cancelled_at: int | None = Field(
        None, description="Set when the member came back before the archive was deleted."
    )
    bots: list[CopiedBot] = Field(default_factory=list)
    knowledge_bases: list[str] = Field(default_factory=list)
    cron_jobs: int = 0
    channels: int = Field(0, description="IM channels disconnected.")
    connectors_deleted: int = Field(0, description="Personal connectors and tokens deleted.")
    connectors_moved: int = Field(0, description="Company connectors given a new maintainer.")


class HandoverList(BaseModel):
    pending: list[PendingLeaver]
    done: list[HandoverRecord]
    archive_days: int = handover.ARCHIVE_DAYS


class HandoverRequest(BaseModel):
    from_user_id: int = Field(description="A member whose employment status is left.")
    to_user_id: int | None = Field(
        None,
        description="A current member to receive Bots, knowledge bases and tasks; "
        "null archives everything.",
    )


def _record(row: Any) -> HandoverRecord:
    summary = row.summary
    return HandoverRecord(
        handover_id=row.handover_id,
        from_user_id=row.from_user_id,
        from_username=row.from_username,
        to_user_id=row.to_user_id,
        created_by=row.created_by,
        created_at=row.created_at,
        purge_after=row.purge_after,
        purged_at=row.purged_at,
        cancelled_at=row.cancelled_at,
        bots=[CopiedBot.model_validate(b) for b in summary.get("bots", [])],
        knowledge_bases=list(summary.get("knowledge_bases", [])),
        cron_jobs=int(summary.get("cron_jobs", 0)),
        channels=int(summary.get("channels", 0)),
        connectors_deleted=int(summary.get("connectors_deleted", 0)),
        connectors_moved=int(summary.get("connectors_moved", 0)),
    )


@router.get(
    "/handovers",
    response_model=HandoverList,
    summary="Members waiting for handover, and past handovers",
    description="Members who left and were not handed over yet, then the latest handovers. "
    "Requires org.handover.",
    dependencies=[Depends(_enterprise_only)],
)
async def list_handovers(
    _: User = Depends(require_permission("org.handover")),
    server: Any = Depends(get_server),
) -> HandoverList:
    services = server.services
    return HandoverList(
        pending=[PendingLeaver(**vars(p)) for p in handover.pending(services)],
        done=[_record(r) for r in services.org_handover_repo.recent()],
    )


@router.post(
    "/handovers",
    response_model=HandoverRecord,
    summary="Hand over a member who left",
    description="The recipient gets copies of the leaver's Bots (persona, skills and files, "
    "without chats or memory), their knowledge bases and scheduled tasks. The leaver's IM "
    "channels are disconnected, personal connectors deleted, sessions and API tokens "
    "revoked. Their chats stay in the archive, deleted after 90 days. Requires org.handover.",
    dependencies=[Depends(_enterprise_only)],
)
async def create_handover(
    body: HandoverRequest,
    user: User = Depends(require_permission("org.handover")),
    server: Any = Depends(get_server),
) -> HandoverRecord:
    runtime = server.app_runtime
    assert runtime is not None
    row = await handover.hand_over(
        server.services,
        registry=runtime.agent_registry,
        gateway=runtime.gateway,
        cron_manager=runtime.cron_manager,
        user_manager=runtime.user_manager,
        from_user_id=body.from_user_id,
        to_user_id=body.to_user_id,
        actor=user.username,
        actor_user_id=user.id,
    )
    return _record(row)
