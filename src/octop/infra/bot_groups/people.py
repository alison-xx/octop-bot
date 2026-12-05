"""People in Octop Bot groups: Lynxce friends sharing a group with their Bots (协作群).

People belong to Lynxce, Bots to Octop. A person is identified by their Lynxce account id
(the id Lynxce friends use, and the subject of a cloud tenant's ``lynxce`` SSO identity);
once they use Octop Bot here, the row also carries their Octop user id.

Rules this module enforces (the HTTP layer and the turn scheduler rely on them):

* Only active members (the owner, or people whose row is ``active``) read or post.
* A member can add only their own Lynxce friends, and only when the owner allows members
  to invite. A friend who has never used Octop Bot here joins as ``pending`` and is told in
  a Lynxce chat; their first visit makes them active.
* Everyone brings only their own Bots. A Bot leaves with the person who brought it.
* Calling someone else's Bot is a guest turn: billed to the caller, without the Bot owner's
  private files, connectors, computers or memory. A Bot's owner can close it to guests.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from octop.i18n import tr
from octop.infra.agents.bot_appearance import Appearance, bot_appearance
from octop.infra.agents.bot_workspace import can_join_bot_group, chief_key, require_own_bot
from octop.infra.db.repos.agents import AgentRow
from octop.infra.db.services import SharedServices
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.identity import User
from octop.infra.utils.ulid import new_ulid

logger = logging.getLogger(__name__)

MAX_PEOPLE = 50
MAX_GUEST_BOTS = 5
INVITE_URL = "https://bot.lynxce.cn"
# Messages a person may post in one group per minute.
MESSAGES_PER_MINUTE = 20


def _guests_off_key(agent_id: str) -> str:
    return f"octop_bot:guest_mentions_off:{agent_id}"


class Person(BaseModel):
    lynxce_id: str = Field(description="Lynxce account id (the id friends use)")
    display_name: str
    avatar_url: str = ""
    role: Literal["owner", "member"]
    state: Literal["active", "pending"] = Field(
        description="pending: invited, has not opened Octop Bot yet"
    )
    is_me: bool = False


class GroupBot(BaseModel):
    agent_id: str
    name: str
    description: str = ""
    avatar: Appearance
    owner_id: str | None = Field(
        default=None, description="Lynxce id of the person who brought this Bot"
    )
    mine: bool = Field(description="I brought this Bot (calling it is a full, owner turn)")
    accepts_guests: bool = Field(description="Members other than its owner may @ it")


class Members(BaseModel):
    people: list[Person]
    bots: list[GroupBot]
    allow_member_invite: bool
    can_invite: bool = Field(description="I may add my friends now")


# ---- identity ----


def lynxce_identity(services: SharedServices, user_id: int) -> tuple[str, str, str] | None:
    """``(lynxce_id, display_name, avatar_url)`` of a user signed in with Lynxce."""
    from octop.infra.auth.lynxce_cloud import cloud_status

    status = cloud_status(services, user_id)
    if not status.connected or not status.account_id:
        return None
    return status.account_id, status.display_name or "", status.avatar_url or ""


def claim_invites(services: SharedServices, user_id: int) -> None:
    """Join the groups friends added me to before I used Octop Bot here."""
    me = lynxce_identity(services, user_id)
    if me is None:
        return
    repo = services.repos.bot_group_repo
    repo.claim_pending(me[0], user_id)
    if me[1]:
        repo.refresh_person(*me)


# ---- membership ----


def active_people(services: SharedServices, row: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        p
        for p in services.repos.bot_group_repo.people(row["group_id"])
        if p["state"] == "active" and p["user_id"] is not None
    ]


def member_user_ids(services: SharedServices, row: dict[str, Any]) -> set[int]:
    """Octop users who may read and post: the owner and every active person."""
    return {int(row["user_id"]), *(int(p["user_id"]) for p in active_people(services, row))}


def is_collaborative(services: SharedServices, row: dict[str, Any]) -> bool:
    """The group has (or awaits) someone besides its owner."""
    owner = int(row["user_id"])
    return any(
        p["state"] in {"active", "pending"} and p["user_id"] != owner
        for p in services.repos.bot_group_repo.people(row["group_id"])
    )


def accepts_guests(services: SharedServices, agent_id: str) -> bool:
    return services.settings_repo.get(_guests_off_key(agent_id)) != "1"


def set_accepts_guests(services: SharedServices, user_id: int, agent_id: str, on: bool) -> bool:
    require_own_bot(services, user_id, agent_id)
    if on:
        services.settings_repo.delete(_guests_off_key(agent_id))
    else:
        services.settings_repo.set(_guests_off_key(agent_id), "1")
    return on


def group_bots(services: SharedServices, row: dict[str, Any]) -> dict[str, AgentRow]:
    """The group's Bots that may still work in it.

    A Bot works only while it can join groups and the person who brought it is still in.
    """
    allowed = member_user_ids(services, row)
    found: dict[str, AgentRow] = {}
    for agent_id in json.loads(row["member_ids"]):
        bot = services.agent_repo.get(agent_id)
        if bot is not None and bot.user_id in allowed and can_join_bot_group(bot):
            found[agent_id] = bot
    return found


def callable_by(services: SharedServices, user_id: int, bot: AgentRow) -> bool:
    return bot.user_id == user_id or accepts_guests(services, bot.agent_id)


def require_callable(services: SharedServices, user_id: int, bots: list[AgentRow]) -> None:
    if any(not callable_by(services, user_id, bot) for bot in bots):
        raise OctopError.localized(ErrorCode.BOT_GROUP_BOT_CLOSED)


def members(services: SharedServices, user_id: int, row: dict[str, Any]) -> Members:
    owner_id = int(row["user_id"])
    people_rows = [
        {**p, "role_owner": p["user_id"] == owner_id}
        for p in services.repos.bot_group_repo.people(row["group_id"])
    ]
    lynxce_of = {int(p["user_id"]): p["lynxce_id"] for p in people_rows if p["user_id"]}
    people = [
        Person(
            lynxce_id=p["lynxce_id"],
            display_name=p["display_name"],
            avatar_url=p["avatar_url"],
            role="owner" if p["role_owner"] else "member",
            state=p["state"],
            is_me=p["user_id"] == user_id,
        )
        for p in people_rows
        if p["state"] in {"active", "pending"}
    ]
    if not any(p.role == "owner" for p in people):
        me = lynxce_identity(services, owner_id)
        people.insert(
            0,
            Person(
                lynxce_id=me[0] if me else "",
                display_name=me[1] if me else "",
                avatar_url=me[2] if me else "",
                role="owner",
                state="active",
                is_me=owner_id == user_id,
            ),
        )
    chiefs: dict[int, str] = {}
    bots = []
    for agent_id, bot in group_bots(services, row).items():
        assert bot.user_id is not None
        if bot.user_id not in chiefs:
            chiefs[bot.user_id] = services.settings_repo.get(chief_key(bot.user_id)) or ""
        look = bot_appearance(services.settings_repo, bot, chiefs[bot.user_id])
        mine = bot.user_id == user_id
        if not mine and look.source == "photo":
            # Photos are served to their owner only; others see the Bot's character.
            look = look.model_copy(update={"source": "character"})
        bots.append(
            GroupBot(
                agent_id=agent_id,
                name=bot.name,
                description=bot.description or "",
                avatar=look,
                owner_id=lynxce_of.get(bot.user_id),
                mine=mine,
                accepts_guests=accepts_guests(services, agent_id),
            )
        )
    invite = bool(row["allow_member_invite"])
    return Members(
        people=people,
        bots=bots,
        allow_member_invite=invite,
        can_invite=(owner_id == user_id or invite)
        and lynxce_identity(services, user_id) is not None,
    )


# ---- changes ----


def _system(
    services: SharedServices, group_id: str, kind: str, key: str, user: User, **values: str
) -> None:
    services.repos.bot_group_repo.system_line(
        group_id, kind, tr(f"bot_rooms.{key}", user.locale, **values)
    )


def _ensure_owner_row(services: SharedServices, row: dict[str, Any]) -> None:
    owner = int(row["user_id"])
    repo = services.repos.bot_group_repo
    if any(p["user_id"] == owner for p in repo.people(row["group_id"])):
        return
    me = lynxce_identity(services, owner)
    if me is None:
        raise OctopError.localized(ErrorCode.BOT_CLOUD_SESSION_REQUIRED)
    repo.add_person(
        row["group_id"],
        lynxce_id=me[0],
        user_id=owner,
        display_name=me[1],
        avatar_url=me[2],
        invited_by=None,
    )


async def add_people(
    services: SharedServices, user: User, row: dict[str, Any], lynxce_ids: list[str]
) -> list[str]:
    """Add my Lynxce friends; returns the ids that joined as pending (not on Octop Bot yet)."""
    from octop.infra.cloud.bot_cloud.accounts import tenant_for_account
    from octop.infra.desktop import bot_cloud_enabled
    from octop.infra.social.friends import Friends

    group_id = row["group_id"]
    if int(row["user_id"]) != user.id and not row["allow_member_invite"]:
        raise OctopError.localized(ErrorCode.BOT_GROUP_OWNER_ONLY)
    me = await asyncio.to_thread(lynxce_identity, services, user.id)
    if not bot_cloud_enabled() or me is None:
        raise OctopError.localized(ErrorCode.BOT_CLOUD_SESSION_REQUIRED)
    wanted = [i for i in dict.fromkeys(lynxce_ids) if i and i != me[0]]
    if not wanted:
        return []
    friends = Friends(services, user.id, user.username)
    known = {f.user_id: f for f in await friends.friends()}
    if any(i not in known or known[i].blocked for i in wanted):
        raise OctopError.localized(ErrorCode.FRIEND_NOT_FRIENDS)
    repo = services.repos.bot_group_repo
    rows = await asyncio.to_thread(repo.people, group_id)
    present = {p["lynxce_id"] for p in rows if p["state"] in {"active", "pending"}}
    if int(row["user_id"]) != user.id and any(
        p["lynxce_id"] in wanted and p["state"] == "removed" for p in rows
    ):
        # Someone the owner removed comes back only when the owner adds them.
        raise OctopError.localized(ErrorCode.BOT_GROUP_OWNER_ONLY)
    wanted = [i for i in wanted if i not in present]
    if not wanted:
        return []
    if len(present | {me[0]}) + len(wanted) > MAX_PEOPLE:
        raise OctopError.localized(
            ErrorCode.BOT_GROUP_PEOPLE_LIMIT,
            details={"limit": MAX_PEOPLE, "bots": MAX_GUEST_BOTS},
        )
    await asyncio.to_thread(_ensure_owner_row, services, row)
    pending = []
    for lynxce_id in wanted:
        tenant = await asyncio.to_thread(tenant_for_account, services, lynxce_id)
        user_id = tenant.id if tenant is not None and not tenant.disabled else None
        if user_id is None:
            pending.append(lynxce_id)
        await asyncio.to_thread(
            repo.add_person,
            group_id,
            lynxce_id=lynxce_id,
            user_id=user_id,
            display_name=known[lynxce_id].display_name,
            avatar_url=known[lynxce_id].avatar_url,
            invited_by=user.id,
        )
    if row["reply_mode"] == "all_members":
        # Every Bot answering every person's chat would spend everyone's credits.
        await asyncio.to_thread(repo.set_reply_mode, group_id, "mention_only")
    await asyncio.to_thread(
        _system,
        services,
        group_id,
        "people",
        "people_added",
        user,
        inviter=me[1] or user.username,
        names="、".join(known[i].display_name for i in wanted),
    )
    for lynxce_id in pending:
        # The only message Octop sends as the user: a fixed invitation to their own friend.
        try:
            chat = await friends.open_chat(lynxce_id)
            await friends.send(
                chat.id,
                tr(
                    "bot_rooms.invite_dm",
                    user.locale,
                    inviter=me[1] or user.username,
                    room=row["name"],
                    url=INVITE_URL,
                ),
                f"octop-group-invite-{group_id}-{lynxce_id}-{new_ulid()}",
                [],
            )
        except OctopError:
            logger.warning("Could not send the group invitation to a pending member")
    return pending


def successor(services: SharedServices, row: dict[str, Any], leaving: int) -> int | None:
    """Who takes over ``leaving``'s group: the earliest-joined person still in it.

    Only people with an enabled account here (no pending invitations, no Bots, not
    ``leaving``). ``None`` when nobody is left.
    """
    owner = int(row["user_id"])
    for person in sorted(active_people(services, row), key=lambda p: (p["joined_at"], p["id"])):
        uid = int(person["user_id"])
        if uid in {leaving, owner}:
            continue
        account = services.user_repo.get(uid)
        if account is not None and not account.disabled:
            return uid
    return None


def hand_over(services: SharedServices, row: dict[str, Any], to_user: int) -> bool:
    """Make ``to_user`` the owner. The former owner's Bots leave; if one was the administrator,
    the group goes to mentions only, as when the administrator is removed. The former owner
    stays a member until they leave (see :func:`remove_person`)."""
    owner = int(row["user_id"])
    keep = [
        agent_id
        for agent_id in json.loads(row["member_ids"])
        if (bot := services.agent_repo.get(agent_id)) is None or bot.user_id != owner
    ]
    admin, mode = row["admin_id"], row["reply_mode"]
    if admin and admin not in keep:
        admin, mode = "", "mention_only"
    return services.repos.bot_group_repo.transfer(
        row["group_id"], owner, to_user, keep, admin, mode
    )


def remove_person(
    services: SharedServices, user: User, row: dict[str, Any], lynxce_id: str
) -> None:
    """The owner removes someone, or a member leaves (``lynxce_id`` is their own)."""
    repo = services.repos.bot_group_repo
    people = repo.people(row["group_id"])
    target = next(
        (p for p in people if p["lynxce_id"] == lynxce_id and p["state"] in {"active", "pending"}),
        None,
    )
    if target is None:
        raise OctopError.localized(ErrorCode.TEAM_MEMBER_INVALID)
    owner = int(row["user_id"])
    leaving = target["user_id"] == user.id
    if target["user_id"] == owner:
        # The owner deletes the group instead; its files live under the owner.
        raise OctopError.localized(ErrorCode.BOT_GROUP_OWNER_ONLY)
    if not leaving and user.id != owner:
        raise OctopError.localized(ErrorCode.BOT_GROUP_OWNER_ONLY)
    keep = [
        agent_id
        for agent_id in json.loads(row["member_ids"])
        if target["user_id"] is None
        or (bot := services.agent_repo.get(agent_id)) is None
        or bot.user_id != target["user_id"]
    ]
    if repo.set_person_left(row["group_id"], lynxce_id, keep, removed=not leaving):
        _system(
            services,
            row["group_id"],
            "people",
            "person_left" if leaving else "person_removed",
            user,
            name=target["display_name"],
        )


def add_bots(
    services: SharedServices, user: User, row: dict[str, Any], agent_ids: list[str]
) -> None:
    """Bring my own Bots into a group I am in."""
    from octop.infra.bot_groups.service import MAX_GROUP_MEMBERS

    current = json.loads(row["member_ids"])
    new = [a for a in dict.fromkeys(agent_ids) if a not in current]
    if not new:
        return
    bots = []
    for agent_id in new:
        bot = services.agent_repo.get(agent_id)
        if bot is None or bot.user_id != user.id or not can_join_bot_group(bot):
            raise OctopError.localized(ErrorCode.TEAM_MEMBER_INVALID)
        bots.append(bot)
    mine = [a for a in current if (b := services.agent_repo.get(a)) and b.user_id == user.id]
    if len(current) + len(new) > MAX_GROUP_MEMBERS or (
        user.id != int(row["user_id"]) and len(mine) + len(new) > MAX_GUEST_BOTS
    ):
        raise OctopError.localized(
            ErrorCode.BOT_GROUP_PEOPLE_LIMIT,
            details={"limit": MAX_PEOPLE, "bots": MAX_GUEST_BOTS},
        )
    services.repos.bot_group_repo.set_bots(row["group_id"], [*current, *new], row["admin_id"])
    if is_collaborative(services, row):
        _system(
            services,
            row["group_id"],
            "bots",
            "bots_added",
            user,
            inviter=(lynxce_identity(services, user.id) or ("", user.username))[1] or user.username,
            names="、".join(b.name for b in bots),
        )


def remove_bot(services: SharedServices, user: User, row: dict[str, Any], agent_id: str) -> None:
    """The Bot's owner or the group owner takes a Bot out."""
    current = json.loads(row["member_ids"])
    bot = services.agent_repo.get(agent_id)
    if agent_id not in current:
        raise OctopError.localized(ErrorCode.TEAM_MEMBER_INVALID)
    if user.id != int(row["user_id"]) and (bot is None or bot.user_id != user.id):
        raise OctopError.localized(ErrorCode.BOT_GROUP_OWNER_ONLY)
    keep = [a for a in current if a != agent_id]
    admin = row["admin_id"]
    repo = services.repos.bot_group_repo
    if admin == agent_id:
        admin = ""
        repo.set_reply_mode(row["group_id"], "mention_only")
    elif not keep:
        raise OctopError.localized(ErrorCode.TEAM_MEMBER_INVALID)
    repo.set_bots(row["group_id"], keep, admin)
    if bot is not None and is_collaborative(services, row):
        _system(services, row["group_id"], "bots", "bot_removed", user, name=bot.name)


