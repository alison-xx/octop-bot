"""Audit categories (``docs/octop-bot-enterprise.md`` §7.8).

Every ``audit_log`` row gets one when it is written, derived from its action name, so callers
need not pass it. Migration 039 backfills older rows with the same rules
(``tests/unit/enterprise/test_audit.py`` keeps the SQL and this module in step).
"""

from __future__ import annotations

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
