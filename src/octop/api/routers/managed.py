"""Create a managed agent bound to one ACP runner."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from octop.api.common.agent import apply_agent_audience
from octop.api.common.bot_cloud import no_cloud_tenant
from octop.api.deps import current_user, get_server
from octop.api.routers.agents import _row_dict
from octop.infra.agents.acp.session_modes import (
    approval_for_session,
    ask_session_mode_id,
    resolve_managed_session_mode,
)
from octop.infra.agents.experts.composer_files import (
    apply_composer_workspace_patch,
    composer_patch_from_payload,
)
from octop.infra.agents.managed import (
    MANAGED_KIND,
    apply_managed_backend,
    managed_template_payload,
    pin_managed_runtime,
    seed_managed_workspace,
)
from octop.infra.agents.managed_project import project_folder_key
from octop.infra.agents.manager import AgentCreateSpec
from octop.infra.agents.workspace.dir import apply_explicit_workspace_dir
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.history.trajectory.settings import apply_enable_trajectory
from octop.infra.users.groups import GroupAccess

# Host-level operator features: not for cloud tenants.
router = APIRouter(dependencies=[Depends(no_cloud_tenant)])


class _LocalizedText(BaseModel):
    zh: str = ""
    en: str = ""


class _QuickPromptBody(BaseModel):
    title: _LocalizedText
    description: _LocalizedText = Field(default_factory=_LocalizedText)
    prompt: _LocalizedText
    color: str = "#e8f4ff"
    icon_name: str | None = None


class _FileOverrideBody(BaseModel):
    name: str
    content: str = ""


class ManagedCreateBody(BaseModel):
    name: str
    runner: str = Field(description="Enabled ACP runner id")
    workspace_dir: str = Field(description="Working directory passed to the ACP session")
    description: str | None = None
    welcome_message: str | None = None
    agent_id: str | None = Field(
        default=None,
        max_length=64,
        description="Optional public id; generated when omitted",
    )
    color: str | None = None
    icon_url: str | None = None
    enable_trajectory: bool = True
    visibility: Literal["owner", "all", "groups"] | None = None
    group_ids: list[str] | None = None
    quick_prompts: list[_QuickPromptBody] | None = None
    file_overrides: list[_FileOverrideBody] | None = None
    skill_package_ids: list[str] | None = None
    knowledge_base_ids: list[str] | None = None
    mcp_servers: list[str] | None = None
    permission_mode: Literal["ask", "yolo"] = "ask"
    session_mode: str | None = Field(
        default=None,
        max_length=64,
        description="Default ACP session mode id, such as plan or bypassPermissions.",
    )


def _prompt_dict(prompt: _QuickPromptBody) -> dict[str, Any]:
    return {
        "title": {"zh": prompt.title.zh, "en": prompt.title.en},
        "description": {"zh": prompt.description.zh, "en": prompt.description.en},
        "prompt": {"zh": prompt.prompt.zh, "en": prompt.prompt.en},
        "color": prompt.color,
        "icon_name": prompt.icon_name,
    }


def _workspace_initializer(body: ManagedCreateBody) -> Any:
    prompts = (
        [_prompt_dict(item) for item in body.quick_prompts]
        if body.quick_prompts is not None
        else None
    )
    overrides = (
        [{"name": item.name, "content": item.content} for item in body.file_overrides]
        if body.file_overrides
        else None
    )

    async def _apply(_row: Any, workspace: Any) -> None:
        agents_md = None
        if overrides:
            for item in overrides:
                if item["name"].strip() == "AGENTS.md":
                    agents_md = item["content"]
        await seed_managed_workspace(workspace, agents_md=agents_md, quick_prompts=prompts)
        extra = [item for item in (overrides or []) if item["name"].strip() != "AGENTS.md"]
        if extra:
            patch = composer_patch_from_payload(
                file_overrides=extra,
                omit_files=None,
                hub_skills=None,
            )
            await apply_composer_workspace_patch(workspace, patch)

    return _apply


def _enabled_runner(server: Any, user_id: int, runner: str) -> None:
    registry = server.app_runtime.agent_registry
    runners = registry.acp_settings.load_runners(user_id)
    spec = runners.get(runner)
    if not isinstance(spec, dict) or not spec.get("enabled"):
        raise OctopError(ErrorCode.NOT_FOUND, f"ACP runner {runner!r} is not enabled", status=404)


@router.get("/managed-agents/template", summary="Default managed workspace files")
async def managed_agent_template(
    _user: Any = Depends(current_user),
) -> dict[str, Any]:
    """Programming welcome cards and ``AGENTS.md`` copied into a new workspace."""
    return managed_template_payload()


class ProjectFolderBody(BaseModel):
    path: str | None = Field(
        max_length=4096,
        description="Absolute path of an existing folder; null returns to the Bot's own folder.",
    )


class ProjectFolder(BaseModel):
    path: str | None = Field(description="The folder the agent works in, or null for its own.")


def _owned_registry(server: Any, user: Any, agent_id: str) -> Any:
    assert server.app_runtime is not None
    registry = server.app_runtime.agent_registry
    row = registry.get_row(agent_id)
    if row is None or row.user_id != user.id or row.kind != MANAGED_KIND:
        raise OctopError(ErrorCode.AGENT_NOT_FOUND, f"managed agent {agent_id!r} not found")
    return registry


@router.get(
    "/managed-agents/{agent_id}/project-folder",
    summary="Folder an external agent works in",
    response_model=ProjectFolder,
)
async def get_project_folder(
    agent_id: str,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> ProjectFolder:
    """Only for the Bot's owner."""
    _owned_registry(server, user, agent_id)
    return ProjectFolder(path=server.services.settings_repo.get(project_folder_key(agent_id)))


