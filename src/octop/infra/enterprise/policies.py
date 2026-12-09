"""The company policy engine (``docs/octop-bot-enterprise.md`` §7.6).

An ``org_policies`` row sets one policy key for one scope. For one account the scopes apply
from the widest to the narrowest:

1. the whole company (``org``);
2. each department on the path to the account's main department, root first;
3. the account's enabled user groups (several groups at once: the stricter value wins);
4. the account's role (template id, or the built-in ``user``);
5. the account itself (``user``).

A narrower scope replaces the value above it, with two exceptions. A *ceiling* key (local
execution, quotas, how many Bots) can only be made stricter further down. A ``locked`` row
stops every narrower scope from changing the key. A key no row sets keeps its default.

Policies bind members of an enterprise instance. The operator's ``admin`` accounts and every
account on other editions get each key's *permissive* value: what the server did before
policies existed. A stored value that no longer validates counts as the strictest value, so a
bad row narrows access instead of opening it.

Enforcement lives with each feature and reads :func:`enforced`; clients only use
``/api/enterprise/me`` to hide what the server would refuse anyway.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from octop.infra.desktop import bot_enterprise_enabled
from octop.infra.enterprise.assignments import (
    SUBJECT_DEPARTMENT,
    SUBJECT_GROUP,
    SUBJECT_ORG,
    SUBJECT_ROLE,
    SUBJECT_TYPES,
    SUBJECT_USER,
)
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.audit_categories import SECURITY

if TYPE_CHECKING:
    from octop.infra.db.repos.org_policies import OrgPolicyRow

PolicyType = Literal["bool", "int", "enum", "list"]

MAX_LIST_ITEMS = 50
MAX_ITEM_LENGTH = 512


@dataclass(frozen=True)
class PolicySpec:
    key: str
    type: PolicyType
    default: Any
    """The value for a member when no row sets the key."""
    permissive: Any
    """The value off an enterprise instance and for the operator's admins."""
    ceiling: bool = False
    """Narrower scopes may only make the value stricter."""
    org_only: bool = False
    """Only the whole company sets this key."""
    strict_bool: bool = False
    """For ``bool``: the stricter of the two values."""
    options: tuple[str, ...] = ()
    """For ``enum``: every value, strictest first."""
    minimum: int = 0
    maximum: int = 100_000
    """For ``int``; ``None`` always means no limit."""
    normalize_item: Callable[[str], str] | None = None
    """For ``list``: clean one entry, or raise ``ValueError``."""
    narrower_item: Callable[[str, str], bool] | None = None
    """For ``list``: whether the first entry lies within the second. Default: equal."""


def _norm(spec: PolicySpec, raw: Any) -> Any:
    """The stored form of *raw* for *spec*, or ``ValueError``."""
    if spec.type == "bool":
        if not isinstance(raw, bool):
            raise ValueError("expected true or false")
        return raw
    if spec.type == "int":
        if raw is None:
            return None
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ValueError("expected a whole number or null")
        if not spec.minimum <= raw <= spec.maximum:
            raise ValueError(f"expected {spec.minimum}–{spec.maximum}")
        return raw
    if spec.type == "enum":
        if raw not in spec.options:
            raise ValueError("expected one of " + ", ".join(spec.options))
        return raw
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > MAX_LIST_ITEMS:
        raise ValueError(f"expected a list of at most {MAX_LIST_ITEMS} entries, or null")
    out: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip() or len(item) > MAX_ITEM_LENGTH:
            raise ValueError("expected non-empty text entries")
        value = spec.normalize_item(item.strip()) if spec.normalize_item else item.strip()
        if value not in out:
            out.append(value)
    return out


def strictest(spec: PolicySpec) -> Any:
    if spec.type == "bool":
        return spec.strict_bool
    if spec.type == "int":
        return 0
    if spec.type == "enum":
        return spec.options[0]
    return []


