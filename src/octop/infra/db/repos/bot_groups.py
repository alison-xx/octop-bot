"""Persistence of Bot rooms, their public timeline, and retryable turns."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import now_ts
from octop.infra.utils.ulid import new_ulid


@dataclass(frozen=True)
class ImportedTimeline:
    source_key: str
    memory: str
    goal: str | None
    messages: Iterable[dict[str, Any]]


def _read_key(user_id: int, group_id: str) -> str:
    return f"bot-room-read:{user_id}:{group_id}"


# The group's owner, or a person who joined it (SQL fragment over ``g``; one user id parameter
# for each of the two placeholders).
_MEMBER = (
    "(g.user_id=? OR EXISTS(SELECT 1 FROM bot_group_people p WHERE p.group_id=g.group_id "
    "AND p.user_id=? AND p.state='active'))"
)


def mention_list(user_ids: Iterable[int]) -> str | None:
    """Stored form of mentioned people: ``,3,5,`` so ``LIKE '%,3,%'`` finds one."""
    ids = sorted(set(user_ids))
    return "," + ",".join(str(i) for i in ids) + "," if ids else None


class BotGroupRepo:
    LEASE_SECONDS = 120

    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def list_by_owner(self, user_id: int) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM bot_groups WHERE user_id=? ORDER BY id", (user_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def list_visible(self, user_id: int) -> list[dict[str, Any]]:
        """Groups I own or joined."""
        with self._db.connect() as conn:
            rows = conn.execute(
                f"SELECT g.* FROM bot_groups g WHERE {_MEMBER} ORDER BY g.id", (user_id, user_id)
            ).fetchall()
        return [dict(row) for row in rows]

    def get(self, group_id: str, user_id: int) -> dict[str, Any] | None:
        """The group, when ``user_id`` owns it or is an active member of it."""
        with self._db.connect() as conn:
            row = conn.execute(
                f"SELECT g.* FROM bot_groups g WHERE g.group_id=? AND {_MEMBER}",
                (group_id, user_id, user_id),
            ).fetchone()
        return dict(row) if row else None

    def owned(self, group_id: str, user_id: int) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM bot_groups WHERE group_id=? AND user_id=?", (group_id, user_id)
            ).fetchone()
        return dict(row) if row else None

    # -- people ------------------------------------------------------------------------

    def people(self, group_id: str) -> list[dict[str, Any]]:
        """Everyone ever added, in joining order (``state``: active, pending or left)."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM bot_group_people WHERE group_id=? ORDER BY id", (group_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def add_person(
        self,
        group_id: str,
        *,
        lynxce_id: str,
        user_id: int | None,
        display_name: str,
        avatar_url: str,
        invited_by: int | None,
    ) -> None:
        """Add (or re-add after leaving) a person; active when they already use Octop Bot."""
        state = "active" if user_id is not None else "pending"
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO bot_group_people(group_id,lynxce_id,user_id,display_name,avatar_url,"
                "invited_by,state,joined_at) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(group_id,lynxce_id) DO UPDATE SET user_id=excluded.user_id,"
                "display_name=excluded.display_name,avatar_url=excluded.avatar_url,"
                "invited_by=excluded.invited_by,state=excluded.state,joined_at=excluded.joined_at "
                "WHERE bot_group_people.state IN ('left','removed')",
                (
                    group_id,
                    lynxce_id,
                    user_id,
                    display_name,
                    avatar_url,
                    invited_by,
                    state,
                    now_ts(),
                ),
            )

    def set_person_left(
        self, group_id: str, lynxce_id: str, member_ids: list[str], *, removed: bool = False
    ) -> bool:
        """Mark a person gone (``removed`` by the owner, else left) and store the group's
        remaining Bots in one step."""
        with self._db.transaction() as conn:
            changed = conn.execute(
                "UPDATE bot_group_people SET state=? WHERE group_id=? AND lynxce_id=? "
                "AND state IN ('active','pending')",
                ("removed" if removed else "left", group_id, lynxce_id),
            ).rowcount
            if changed:
                conn.execute(
                    "UPDATE bot_groups SET member_ids=? WHERE group_id=?",
                    (json.dumps(member_ids), group_id),
                )
        return bool(changed)

    def claim_pending(self, lynxce_id: str, user_id: int) -> int:
        """Someone invited before they used Octop Bot joins those groups now."""
        with self._db.transaction() as conn:
            return int(
                conn.execute(
                    "UPDATE bot_group_people SET user_id=?, state='active' "
                    "WHERE lynxce_id=? AND state='pending'",
                    (user_id, lynxce_id),
                ).rowcount
            )

    def refresh_person(self, lynxce_id: str, display_name: str, avatar_url: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE bot_group_people SET display_name=?, avatar_url=? WHERE lynxce_id=? "
                "AND (display_name<>? OR avatar_url<>?)",
                (display_name, avatar_url, lynxce_id, display_name, avatar_url),
            )

    def set_reply_mode(self, group_id: str, mode: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("UPDATE bot_groups SET reply_mode=? WHERE group_id=?", (mode, group_id))

    def set_allow_member_invite(self, group_id: str, allowed: bool) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE bot_groups SET allow_member_invite=? WHERE group_id=?",
                (int(allowed), group_id),
            )

    def set_bots(self, group_id: str, member_ids: list[str], admin_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE bot_groups SET member_ids=?, admin_id=? WHERE group_id=?",
                (json.dumps(member_ids), admin_id, group_id),
            )

    def system_line(self, group_id: str, kind: str, text: str) -> None:
        """A timeline notice outside any turn (people joining or leaving)."""
        request_id = f"system-{new_ulid()}"
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO bot_group_turns(group_id,request_id,input_json,lease_until,finished) "
                "VALUES(?,?,'[]',0,1)",
                (group_id, request_id),
            )
            conn.execute(
                "INSERT INTO bot_group_messages(message_id,group_id,request_id,slot,role,text,"
                "created_at) VALUES(?,?,?,?,'event',?,?)",
                (new_ulid(), group_id, request_id, f"event:{kind}", text, now_ts()),
            )

    def recent_messages_by(self, group_id: str, user_id: int, since: int) -> int:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM bot_group_messages WHERE group_id=? AND role='user' "
                "AND sender_user_id=? AND created_at>=?",
                (group_id, user_id, since),
            ).fetchone()
        return int(row["n"])

    def published_reply(
        self, thread_id: str, raw: str, visible: str, timestamp_ms: int
    ) -> str | None:
        """Resolve a member checkpoint's Goal-bearing answer to its published room text."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT text FROM bot_group_messages WHERE thread_id=? AND role='assistant' "
                "AND text IN (?,?) ORDER BY abs(created_at-?),id DESC LIMIT 1",
                (thread_id, raw, visible, timestamp_ms // 1000),
            ).fetchone()
        return str(row["text"]) if row else None

    def create(
        self,
        user_id: int,
        name: str,
        admin: str,
        members: list[str],
        mode: str,
        *,
        imported: ImportedTimeline | None = None,
    ) -> str:
        group_id = new_ulid()
        with self._db.transaction() as conn:
            if imported is not None:
                # Claim before publication. A second worker sees the same committed owner/group.
                conn.execute(
                    "INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE "
                    "SET value=excluded.value WHERE NOT EXISTS(SELECT 1 FROM bot_groups "
                    "WHERE group_id=settings.value AND user_id=?)",
                    (imported.source_key, group_id, user_id),
                )
                row = conn.execute(
                    "SELECT value FROM settings WHERE key=?", (imported.source_key,)
                ).fetchone()
                assert row is not None
                if row["value"] != group_id:
                    return str(row["value"])
            conn.execute(
                "INSERT INTO bot_groups(group_id,user_id,name,admin_id,member_ids,reply_mode,"
                "created_at) VALUES(?,?,?,?,?,?,?)",
                (group_id, user_id, name, admin, json.dumps(members), mode, now_ts()),
            )
            if imported is not None:
                conn.execute(
                    "UPDATE bot_groups SET memory=?, goal=? WHERE group_id=?",
                    (imported.memory, imported.goal, group_id),
                )
                self._insert_messages(conn, group_id, imported.messages)
            self._mark_read(conn, group_id, user_id)
        return group_id

    def activity(self, user_id: int) -> list[dict[str, Any]]:
        """Replies after the owner's read cursor and the latest visible message, per group."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT g.group_id, g.user_id AS owner_id, r.value IS NULL AS no_cursor, "
                "(SELECT COUNT(*) FROM bot_group_messages m "
                "WHERE m.group_id=g.group_id AND (m.role IN ('assistant','error') OR "
                "(m.role='user' AND m.sender_user_id IS NOT NULL AND m.sender_user_id<>?)) "
                "AND m.id>CAST(r.value AS INTEGER)) AS unread_count, "
                "(SELECT COUNT(*) FROM bot_group_messages m WHERE m.group_id=g.group_id "
                "AND m.role='user' AND m.mentioned_user_ids LIKE ? "
                "AND m.id>CAST(r.value AS INTEGER)) AS mention_count, "
                "(SELECT MAX(m.id) FROM bot_group_messages m WHERE m.group_id=g.group_id "
                "AND m.role!='pass') AS last_pk "
                "FROM bot_groups g LEFT JOIN settings r ON r.key=? || g.group_id "
                f"WHERE {_MEMBER} ORDER BY g.id",
                (user_id, f"%,{user_id},%", _read_key(user_id, ""), user_id, user_id),
            ).fetchall()
            groups = [dict(row) for row in rows]
            last_ids = [g["last_pk"] for g in groups if g["last_pk"] is not None]
            latest: dict[int, dict[str, Any]] = {}
            if last_ids:
                marks = ",".join("?" for _ in last_ids)
                latest = {
                    int(row["id"]): dict(row)
                    for row in conn.execute(
                        "SELECT id,message_id,group_id,request_id,slot,role,agent_id,text,"
                        "thread_id,created_at,sender_user_id FROM bot_group_messages "
                        f"WHERE id IN ({marks})",
                        tuple(last_ids),
                    ).fetchall()
                }
        # Groups from before read tracking start reading at their latest message,
        # so history stays read and later replies count.
        for group in groups:
            if group.pop("no_cursor"):
                self.mark_read(group["group_id"], user_id)
        for group in groups:
            pk = group.pop("last_pk")
            group["unread_count"] = int(group["unread_count"] or 0)
            group["mention_count"] = int(group["mention_count"] or 0)
            group["last_message"] = latest.get(int(pk)) if pk is not None else None
        return groups

    def mark_read(self, group_id: str, user_id: int) -> None:
        with self._db.transaction() as conn:
            self._mark_read(conn, group_id, user_id)

    @staticmethod
    def _mark_read(conn: Any, group_id: str, user_id: int) -> None:
        conn.execute(
            "INSERT INTO settings(key,value) SELECT ?, CAST(COALESCE(MAX(m.id),0) AS TEXT) "
            "FROM bot_groups g LEFT JOIN bot_group_messages m ON m.group_id=g.group_id "
            f"WHERE g.group_id=? AND {_MEMBER} GROUP BY g.group_id "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (_read_key(user_id, group_id), group_id, user_id, user_id),
        )

    def update(
        self,
        group_id: str,
        user_id: int,
        name: str,
        admin: str,
        members: list[str],
        mode: str,
        max_hops: int = 8,
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE bot_groups SET name=?,admin_id=?,member_ids=?,reply_mode=?,max_hops=? "
                "WHERE group_id=? AND user_id=?",
                (name, admin, json.dumps(members), mode, max_hops, group_id, user_id),
            )

    def delete(self, group_id: str, user_id: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "DELETE FROM settings WHERE (key LIKE ? OR key LIKE ?) AND value = ? AND EXISTS "
                "(SELECT 1 FROM bot_groups WHERE group_id = ? AND user_id = ?)",
                (
                    f"bot-room-im:{user_id}:%",
                    f"bot-room-im-sent:{user_id}:%",
                    group_id,
                    group_id,
                    user_id,
                ),
            )
            conn.execute(
                "DELETE FROM settings WHERE key LIKE ? AND EXISTS "
                "(SELECT 1 FROM bot_groups WHERE group_id=? AND user_id=?)",
                (_read_key(0, group_id).replace(":0:", ":%:"), group_id, user_id),
            )
            conn.execute(
                "DELETE FROM bot_groups WHERE group_id=? AND user_id=?", (group_id, user_id)
            )

    def transfer(
        self,
        group_id: str,
        from_user: int,
        to_user: int,
        member_ids: list[str],
        admin_id: str,
        reply_mode: str,
    ) -> bool:
        """Give ``from_user``'s group to ``to_user``; False when ``from_user`` no longer owns it.

        The former owner's IM links to the group go with their channels.
        """
        with self._db.transaction() as conn:
            changed = conn.execute(
                "UPDATE bot_groups SET user_id=?, member_ids=?, admin_id=?, reply_mode=? "
                "WHERE group_id=? AND user_id=?",
                (to_user, json.dumps(member_ids), admin_id, reply_mode, group_id, from_user),
            ).rowcount
            if changed:
                conn.execute(
                    "DELETE FROM settings WHERE (key LIKE ? OR key LIKE ?) AND value = ?",
                    (f"bot-room-im:{from_user}:%", f"bot-room-im-sent:{from_user}:%", group_id),
                )
        return bool(changed)

    def im_sessions(self, user_id: int) -> list[dict[str, Any]]:
        """External conversations seen on the user's own channel instances."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT s.session_key, s.channel_subject_id, s.channel_chat_type, "
                "c.channel_id, c.kind, c.name FROM sessions s "
                "JOIN channels c ON c.channel_id=s.channel_id AND c.agent_id=s.agent_id "
                "JOIN agents a ON a.agent_id=c.agent_id "
                "WHERE s.user_id=? AND c.user_id=? AND a.user_id=? AND c.kind=s.channel_type "
                "AND s.channel_subject_id IS NOT NULL ORDER BY s.updated_at DESC",
                (user_id, user_id, user_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def unlink_im(self, key: str, group_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM settings WHERE key=? AND value=?", (key, group_id))

    def claim_im_reply(self, owner: int, binding: str, group_id: str, request_id: str) -> bool:
        """Only a finished turn on the still-linked conversation may emit a reply once."""
        with self._db.transaction() as conn:
            return bool(
                conn.execute(
                    "INSERT INTO settings(key,value) SELECT ?, t.group_id FROM bot_group_turns t "
                    "JOIN settings b ON b.key=? AND b.value=t.group_id "
                    "WHERE t.group_id=? AND t.request_id=? AND t.finished=1 "
                    "ON CONFLICT(key) DO NOTHING",
                    (
                        f"bot-room-im-sent:{owner}:{group_id}:{request_id}",
                        binding,
                        group_id,
                        request_id,
                    ),
                ).rowcount
            )

    def set_memory(self, group_id: str, user_id: int, memory: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE bot_groups SET memory=? WHERE group_id=? AND user_id=?",
                (memory, group_id, user_id),
            )

    def set_goal(self, group_id: str, user_id: int, goal: str, previous: str | None) -> bool:
        with self._db.transaction() as conn:
            return bool(
                conn.execute(
                    "UPDATE bot_groups SET goal=? WHERE group_id=? AND user_id=? "
                    "AND COALESCE(goal,'')=?",
                    (goal, group_id, user_id, previous or ""),
                ).rowcount
            )

    def messages(
        self,
        group_id: str,
        *,
        after_id: str | None = None,
        request_id: str | None = None,
        recent: int | None = None,
        internal: bool = False,
    ) -> list[dict[str, Any]]:
        sql = (
            "SELECT m.*, (SELECT t.input_json FROM bot_group_turns t WHERE m.role='user' "
            "AND t.group_id=m.group_id AND t.request_id=m.request_id) AS turn_input "
            "FROM bot_group_messages m WHERE group_id=?"
        )
        params: list[Any] = [group_id]
        if not internal:
            sql += " AND role!='pass'"
        if after_id:
            sql += " AND id>(SELECT id FROM bot_group_messages WHERE message_id=? AND group_id=?)"
            params.extend((after_id, group_id))
        if request_id:
            sql += " AND request_id=?"
            params.append(request_id)
        if recent:
            sql += " ORDER BY id DESC LIMIT ?"
            params.append(recent)
        else:
            sql += " ORDER BY id"
        with self._db.connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        result = []
        for row in reversed(rows) if recent else rows:
            entry = dict(row)
            raw = entry.pop("turn_input")
            inputs = json.loads(raw) if raw else []
            entry["attachment_paths"] = inputs[3] if len(inputs) > 3 else []
            result.append(entry)
        return result

    def import_messages(self, group_id: str, messages: list[dict[str, Any]]) -> None:
        """Add a finished timeline moved from another server, keeping its turns and times.

        Each message carries ``request_id``, ``slot``, ``role``, ``agent_id``, ``text`` and
        ``created_at``. A request already present is skipped, so a retried move adds nothing.
        """
        with self._db.transaction() as conn:
            self._insert_messages(conn, group_id, messages)

    @staticmethod
    def _insert_messages(conn: Any, group_id: str, messages: Iterable[dict[str, Any]]) -> None:
        for message in messages:
            conn.execute(
                "INSERT INTO bot_group_turns(group_id,request_id,input_json,lease_until,"
                "finished) VALUES(?,?,'[]',0,1) ON CONFLICT(group_id,request_id) DO NOTHING",
                (group_id, message["request_id"]),
            )
            conn.execute(
                "INSERT INTO bot_group_messages(message_id,group_id,request_id,slot,role,"
                "agent_id,text,created_at) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(group_id,request_id,slot) DO NOTHING",
                (
                    new_ulid(),
                    group_id,
                    message["request_id"],
                    message["slot"],
                    message["role"],
                    message["agent_id"],
                    message["text"],
                    message["created_at"],
                ),
            )

    def has_turn(self, group_id: str, request_id: str) -> bool:
        with self._db.connect() as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM bot_group_turns WHERE group_id=? AND request_id=?",
                    (group_id, request_id),
                ).fetchone()
                is not None
            )

    def was_goal_run(self, group_id: str, request_id: str) -> bool | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT input_json FROM bot_group_turns WHERE group_id=? AND request_id=?",
                (group_id, request_id),
            ).fetchone()
        if row is None:
            return None
        inputs = json.loads(row["input_json"])
        return len(inputs) > 2 and inputs[2] is True

    def claim(
        self,
        group_id: str,
        request_id: str,
        input_json: str,
        text: str,
        token: str,
        *,
        goal_run: bool = False,
        activate: tuple[int, str, str] | None = None,
        sender_user_id: int | None = None,
        mentioned: str | None = None,
    ) -> str:
        ts = now_ts()
        deadline = ts + self.LEASE_SECONDS
        with self._db.transaction() as conn:
            if goal_run:
                # Serialize dispatch across clients, including activation from the goal editor.
                conn.execute("UPDATE bot_groups SET goal=goal WHERE group_id=?", (group_id,))
                others = conn.execute(
                    "SELECT input_json FROM bot_group_turns WHERE group_id=? AND request_id<>? AND finished=0",
                    (group_id, request_id),
                ).fetchall()
                if any(json.loads(other["input_json"])[2:3] == [True] for other in others):
                    return "conflict"
            created = conn.execute(
                "INSERT INTO bot_group_turns(group_id,request_id,input_json,lease_token,lease_until,"
                "initiator_user_id) VALUES(?,?,?,?,?,?) ON CONFLICT(group_id,request_id) DO NOTHING",
                (group_id, request_id, input_json, token, deadline, sender_user_id),
            ).rowcount
            if created:
                if activate is not None:
                    owner, draft, approved = activate
                    if not conn.execute(
                        "UPDATE bot_groups SET goal=? WHERE group_id=? AND user_id=? AND goal=?",
                        (approved, group_id, owner, draft),
                    ).rowcount:
                        conn.execute(
                            "DELETE FROM bot_group_turns WHERE group_id=? AND request_id=?",
                            (group_id, request_id),
                        )
                        return "conflict"
                conn.execute(
                    "INSERT INTO bot_group_messages(message_id,group_id,request_id,slot,role,text,"
                    "created_at,sender_user_id,mentioned_user_ids) "
                    "VALUES(?,?,?,'user','user',?,?,?,?)",
                    (new_ulid(), group_id, request_id, text, ts, sender_user_id, mentioned),
                )
                return "acquired"
            row = conn.execute(
                "SELECT t.input_json,t.finished,COALESCE(t.initiator_user_id,g.user_id) "
                "AS initiator_user_id FROM bot_group_turns t JOIN bot_groups g "
                "ON g.group_id=t.group_id WHERE t.group_id=? AND t.request_id=?",
                (group_id, request_id),
            ).fetchone()
            if row["input_json"] != input_json or (
                # Someone else's request id never reveals or resumes their turn.
                sender_user_id is not None and row["initiator_user_id"] != sender_user_id
            ):
                return "conflict"
            if row["finished"]:
                return "finished"
            resumed = conn.execute(
                "UPDATE bot_group_turns SET lease_token=?,lease_until=? WHERE group_id=? AND "
                "request_id=? AND finished=0 AND lease_until<=?",
                (token, deadline, group_id, request_id, ts),
            ).rowcount
        return "acquired" if resumed else "busy"

    def unfinished(self) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT t.*,COALESCE(t.initiator_user_id,g.user_id) AS user_id "
                "FROM bot_group_turns t JOIN bot_groups g "
                "ON g.group_id=t.group_id WHERE t.finished=0 ORDER BY t.lease_until"
            ).fetchall()
        return [dict(row) for row in rows]

    def begin_reply(
        self, group_id: str, request_id: str, token: str, slot: str, agent_id: str
    ) -> bool:
        with self._db.transaction() as conn:
            return bool(
                conn.execute(
                    "INSERT INTO bot_group_drafts(group_id,request_id,slot,agent_id,text) "
                    "SELECT group_id,request_id,?,?,' ' FROM bot_group_turns WHERE group_id=? "
                    "AND request_id=? AND lease_token=? AND finished=0 ON CONFLICT(group_id,request_id,slot) "
                    "DO NOTHING",
                    (slot, agent_id, group_id, request_id, token),
                ).rowcount
            )

    def lease(
        self,
        group_id: str,
        request_id: str,
        token: str,
        *,
        close: bool = False,
        finished: bool = False,
    ) -> bool:
        with self._db.transaction() as conn:
            return bool(
                conn.execute(
                    "UPDATE bot_group_turns SET lease_until=?,finished=? "
                    "WHERE group_id=? AND request_id=? AND lease_token=? AND finished=0",
                    (
                        0 if close else now_ts() + self.LEASE_SECONDS,
                        int(finished),
                        group_id,
                        request_id,
                        token,
                    ),
                ).rowcount
            )

    def draft(
        self, group_id: str, request_id: str, token: str, slot: str, agent_id: str, text: str
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO bot_group_drafts(group_id,request_id,slot,agent_id,text) "
                "SELECT group_id,request_id,?,?,? FROM bot_group_turns WHERE group_id=? "
                "AND request_id=? AND lease_token=? AND finished=0 ON CONFLICT(group_id,request_id,slot) "
                "DO UPDATE SET text=excluded.text",
                (slot, agent_id, text, group_id, request_id, token),
            )

    def drafts(self, group_id: str, user_id: int) -> list[dict[str, Any]]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT d.agent_id,d.request_id,d.text FROM bot_group_drafts d JOIN bot_group_turns t "
                "ON t.group_id=d.group_id AND t.request_id=d.request_id JOIN bot_groups g ON g.group_id=d.group_id "
                f"WHERE g.group_id=? AND {_MEMBER} AND t.lease_until>? AND t.finished=0 ORDER BY d.agent_id",
                (group_id, user_id, user_id, now_ts()),
            ).fetchall()
        return [dict(r) for r in rows]

    def reply(
        self,
        group_id: str,
        request_id: str,
        token: str,
        slot: str,
        role: str,
        agent_id: str,
        text: str,
        thread_id: str | None,
        *,
        draft_slot: str | None = None,
    ) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO bot_group_messages(message_id,group_id,request_id,slot,role,agent_id,"
                "text,thread_id,created_at) SELECT ?,group_id,request_id,?,?,?,?,?,? FROM "
                "bot_group_turns WHERE group_id=? AND request_id=? AND lease_token=? AND finished=0"
                " ON CONFLICT(group_id,request_id,slot) DO NOTHING",
                (
                    new_ulid(),
                    slot,
                    role,
                    agent_id,
                    text,
                    thread_id,
                    now_ts(),
                    group_id,
                    request_id,
                    token,
                ),
            )
            conn.execute(
                "DELETE FROM bot_group_drafts WHERE group_id=? AND request_id=? AND slot=? AND EXISTS "
                "(SELECT 1 FROM bot_group_turns WHERE group_id=? AND request_id=? AND lease_token=?)",
                (group_id, request_id, draft_slot or slot, group_id, request_id, token),
            )

    # -- delegation records (bot_group_calls) ----------------------------------------------

    OPEN_CALL = ("queued", "running", "waiting")

    def add_call(
        self,
        group_id: str,
        request_id: str,
        token: str,
        *,
        batch_id: str,
        kind: str,
        from_agent: str | None,
        to_agent: str,
        parent_call_id: str | None,
        depth: int,
        task: str,
        expect: str = "",
        goal_task_id: str | None = None,
    ) -> str | None:
        """Record a hand-off while this process still holds the turn's lease."""
        call_id = new_ulid()
        with self._db.transaction() as conn:
            created = conn.execute(
                "INSERT INTO bot_group_calls(call_id,group_id,request_id,batch_id,kind,from_agent,"
                "to_agent,parent_call_id,depth,task,expect,goal_task_id,status,created_at) "
                "SELECT ?,group_id,request_id,?,?,?,?,?,?,?,?,?,'queued',? FROM bot_group_turns "
                "WHERE group_id=? AND request_id=? AND lease_token=? AND finished=0",
                (
                    call_id,
                    batch_id,
                    kind,
                    from_agent,
                    to_agent,
                    parent_call_id,
                    depth,
                    task,
                    expect,
                    goal_task_id,
                    now_ts(),
                    group_id,
                    request_id,
                    token,
                ),
            ).rowcount
        return call_id if created else None

    def calls(self, group_id: str, request_id: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM bot_group_calls WHERE group_id=?"
        params: list[Any] = [group_id]
        if request_id is not None:
            sql += " AND request_id=?"
            params.append(request_id)
        with self._db.connect() as conn:
            rows = conn.execute(sql + " ORDER BY id", tuple(params)).fetchall()
        return [dict(row) for row in rows]

    def open_calls(self, group_id: str) -> list[dict[str, Any]]:
        """Unsettled hand-offs of the group's turns that are still running."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT c.* FROM bot_group_calls c JOIN bot_group_turns t "
                "ON t.group_id=c.group_id AND t.request_id=c.request_id "
                "WHERE c.group_id=? AND t.finished=0 AND c.status IN (?,?,?) ORDER BY c.id",
                (group_id, *self.OPEN_CALL),
            ).fetchall()
        return [dict(row) for row in rows]

    def move_call(
        self,
        call_id: str,
        status: str,
        *,
        result_message_id: str | None = None,
        only_from: tuple[str, ...] = OPEN_CALL,
    ) -> bool:
        """Change an open call's state; a settled call never changes again."""
        settled = status in {"done", "failed", "stopped"}
        marks = ",".join("?" for _ in only_from)
        with self._db.transaction() as conn:
            return bool(
                conn.execute(
                    "UPDATE bot_group_calls SET status=?,"
                    "result_message_id=COALESCE(?,result_message_id),settled_at=? "
                    f"WHERE call_id=? AND status IN ({marks})",
                    (
                        status,
                        result_message_id,
                        now_ts() if settled else None,
                        call_id,
                        *only_from,
                    ),
                ).rowcount
            )

    def take_hops(self, group_id: str, request_id: str, token: str, wanted: int, limit: int) -> int:
        """Reserve up to ``wanted`` member turns under the turn's limit; returns how many."""
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT hops FROM bot_group_turns WHERE group_id=? AND request_id=? "
                "AND lease_token=? AND finished=0",
                (group_id, request_id, token),
            ).fetchone()
            if row is None:
                return 0
            granted = max(0, min(wanted, limit - int(row["hops"])))
            if granted:
                conn.execute(
                    "UPDATE bot_group_turns SET hops=hops+? WHERE group_id=? AND request_id=? "
                    "AND lease_token=?",
                    (granted, group_id, request_id, token),
                )
        return granted

    def turn_state(self, group_id: str, request_id: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT t.hops,t.paused,t.finished,g.max_hops FROM bot_group_turns t "
                "JOIN bot_groups g ON g.group_id=t.group_id WHERE t.group_id=? AND t.request_id=?",
                (group_id, request_id),
            ).fetchone()
        return dict(row) if row else None

    def pause(self, group_id: str, request_id: str, reason: str) -> bool:
        with self._db.transaction() as conn:
            return bool(
                conn.execute(
                    "UPDATE bot_group_turns SET paused=? WHERE group_id=? AND request_id=? "
                    "AND paused IS NULL",
                    (reason, group_id, request_id),
                ).rowcount
            )

    def stop(self, group_id: str, user_id: int) -> list[str]:
        """Stop running turns and their open hand-offs; returns the turns.

        The owner stops every turn in the group; another member only the turns they started.
        """
        with self._db.transaction() as conn:
            owner = conn.execute(
                "SELECT user_id FROM bot_groups WHERE group_id=?", (group_id,)
            ).fetchone()
            if owner is None:
                return []
            mine = "" if owner["user_id"] == user_id else " AND initiator_user_id=?"
            turns = [
                str(row["request_id"])
                for row in conn.execute(
                    "SELECT request_id FROM bot_group_turns WHERE group_id=? AND finished=0" + mine,
                    (group_id,) if not mine else (group_id, user_id),
                ).fetchall()
            ]
            for request_id in turns:
                conn.execute(
                    "UPDATE bot_group_turns SET paused='stopped' WHERE group_id=? AND request_id=?",
                    (group_id, request_id),
                )
                conn.execute(
                    "UPDATE bot_group_calls SET status='stopped',settled_at=? WHERE group_id=? "
                    "AND request_id=? AND status IN (?,?,?)",
                    (now_ts(), group_id, request_id, *self.OPEN_CALL),
                )
        return turns

    def paused_turn(self, group_id: str, user_id: int) -> dict[str, Any] | None:
        """My latest turn in the group, when its limit or a lack of progress paused it."""
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT t.request_id,t.input_json,t.paused FROM bot_group_turns t "
                "JOIN bot_groups g ON g.group_id=t.group_id WHERE t.group_id=? "
                "AND COALESCE(t.initiator_user_id,g.user_id)=? "
                "AND t.paused IN ('limit','no_progress') AND t.request_id=(SELECT m.request_id "
                "FROM bot_group_messages m WHERE m.group_id=? AND m.role='user' "
                "AND COALESCE(m.sender_user_id,g.user_id)=? ORDER BY m.id DESC LIMIT 1)",
                (group_id, user_id, group_id, user_id),
            ).fetchone()
        return dict(row) if row else None

    def reopen(self, group_id: str, request_id: str) -> bool:
        """Let a paused turn run again with a fresh hop allowance."""
        with self._db.transaction() as conn:
            return bool(
                conn.execute(
                    "UPDATE bot_group_turns SET paused=NULL,hops=0,finished=0,lease_until=0 "
                    "WHERE group_id=? AND request_id=? AND paused IN ('limit','no_progress')",
                    (group_id, request_id),
                ).rowcount
            )

    def event(self, group_id: str, request_id: str, slot: str, text: str) -> None:
        """A system line in the timeline (pause, stop, continue). Idempotent per slot."""
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO bot_group_messages(message_id,group_id,request_id,slot,role,text,"
                "created_at) SELECT ?,group_id,request_id,?,'event',?,? FROM bot_group_turns "
                "WHERE group_id=? AND request_id=? ON CONFLICT(group_id,request_id,slot) DO NOTHING",
                (new_ulid(), slot, text, now_ts(), group_id, request_id),
            )
