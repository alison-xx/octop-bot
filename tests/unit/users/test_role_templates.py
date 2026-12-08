"""Role templates by reference: a template edit reaches holders, their own changes stay."""

from __future__ import annotations

from dataclasses import dataclass, field

from octop.infra.users.role_templates import reapply_template, user_managers_after


def test_holder_without_changes_follows_the_template() -> None:
    assert set(reapply_template(["browser"], ["browser", "mobile"], ["browser"])) == {
        "browser",
        "mobile",
    }
    assert reapply_template(["browser", "mobile"], ["browser"], ["browser", "mobile"]) == [
        "browser"
    ]


def test_own_additions_and_removals_survive() -> None:
    old = ["browser", "terminal"]
    new = ["browser", "terminal", "mobile"]
    mine = ["browser", "desktop"]  # added desktop, removed terminal
    assert set(reapply_template(old, new, mine)) == {"browser", "desktop", "mobile"}


def test_retired_umbrella_keys_are_expanded() -> None:
    keys = reapply_template([], ["connectors"], [])
    assert "connectors" not in keys
    assert {"connector_enabled", "connector_builtin", "connector_custom"} <= set(keys)


@dataclass
class _Row:
    role: str
    permissions: list[str] = field(default_factory=list)
    disabled: int = 0


def test_last_user_manager_is_protected() -> None:
    rows = [_Row("ops", ["users"]), _Row("user", ["browser"])]
    assert user_managers_after(rows, "ops", ["users"], ["users", "browser"]) == 1
    assert user_managers_after(rows, "ops", ["users"], ["browser"]) == 0
    assert user_managers_after([*rows, _Row("admin")], "ops", ["users"], ["browser"]) == 1
    assert user_managers_after([_Row("admin", disabled=1)], "x", [], []) == 0