def stricter(spec: PolicySpec, a: Any, b: Any) -> Any:
    """The stricter of two valid values of *spec*."""
    if spec.type == "bool":
        return spec.strict_bool if spec.strict_bool in (a, b) else (not spec.strict_bool)
    if spec.type == "int":
        if a is None:
            return b
        if b is None:
            return a
        return min(a, b)
    if spec.type == "enum":
        return a if spec.options.index(a) <= spec.options.index(b) else b
    if a is None:
        return b
    if b is None:
        return a
    within = spec.narrower_item or (lambda x, y: x == y)
    # Allowed under both lists: each entry of one list that lies within some entry of the other.
    out = [x for x in a if any(within(x, y) for y in b)]
    out += [y for y in b if y not in out and any(within(y, x) for x in a)]
    return out


# ---------------------------------------------------------------- registry

_SPECS: dict[str, PolicySpec] = {}


def register(spec: PolicySpec) -> PolicySpec:
    _SPECS[spec.key] = spec
    return spec


def spec_for(key: str) -> PolicySpec | None:
    return _SPECS.get(key)


def all_specs() -> list[PolicySpec]:
    return list(_SPECS.values())


DATA_WATERMARK = register(
    PolicySpec("data.watermark", "bool", False, False, org_only=True, strict_bool=True)
)
DATA_ACTION_RECORDING = register(
    PolicySpec("data.action_recording", "bool", False, False, org_only=True, strict_bool=True)
)
BOTS_SELF_CREATE = register(PolicySpec("bots.self_create", "bool", True, True, ceiling=True))
BOTS_MAX = register(PolicySpec("bots.max", "int", None, None, ceiling=True, maximum=1000))
PERSONAL_OWN_KEYS = register(
    PolicySpec("personal.own_keys_allowed", "bool", False, True, ceiling=True)
)


def local_dir(raw: str) -> str:
    """An absolute folder (``/…``, ``C:/…``) or one under the user's home (``~/…``)."""
    path = raw.replace("\\", "/")
    while "//" in path:
        path = path.replace("//", "/")
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    drive = len(path) >= 2 and path[1] == ":" and path[0].isalpha()
    if drive:
        path = path[0].upper() + path[1:]
        if len(path) == 2:
            path += "/"
    if not (path.startswith("/") or path == "~" or path.startswith("~/") or drive):
        raise ValueError("expected an absolute folder or one under ~/")
    if drive and path[2:3] != "/":
        raise ValueError("expected an absolute folder or one under ~/")
    if any(part in (".", "..") for part in path.split("/")):
        raise ValueError("folders may not contain . or ..")
    return path


def dir_within(path: str, folder: str) -> bool:
    """Whether *path* is *folder* or lies inside it (both cleaned by ``local_dir``)."""
    if path[1:2] == ":" and folder[1:2] == ":":
        path, folder = path.lower(), folder.lower()
    return path == folder or path.startswith(folder.rstrip("/") + "/")


EXEC_LOCAL_CEILING = register(
    PolicySpec(
        "exec.local_ceiling",
        "enum",
        "ask",
        "always",
        ceiling=True,
        options=("never", "ask", "always"),
    )
)
EXEC_LOCAL_DIRS = register(
    PolicySpec(
        "exec.local_dirs",
        "list",
        None,
        None,
        ceiling=True,
        normalize_item=local_dir,
        narrower_item=dir_within,
    )
)


def _connector_kind(item: str) -> str:
    from octop.infra.connectors.catalog import get_catalog_entry  # noqa: PLC0415
    from octop.infra.connectors.custom_mcp import is_custom_mcp_kind  # noqa: PLC0415

    kind = item.lower()
    if is_custom_mcp_kind(kind) or get_catalog_entry(kind) is None:
        raise ValueError(f"unknown connector {item!r}")
    return kind


# Connectors members connect themselves (``infra/connectors/policy.py``). Company
# connectors (E2d ``org_owned``) are the administrator's choice and are not affected.
CONNECTORS_PERSONAL = register(
    PolicySpec("connectors.personal_oauth", "bool", True, True, ceiling=True)
)
CONNECTORS_ALLOWLIST = register(
    PolicySpec(
        "connectors.allowlist", "list", None, None, ceiling=True, normalize_item=_connector_kind
    )
)
CONNECTORS_CUSTOM_MCP = register(
    PolicySpec("connectors.custom_mcp", "bool", True, True, ceiling=True)
)