def assert_rate(services: SharedServices, user_id: int, group_id: str) -> None:
    sent = services.repos.bot_group_repo.recent_messages_by(
        group_id, user_id, int(time.time()) - 60
    )
    if sent >= MESSAGES_PER_MINUTE:
        raise OctopError.localized(ErrorCode.BOT_GROUP_RATE_LIMITED)


async def report_message(
    services: SharedServices, user: User, row: dict[str, Any], message_id: str, reason: str
) -> None:
    """Report a person's message to Lynxce; the room lives here, so a summary goes along."""
    from octop.infra.social.friends import Friends

    repo = services.repos.bot_group_repo
    found = next(
        (
            m
            for m in await asyncio.to_thread(repo.messages, row["group_id"])
            if m["message_id"] == message_id and m["role"] == "user"
        ),
        None,
    )
    sender = found["sender_user_id"] if found else None
    if found is None or sender in {None, user.id}:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    person = next(
        (
            p
            for p in await asyncio.to_thread(repo.people, row["group_id"])
            if p["user_id"] == sender
        ),
        None,
    )
    if person is None:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    details = f"Octop Bot group {row['group_id']} message {message_id}: {found['text'][:800]}"
    await Friends(services, user.id, user.username).report(
        person["lynxce_id"], reason, details, None
    )
