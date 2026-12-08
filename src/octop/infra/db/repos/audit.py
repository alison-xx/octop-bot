"""Audit log table access."""

from __future__ import annotations

from dataclasses import dataclass

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import DbRow, map_rows, now_ts

ACTOR_SYSTEM = "_system"
ACTOR_ADMIN = "_admin"

# Audit categories (``docs/octop-bot-enterprise.md`` §7.8). Every row gets one when it is
# written, derived from its action name, so callers need not pass it. Migration 038 backfills
# older rows with the same rules (``tests/unit/db/test_audit_categories.py`` keeps them in step).
AUTH = "auth"
MEMBERS = "members"
PERMISSIONS = "permissions"
RESOURCE = "resource"
MODELS = "models"
BOTS = "bots"
KNOWLEDGE = "knowledge"
CONNECTORS = "connectors"
SECURITY = "security"
BOT_ACTION = "bot_action"
SYSTEM = "system"
OTHER = "other"

CATEGORIES: tuple[str, ...] = (
    AUTH,
    MEMBERS,
    PERMISSIONS,
    RESOURCE,
    MODELS,
    BOTS,
    KNOWLEDGE,
    CONNECTORS,
    SECURITY,
    BOT_ACTION,
    SYSTEM,
    OTHER,
)

_EXACT = {
    "user.set_permissions": PERMISSIONS,
    "user.set_role": PERMISSIONS,
    "bot.tool": BOT_ACTION,
}

# First match wins, so a longer prefix goes before a shorter one it starts with.
_PREFIXES: tuple[tuple[str, str], ...] = (
    ("user_role.", PERMISSIONS),
    ("auth.", AUTH),
    ("user.", MEMBERS),
    ("invite.", MEMBERS),
    ("api_token.", MEMBERS),
    ("admin.", MEMBERS),
    ("enterprise.directory.", MEMBERS),
    ("enterprise.", RESOURCE),
    ("provider.", MODELS),
    ("model.", MODELS),
    ("agent.", BOTS),
    ("cron.", BOTS),
    ("expert.", BOTS),
    ("skill_package.", BOTS),
    ("knowledge.", KNOWLEDGE),
    ("connector.", CONNECTORS),
    ("security.", SECURITY),
    ("webauthn.", SECURITY),
    ("captcha.", SECURITY),
    ("sso.", SECURITY),
    ("backup.", SYSTEM),
    ("cloud.", SYSTEM),
    ("ops.", SYSTEM),
    ("computer.", SYSTEM),
)


def category_for(action: str) -> str:
    """The audit category of an action name such as ``auth.login`` or ``user_role.update``."""
    exact = _EXACT.get(action)
    if exact is not None:
        return exact
    for prefix, category in _PREFIXES:
        if action.startswith(prefix):
            return category
    return OTHER


@dataclass(frozen=True)
class AuditRow:
    id: int
    ts: int
    actor: str | None
    action: str
    target: str | None
    payload: str | None
    category: str | None = None
    department_id: str | None = None

    @classmethod
    def from_row(cls, r: DbRow) -> AuditRow:
        return cls(
            id=r["id"],
            ts=r["ts"],
            actor=r["actor"],
            action=r["action"],
            target=r["target"],
            payload=r["payload"],
            category=r["category"],
            department_id=r["department_id"],
        )


class AuditRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def write(
        self,
        *,
        actor: str | None,
        action: str,
        target: str | None = None,
        payload: str | None = None,
        category: str | None = None,
    ) -> None:
        """Append a row. ``category`` defaults to :func:`category_for` of ``action``; the
        actor's main department is recorded as it is now."""
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO audit_log(ts, actor, action, target, payload, category, department_id) "
                "VALUES (?, ?, ?, ?, ?, ?, "
                "(SELECT u.department_id FROM users u WHERE u.username = ?))",
                (
                    now_ts(),
                    actor,
                    action,
                    target,
                    payload or None,
                    category or category_for(action),
                    actor,
                ),
            )

    def system_event(
        self,
        action: str,
        target: str | None = None,
        payload: str | None = None,
    ) -> None:
        """Write an audit event with actor = ``_system``."""
        self.write(actor=ACTOR_SYSTEM, action=action, target=target, payload=payload)

    def admin_event(
        self,
        action: str,
        target: str | None = None,
        payload: str | None = None,
    ) -> None:
        """Write an audit event with actor = ``_admin``."""
        self.write(actor=ACTOR_ADMIN, action=action, target=target, payload=payload)

    def user_event(
        self,
        username: str,
        action: str,
        target: str | None = None,
        payload: str | None = None,
    ) -> None:
        """Write an audit event with actor = username."""
        self.write(actor=username, action=action, target=target, payload=payload)

    def query(
        self,
        *,
        since: int | None = None,
        until: int | None = None,
        actor: str | None = None,
        action: str | None = None,
        categories: list[str] | None = None,
        department_path: str | None = None,
        before_id: int | None = None,
        limit: int = 100,
    ) -> list[AuditRow]:
        """Newest first. ``department_path`` is an ``org_departments.path`` ("/a/b/"): rows of
        that department and every department under it. ``before_id`` pages backwards."""
        conditions: list[str] = []
        params: list[object] = []
        if since is not None:
            conditions.append("a.ts >= ?")
            params.append(since)
        if until is not None:
            conditions.append("a.ts < ?")
            params.append(until)
        if actor is not None:
            conditions.append("a.actor = ?")
            params.append(actor)
        if action is not None:
            conditions.append("a.action = ?")
            params.append(action)
        if categories:
            conditions.append(f"a.category IN ({', '.join('?' for _ in categories)})")
            params.extend(categories)
        if department_path is not None:
            conditions.append(
                "a.department_id IN (SELECT d.department_id FROM org_departments d "
                "WHERE d.path LIKE ? ESCAPE '!')"
            )
            params.append(_like_prefix(department_path))
        if before_id is not None:
            conditions.append("a.id < ?")
            params.append(before_id)
        sql = "SELECT a.* FROM audit_log a"
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        sql += " ORDER BY a.ts DESC, a.id DESC LIMIT ?"
        params.append(limit)
        with self._db.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return map_rows(rows, AuditRow)

    def rename_party(self, name: str, replacement: str) -> int:
        """Replace ``name`` where it is the actor or the target. Returns rows changed."""
        with self._db.transaction() as conn:
            changed = conn.execute(
                "UPDATE audit_log SET actor = ? WHERE actor = ?", (replacement, name)
            ).rowcount
            changed += conn.execute(
                "UPDATE audit_log SET target = ? WHERE target = ?", (replacement, name)
            ).rowcount
        return int(changed or 0)

    def delete_category_before(self, category: str, cutoff_ts: int) -> int:
        """Delete rows of one category older than ``cutoff_ts``. Returns deleted count."""
        with self._db.transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM audit_log WHERE category = ? AND ts < ?", (category, cutoff_ts)
            )
        return int(cursor.rowcount or 0)

    def delete_before(self, cutoff_ts: int) -> int:
        """Delete audit rows older than ``cutoff_ts``. Returns deleted count."""
        with self._db.transaction() as conn:
            cursor = conn.execute("DELETE FROM audit_log WHERE ts < ?", (cutoff_ts,))
        return int(cursor.rowcount or 0)


def _like_prefix(prefix: str) -> str:
    escaped = prefix.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return escaped + "%"