COMPUTER_ALLOWED = register(PolicySpec("computer.allowed", "bool", True, True, ceiling=True))
COMPUTER_MAX_SPEC = register(
    PolicySpec(
        "computer.max_spec",
        "enum",
        "standard",
        "pro",
        ceiling=True,
        options=("standard", "pro"),
    )
)
COMPUTER_MAX_RUNNING = register(
    PolicySpec("computer.max_running", "int", 1, None, ceiling=True, minimum=1, maximum=100)
)
COMPUTER_IDLE_PAUSE = register(
    # Minutes; the server pauses an idle computer after 10 anyway, so only shorter counts.
    PolicySpec(
        "computer.idle_pause_minutes", "int", None, None, ceiling=True, minimum=1, maximum=10
    )
)

# ---------------------------------------------------------------- resolution


@dataclass(frozen=True)
class Resolved:
    key: str
    value: Any
    source_type: str | None = None
    """The scope that decided the value; ``None`` for the default."""
    source_id: str | None = None
    locked_by: tuple[str, str] | None = None
    """The locked scope narrower scopes cannot change, if any."""


@dataclass(frozen=True)
class Subject:
    """The scopes that reach one account, widest first."""

    user_id: int
    role: str | None
    departments: tuple[str, ...]
    """Root first, ending with the main department."""
    groups: frozenset[str]


def subject_for(repos: Any, user_id: int) -> Subject:
    from octop.infra.enterprise.assignments import viewer_for  # noqa: PLC0415

    viewer = viewer_for(repos, user_id)
    path: tuple[str, ...] = ()
    if viewer.department_id:
        row = repos.org_department_repo.get(viewer.department_id)
        if row is not None:
            path = tuple(row.ancestors_and_self())
    return Subject(user_id, viewer.role, path, viewer.group_ids)


def _levels(subject: Subject) -> list[tuple[str, list[str]]]:
    levels: list[tuple[str, list[str]]] = [(SUBJECT_ORG, [""])]
    levels += [(SUBJECT_DEPARTMENT, [dept]) for dept in subject.departments]
    if subject.groups:
        levels.append((SUBJECT_GROUP, sorted(subject.groups)))
    if subject.role:
        levels.append((SUBJECT_ROLE, [subject.role]))
    levels.append((SUBJECT_USER, [str(subject.user_id)]))
    return levels


def _valid(spec: PolicySpec, row: OrgPolicyRow) -> Any:
    try:
        return _norm(spec, row.value)
    except ValueError:
        return strictest(spec)


def resolve(spec: PolicySpec, rows: Sequence[OrgPolicyRow], subject: Subject) -> Resolved:
    """One key for one account, from that key's rows."""
    index: dict[tuple[str, str], OrgPolicyRow] = {(r.scope_type, r.scope_id): r for r in rows}
    value: Any = None
    have = False
    source: tuple[str, str] | None = None
    locked_by: tuple[str, str] | None = None
    for scope_type, scope_ids in _levels(subject):
        if spec.org_only and scope_type != SUBJECT_ORG:
            break
        hits = [index[(scope_type, sid)] for sid in scope_ids if (scope_type, sid) in index]
        if not hits:
            continue
        if locked_by is not None:
            break
        level_value = _valid(spec, hits[0])
        winner = hits[0]
        for row in hits[1:]:
            candidate = _valid(spec, row)
            merged = stricter(spec, level_value, candidate)
            if merged != level_value:
                winner = row
            level_value = merged
        new = level_value if not have or not spec.ceiling else stricter(spec, value, level_value)
        if not have or new != value:
            source = (winner.scope_type, winner.scope_id)
        value, have = new, True
        locked = next((row for row in hits if row.locked), None)
        if locked is not None:
            locked_by = (locked.scope_type, locked.scope_id)
    if not have:
        return Resolved(spec.key, spec.default)
    return Resolved(
        spec.key,
        value,
        source[0] if source else None,
        source[1] if source else None,
        locked_by,
    )


