"""Built-in enterprise role templates (``docs/octop-bot-enterprise.md`` §5.2).

「企业所有者」 and 「企业管理员」 are ordinary role templates, never Octop ``admin``: on a
Lynxce-hosted instance ``admin`` would bypass every tenant check (host files, terminal,
browser, custom MCP). They carry the ``org.*`` keys plus the management keys the enterprise
console needs, and they are seeded only on an enterprise instance.
"""

from __future__ import annotations

import logging

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos.user_roles import ORG_ADMIN_ROLE_ID, ORG_OWNER_ROLE_ID, UserRoleRepo
from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.users.permissions import BASELINE_PERMISSIONS, ORG_PERMISSION_KEYS

logger = logging.getLogger(__name__)

_MANAGE = frozenset(
    {
        "users",
        "user_groups",
        "providers",
        "model_generation",
        "model_decision",
        "search",
        "knowledge_settings",
        "admin_console",
    }
)
ORG_ADMIN_PERMISSIONS = frozenset(BASELINE_PERMISSIONS | ORG_PERMISSION_KEYS | _MANAGE)
# Only the owner edits role templates, so an admin cannot widen the admin template.
ORG_OWNER_PERMISSIONS = frozenset(ORG_ADMIN_PERMISSIONS | {"user_roles"})

_TEMPLATES = (
    (ORG_OWNER_ROLE_ID, "企业所有者", ORG_OWNER_PERMISSIONS),
    (ORG_ADMIN_ROLE_ID, "企业管理员", ORG_ADMIN_PERMISSIONS),
)


def seed_enterprise_roles(db: DatabasePool) -> list[str]:
    """Create the missing enterprise templates on an enterprise instance. Returns new ids.

    Existing templates are left as the company edited them.
    """
    if not bot_enterprise_enabled():
        return []
    repo = UserRoleRepo(db)
    created: list[str] = []
    for role_id, name, permissions in _TEMPLATES:
        if repo.get(role_id) is not None:
            continue
        try:
            repo.create(
                user_role_id=role_id,
                user_role_name=name,
                permissions=sorted(permissions),
                policies=[],
            )
        except ValueError:
            # A custom template already uses this name; keep it and skip ours.
            logger.warning("enterprise role %s not seeded: name %s is taken", role_id, name)
            continue
        created.append(role_id)
    return created


def may_manage_account(actor_role: str, target_role: str) -> bool:
    """Whether an account manager holding *actor_role* may change an account with *target_role*.

    Holding ``users`` is not enough on its own: only an administrator changes an administrator
    account, and only an administrator or the enterprise owner changes or grants the owner.
    """
    if actor_role == "admin":
        return True
    if target_role == "admin":
        return False
    if target_role == ORG_OWNER_ROLE_ID:
        return actor_role == ORG_OWNER_ROLE_ID
    return True
