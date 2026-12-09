"""Company policies on the connectors members connect themselves (E2d).

Three keys of the policy engine (``infra/enterprise/policies.py``) decide which of a member's
own connectors work: ``connectors.personal_oauth`` (any at all), ``connectors.allowlist``
(which catalog connectors) and ``connectors.custom_mcp`` (custom MCP servers). A connector a
colleague shares must pass the policies of both the colleague and the member using it.
Company connectors (``org_owned``) are the administrator's choice and always pass.

Adding a connector the policies refuse returns ``ENTERPRISE_POLICY_DENIED``. One that was
added before the policy changed stays in the member's list, marked, and is left out of every
turn: :class:`ConnectorPolicy` is installed on the connector repository at boot, so
``ConnectorRepo.list_visible`` drops it wherever turns assemble their connectors. A policy read
that fails counts as the strictest value (``policies.enforced``).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from octop.infra.connectors.custom_mcp import is_custom_mcp_kind
from octop.infra.desktop import bot_enterprise_enabled

logger = logging.getLogger(__name__)


class ConnectorPolicy:
    def __init__(self, repos: Any) -> None:
        self._repos = repos

    def _custom_mcp(self, user_id: int) -> bool:
        from octop.infra.enterprise import policies  # noqa: PLC0415

        return bool(policies.enforced(self._repos, user_id, policies.CONNECTORS_CUSTOM_MCP))

    def _kind_allowed(self, user_id: int, kind: str) -> bool:
        from octop.infra.enterprise import policies  # noqa: PLC0415

        if is_custom_mcp_kind(kind):
            return self._custom_mcp(user_id)
        if not policies.enforced(self._repos, user_id, policies.CONNECTORS_PERSONAL):
            return False
        kinds = policies.enforced(self._repos, user_id, policies.CONNECTORS_ALLOWLIST)
        return kinds is None or kind in kinds

    def allows_kind(self, user_id: int, kind: str) -> bool:
        """Whether this member may connect a connector of *kind* themselves."""
        if not bot_enterprise_enabled():
            return True
        return self._kind_allowed(user_id, kind)

    def custom_mcp_allowed(self, user_id: int, owner_id: int | None = None) -> bool:
        """Whether *user_id* may use custom MCP servers (and *owner_id*'s shared ones)."""
        if not bot_enterprise_enabled():
            return True
        if not self._custom_mcp(user_id):
            return False
        return owner_id is None or owner_id == user_id or self._custom_mcp(owner_id)

    def blocked(self, user_id: int, rows: Sequence[Any]) -> set[str]:
        """Instance ids among *rows* that policies keep away from *user_id*."""
        if not bot_enterprise_enabled():
            return set()
        memo: dict[tuple[int, str], bool] = {}

        def ok(uid: int, kind: str) -> bool:
            if (uid, kind) not in memo:
                memo[(uid, kind)] = self._kind_allowed(uid, kind)
            return memo[(uid, kind)]

        out: set[str] = set()
        for row in rows:
            if getattr(row, "org_owned", 0):
                continue
            try:
                usable = ok(user_id, row.kind) and (
                    row.user_id == user_id or ok(row.user_id, row.kind)
                )
            except Exception:  # noqa: BLE001 - narrowing is the safe answer to any failure
                logger.exception("connector policy check failed for %s", row.instance_id)
                usable = False
            if not usable:
                out.add(row.instance_id)
        return out

    def filter(self, user_id: int, rows: list[Any]) -> list[Any]:
        blocked = self.blocked(user_id, rows)
        return [row for row in rows if row.instance_id not in blocked] if blocked else rows

    def check_add(self, user_id: int, kind: str) -> None:
        from octop.infra.enterprise import policies  # noqa: PLC0415

        policies.raise_if_denied(self.allows_kind(user_id, kind))