def effective(repos: Any, user_id: int) -> dict[str, Resolved]:
    """Every registered key for one member of the company, as policies set it."""
    subject = subject_for(repos, user_id)
    by_key: dict[str, list[OrgPolicyRow]] = {}
    for row in repos.org_policy_repo.list_all():
        by_key.setdefault(row.key, []).append(row)
    return {spec.key: resolve(spec, by_key.get(spec.key, []), subject) for spec in all_specs()}


def applies(repos: Any, user_id: int) -> bool:
    """Whether policies bind this account: a non-admin account on an enterprise instance."""
    if not bot_enterprise_enabled():
        return False
    row = repos.user_repo.get(user_id)
    return row is None or getattr(row, "role", None) != "admin"


def enforced(repos: Any, user_id: int | None, spec: PolicySpec) -> Any:
    """The value a feature enforces for this account.

    Off an enterprise instance, for the operator's admins and for work with no account, the
    key's permissive value. A read that fails returns the strictest value."""
    if user_id is None or not bot_enterprise_enabled():
        return spec.permissive
    try:
        if not applies(repos, user_id):
            return spec.permissive
        subject = subject_for(repos, user_id)
        return resolve(spec, repos.org_policy_repo.for_key(spec.key), subject).value
    except Exception:  # noqa: BLE001 - narrowing is the safe answer to any failure
        return strictest(spec)


def company_value(repos: Any, spec: PolicySpec) -> Any:
    """An ``org_only`` key's value for the whole company (default when unset)."""
    if not bot_enterprise_enabled():
        return spec.permissive
    for row in repos.org_policy_repo.for_key(spec.key):
        if row.scope_type == SUBJECT_ORG:
            return _valid(spec, row)
    return spec.default


def member_values(repos: Any, user_id: int) -> dict[str, Any]:
    """``{key: value}`` the member's clients use to hide what the server refuses."""
    if not applies(repos, user_id):
        return {spec.key: spec.permissive for spec in all_specs()}
    return {key: item.value for key, item in effective(repos, user_id).items()}


# ---------------------------------------------------------------- editing


@dataclass(frozen=True)
class Entry:
    key: str
    value: Any
    locked: bool = False


def _bad(message: str) -> OctopError:
    return OctopError(ErrorCode.SLASH_BAD_ARGS, message, status=400)


def check_scope(repos: Any, scope_type: str, scope_id: str) -> str:
    """The cleaned scope id; the scope must exist."""
    from octop.infra.db.repos.user_roles import UserRoleRepo  # noqa: PLC0415

    if scope_type not in SUBJECT_TYPES:
        raise _bad(f"unknown scope type: {scope_type}")
    scope_id = scope_id.strip()
    if scope_type == SUBJECT_ORG:
        return ""
    if scope_type == SUBJECT_DEPARTMENT:
        exists = repos.org_department_repo.get(scope_id) is not None
    elif scope_type == SUBJECT_GROUP:
        exists = repos.user_group_repo.get(scope_id) is not None
    elif scope_type == SUBJECT_ROLE:
        roles = {"user"} | {row.user_role_id for row in UserRoleRepo(repos.db).list_all()}
        exists = scope_id in roles
    else:
        exists = scope_id.isdigit() and repos.user_repo.get(int(scope_id)) is not None
    if not exists:
        raise _bad(f"{scope_type} not found: {scope_id}")
    return scope_id


def check_entries(scope_type: str, entries: Sequence[Entry]) -> list[Entry]:
    seen: set[str] = set()
    out: list[Entry] = []
    for entry in entries:
        spec = spec_for(entry.key)
        if spec is None:
            raise _bad(f"unknown policy: {entry.key}")
        if entry.key in seen:
            raise _bad(f"duplicate policy: {entry.key}")
        seen.add(entry.key)
        if spec.org_only and scope_type != SUBJECT_ORG:
            raise _bad(f"{entry.key} is set for the whole company only")
        try:
            value = _norm(spec, entry.value)
        except ValueError as exc:
            raise _bad(f"{entry.key}: {exc}") from exc
        out.append(Entry(entry.key, value, bool(entry.locked)))
    return out


