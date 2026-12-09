"""Company limits on a member's own computer (``docs/octop-bot-enterprise.md`` §7.5).

``exec.local_ceiling`` decides whether a Bot may work on the member's connected desktop at all
(``never``) and ``exec.local_dirs`` which folders the member may hand to it. The desktop asks
the member before every operation, so ``ask`` and ``always`` behave the same today.

The server checks both when the desktop asks to connect, at every model call of a turn (local
tools vanish when the ceiling is ``never``) and again before each operation is sent, so a
policy change reaches connected desktops without a reconnect. The folder is the one the
desktop reports when it connects: a member who rebuilds the app can report another one, which
the per-operation prompt on the desktop still shows them.
"""

from __future__ import annotations

from typing import Any

from octop.infra.enterprise import policies
from octop.infra.enterprise.policies import (
    EXEC_LOCAL_CEILING,
    EXEC_LOCAL_DIRS,
    dir_within,
    local_dir,
)


def local_allowed(repos: Any, user_id: int) -> bool:
    return bool(policies.enforced(repos, user_id, EXEC_LOCAL_CEILING) != "never")


def folder_allowed(folders: list[str] | None, root: str, home: str) -> bool:
    """Whether the desktop folder *root* lies within one of *folders* (``None``: any folder)."""
    if folders is None:
        return True
    try:
        path = local_dir(root) if root else ""
        base = local_dir(home) if home else ""
    except ValueError:
        return False
    if not path or path.startswith("~") or base.startswith("~"):
        return False
    for folder in folders:
        if folder.startswith("~"):
            if not base:
                continue
            folder = base if folder == "~" else base.rstrip("/") + folder[1:]
        if dir_within(path, folder):
            return True
    return False


def refusal(repos: Any, user_id: int, root: str, home: str) -> str | None:
    """Why company policy stops a local operation now, for the model; ``None`` when allowed."""
    if not local_allowed(repos, user_id):
        return (
            "Company policy does not allow operations on this user's computer. Stop the local step."
        )
    if not folder_allowed(policies.enforced(repos, user_id, EXEC_LOCAL_DIRS), root, home):
        return (
            "Company policy no longer allows the folder this desktop connected with. "
            "Ask the user to reconnect with a folder their company allows."
        )
    return None


def assert_may_connect(repos: Any, user_id: int, root: str, home: str) -> None:
    """Refuse to pair a desktop that policy would stop anyway."""
    policies.raise_if_denied(refusal(repos, user_id, root, home) is None)
