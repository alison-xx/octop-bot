"""The host folder a desktop owner lets an external agent's Bot work in.

The Bot keeps its own workspace. The chosen folder is only where the agent
process runs, so deleting the Bot or clearing the choice leaves it untouched.
The choice is a setting rather than part of the agent config, which clients,
reloads, copies and exports all rewrite.
"""

from __future__ import annotations

import os
from typing import Any

from octop.infra.agents.managed import is_managed_agent
from octop.infra.desktop import bot_cloud_enabled, bot_desktop_enabled
from octop.infra.errors import ErrorCode, OctopError


def project_folder_key(agent_id: str) -> str:
    return f"managed_project_dir:{agent_id}"


def project_folder_available() -> bool:
    """Only the Octop Bot desktop app's own service runs agents on its owner's computer."""
    return bot_desktop_enabled() and not bot_cloud_enabled()


def checked_project_dir(raw: str, *, repos: Any, paths: Any, row: Any) -> str:
    """*raw* as a real path, or an error when this Bot may not work there."""
    from octop.infra.agents.bot_privacy import assert_new_workspace_available
    from octop.infra.agents.workspace.dir import assert_safe_workspace_dir
    from octop.infra.users.resource_policy import (
        POLICY_WORKSPACE_ROOT_DIR,
        effective_workspace_root_dir,
    )
    from octop.infra.utils.host_dirs import assert_safe_host_path, host_home_dir

    try:
        if not os.path.isabs(raw):
            raise ValueError("path must be absolute")
        folder = assert_safe_host_path(
            raw,
            restrict_to_root=effective_workspace_root_dir(
                repos.user_policy_repo.get(row.user_id, POLICY_WORKSPACE_ROOT_DIR)
            ),
        )
        if not folder.is_dir():
            raise ValueError("not a folder")
        home = host_home_dir()
        if home.is_relative_to(folder):
            raise ValueError("the home folder is too broad")
        if folder.is_relative_to(home) and folder.relative_to(home).parts[0].startswith("."):
            raise ValueError("hidden folders hold keys and settings")
        assert_safe_workspace_dir(str(folder), paths=paths, agent_id=row.agent_id)
        assert_new_workspace_available(repos.settings_repo, row.agent_id, folder)
    except (OSError, ValueError, OctopError) as exc:
        raise OctopError(
            ErrorCode.ACP_PROJECT_FOLDER_UNAVAILABLE, str(exc), details={"path": raw}
        ) from exc
    return str(folder)


def turn_project_dir(
    row: Any, chosen: str | None, thread: Any, request: dict[str, Any]
) -> str | None:
    """The folder this turn runs in, or ``None`` for the Bot's own workspace.

    Only the owner's direct chats in the app use it. Rooms, teams, messaging
    channels and other people's chats never do.
    """
    from octop.infra.agents.teams.file_target import DIR_KEY
    from octop.infra.gateway.threads import ThreadRegistry

    configurable = request.get("configurable")
    if (
        not chosen
        or not project_folder_available()
        or not is_managed_agent(row)
        or thread is None
        or thread.user_id != row.user_id
        or thread.channel_type != ThreadRegistry.CHANNEL_DASHBOARD
        or (isinstance(configurable, dict) and configurable.get(DIR_KEY))
    ):
        return None
    return chosen


def note_project_dir(request: dict[str, Any], folder: str) -> None:
    """Tell the agent where it is. The file tool resolves relative paths elsewhere."""
    configurable = request.setdefault("configurable", {})
    zh = str(configurable.get("locale") or "en").lower().startswith("zh")
    note = (
        f"当前目录是用户选择的项目文件夹 {folder}。调用 send_file_to_user 时传绝对路径。"
        if zh
        else f"The current directory is the project folder the user picked: {folder}. "
        "Pass absolute paths to send_file_to_user."
    )
    previous = configurable.get("acp_prompt_note")
    configurable["acp_prompt_note"] = f"{previous}\n{note}" if previous else note