@router.put(
    "/managed-agents/{agent_id}/project-folder",
    summary="Choose the folder an external agent works in",
    response_model=ProjectFolder,
)
async def set_project_folder(
    agent_id: str,
    body: ProjectFolderBody,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> ProjectFolder:
    """Octop Bot desktop only, for the Bot's owner. Applies from the owner's next message.

    The Bot's own workspace stays where it is, and permissions do not change.
    """
    registry = _owned_registry(server, user, agent_id)
    return ProjectFolder(path=await registry.set_managed_project_dir(agent_id, body.path))


@router.post("/managed-agents", summary="Create a managed ACP agent")
async def create_managed_agent(
    body: ManagedCreateBody,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Create an agent that forwards each turn to one connected ACP runner.

    The backend is the local filesystem rooted at ``/``. ``workspace_dir`` is
    the working directory for both the agent workspace and the ACP session.
    """
    runner = body.runner.strip()
    _enabled_runner(server, user.id, runner)
    assert server.app_runtime is not None
    registry = server.app_runtime.agent_registry
    package_ids = (
        registry.validate_skill_package_ids(body.skill_package_ids)
        if body.skill_package_ids is not None
        else None
    )
    knowledge_ids = (
        registry.validate_knowledge_base_ids(user.id, body.knowledge_base_ids)
        if body.knowledge_base_ids is not None
        else None
    )
    mcp_servers = (
        registry.validate_mcp_servers(user.id, body.mcp_servers)
        if body.mcp_servers is not None
        else None
    )
    session_mode = resolve_managed_session_mode(explicit=body.session_mode)
    if not session_mode and body.permission_mode != "yolo":
        session_mode = ask_session_mode_id(runner)
    config: dict[str, Any] = {
        "managed_runner": runner,
        "managed_permission_mode": approval_for_session(
            session_mode,
            body.permission_mode,
            runner=runner,
        ),
    }
    if session_mode:
        config["managed_session_mode"] = session_mode
    apply_enable_trajectory(config, body.enable_trajectory)
    apply_managed_backend(config)
    pin_managed_runtime(config)
    apply_explicit_workspace_dir(config, body.workspace_dir)
    if body.visibility is not None:
        GroupAccess(server.services.repos).validate_visibility(body.visibility, body.group_ids)
    spec = AgentCreateSpec(
        name=body.name.strip(),
        agent_id=(body.agent_id or "").strip() or None,
        user_id=user.id,
        description=body.description,
        welcome_message=body.welcome_message,
        color=body.color,
        icon_url=(body.icon_url or "").strip() or None,
        kind=MANAGED_KIND,
        config=config,
        skill_package_ids=package_ids,
        knowledge_base_ids=knowledge_ids,
        mcp_servers=mcp_servers if mcp_servers is not None else [],
    )
    row = await registry.create(
        spec,
        workspace_initializer=_workspace_initializer(body),
    )
    if body.visibility is not None:
        row = await apply_agent_audience(
            server,
            row.agent_id,
            visibility=body.visibility,
            group_ids=body.group_ids,
            shared=body.visibility != "owner",
        )
    return _row_dict(row, viewer_user_id=user.id, viewer=user, server=server)