def save_scope(
    repos: Any,
    scope_type: str,
    scope_id: str,
    entries: Sequence[Entry],
    *,
    by: int,
    actor: str,
) -> list[Entry]:
    """Replace one scope's policies and audit the change."""
    scope_id = check_scope(repos, scope_type, scope_id)
    cleaned = check_entries(scope_type, entries)
    repos.org_policy_repo.replace_scope(
        scope_type, scope_id, [(e.key, e.value, e.locked) for e in cleaned], updated_by=by
    )
    repos.audit_repo.write(
        actor=actor,
        action="enterprise.policies.update",
        target=f"{scope_type}:{scope_id}" if scope_id else scope_type,
        payload=json.dumps(
            {e.key: {"value": e.value, "locked": e.locked} for e in cleaned},
            ensure_ascii=False,
            sort_keys=True,
        ),
        category=SECURITY,
    )
    return cleaned


def set_company_value(repos: Any, spec: PolicySpec, value: Any, *, by: int | None) -> None:
    """Upsert one org-scope value, keeping its lock (for the legacy settings switches)."""
    current = next(
        (r for r in repos.org_policy_repo.for_key(spec.key) if r.scope_type == SUBJECT_ORG),
        None,
    )
    repos.org_policy_repo.set_value(
        SUBJECT_ORG,
        "",
        spec.key,
        _norm(spec, value),
        locked=bool(current and current.locked),
        updated_by=by,
    )


def catalog() -> list[dict[str, Any]]:
    """What the console needs to render an editor for every key."""
    return [
        {
            "key": spec.key,
            "type": spec.type,
            "default": spec.default,
            "ceiling": spec.ceiling,
            "org_only": spec.org_only,
            "options": list(spec.options),
            "minimum": spec.minimum if spec.type == "int" else None,
            "maximum": spec.maximum if spec.type == "int" else None,
        }
        for spec in all_specs()
    ]


def entries_of(rows: Sequence[OrgPolicyRow]) -> list[Entry]:
    return [Entry(r.key, r.value, r.locked) for r in rows if spec_for(r.key) is not None]


def raise_if_denied(allowed: bool) -> None:
    if not allowed:
        raise OctopError.localized(ErrorCode.ENTERPRISE_POLICY_DENIED, status=403)


# ---------------------------------------------------------------- Bot creation

_company_action: ContextVar[bool] = ContextVar("octop_company_action", default=False)


@contextmanager
def company_action() -> Iterator[None]:
    """Work the company or the server does for a member (the first Bot, company Bots), which
    member-facing limits such as ``bots.self_create`` do not stop."""
    token = _company_action.set(True)
    try:
        yield
    finally:
        _company_action.reset(token)


def _own_bots(repos: Any, user_id: int) -> int:
    """The member's own Bots: not the Chief the server makes, not Bots the company installed."""
    chief = repos.settings_repo.get(f"octop_bot:chief:{user_id}")
    return sum(
        1
        for row in repos.agent_repo.list_by_user(user_id)
        if row.kind == "expert"
        and row.agent_id != chief
        and repos.org_install_repo.for_agent(row.agent_id) is None
    )


def assert_may_create_bot(repos: Any, user_id: int) -> None:
    """``bots.self_create`` and ``bots.max`` for a Bot the member makes."""
    if _company_action.get():
        return
    raise_if_denied(bool(enforced(repos, user_id, BOTS_SELF_CREATE)))
    limit = enforced(repos, user_id, BOTS_MAX)
    if limit is None:
        return
    owned = _own_bots(repos, user_id)
    if owned >= int(limit):
        raise OctopError(
            ErrorCode.AGENT_QUOTA_EXCEEDED,
            "agent quota exceeded",
            details={"used": owned, "quota": int(limit)},
        )
