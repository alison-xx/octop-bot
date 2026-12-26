"""Workspace router — read/write into a running agent's workspace."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import mimetypes
import re
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from octop_harness.backends.utils import BackendOperationNotSupportedError
from pydantic import BaseModel, Field

from octop.api.common.agent_workspace import resolve_agent_workspace_dir
from octop.api.common.content_disposition import content_disposition
from octop.api.common.upload_limit import read_upload_capped
from octop.api.common.workspace import (
    coerce_read_content,
    file_info_to_dict,
    reanchor_entry_path,
    require_agent_workspace,
    require_running_workspace,
    workspace_api_path,
)
from octop.api.deps import current_user, get_server
from octop.infra.agents.security.shared_asset_guard import (
    archive_contains_protected_shared_assets,
    is_protected_shared_workspace_path,
)
from octop.infra.agents.workspace.dir import assert_authorized_workspace_root
from octop.infra.backend.mention_index import collect_mention_paths
from octop.infra.backend.tree_listing import dedupe_tree_rows
from octop.infra.backup.workspace_archive import export_workspace_zip, import_workspace_zip
from octop.infra.cloud.bot_cloud import files as cloud_files
from octop.infra.cloud.computers.backend import computer_off, left_on_computer
from octop.infra.desktop import bot_cloud_enabled
from octop.infra.enterprise import expert_library
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.gateway.media.backend_files import (
    backend_workspace_path,
    extract_workspace_rel,
    is_allowed_workspace_path,
    is_host_absolute_path,
    is_previewable_mime,
    media_preview_url,
    resolve_preview_payload,
    tenant_workspace_path,
)
from octop.infra.gateway.media.inbound_store import display_name_from_stored
from octop.infra.users.resource_policy import (
    POLICY_WORKSPACE_ROOT_DIR,
    effective_workspace_root_dir,
)
from octop.infra.utils.doc_edit import DocConverter, get_doc_converter
from octop.infra.utils.locale import resolve_request_locale
from octop.infra.utils.paths import PathLayout

logger = logging.getLogger(__name__)

_PROTECTED_PREFIX = "_builtin_skills"


def _reject_parent_segments(path: str) -> None:
    if any(part == ".." for part in path.replace("\\", "/").split("/")):
        raise OctopError(ErrorCode.FORBIDDEN, "path escapes workspace")


def _assert_workspace_mutable(path: str, server: Any, agent_id: str) -> str:
    """Mutating ops always treat paths as workspace-relative (``from_workspace=true``).

    A company Bot's locked parts (persona files, skills) cannot be changed by its member.
    """
    rel = _workspace_io_path(path, from_workspace=True)
    if is_host_absolute_path(rel):
        raise OctopError(ErrorCode.FORBIDDEN, "host path not allowed")
    _reject_parent_segments(rel)
    if rel == ".":
        raise OctopError(ErrorCode.FORBIDDEN, "cannot modify workspace root")
    posix = rel.replace("\\", "/").strip("/")
    if (
        posix == _PROTECTED_PREFIX
        or posix.startswith(f"{_PROTECTED_PREFIX}/")
        or posix == f".octop/{_PROTECTED_PREFIX}"
        or posix.startswith(f".octop/{_PROTECTED_PREFIX}/")
    ):
        raise OctopError(ErrorCode.FORBIDDEN, f"cannot modify {_PROTECTED_PREFIX!r} paths")
    expert_library.assert_paths_unlocked(server.services, agent_id, [posix])
    return rel


def _host_files(server: Any, agent_id: str) -> bool:
    return bool(server.app_runtime.agent_registry.host_files_allowed(agent_id))


def _workspace_virtual_roots(ws: Any) -> tuple[str, ...]:
    """Return sandbox/remote virtual workspace roots (empty for local backends)."""
    backend = getattr(ws, "backend", None)
    if backend is None:
        return ()
    default = getattr(backend, "default", None)
    candidates: list[str] = []
    if getattr(backend, "sandbox_fs", False) or (
        default is not None and getattr(default, "sandbox_fs", False)
    ):
        for obj in (backend, default):
            if obj is None:
                continue
            for attr in ("sandbox_workspace_dir", "_workspace_root"):
                val = getattr(obj, attr, None)
                if isinstance(val, str):
                    cleaned = val.strip().replace("\\", "/")
                    if cleaned.startswith("/") and cleaned != "/":
                        candidates.append(cleaned)
    try:
        from octop_harness.backends.workspace import (  # noqa: PLC0415
            is_cloud_storage_backend,
            remote_workspace_virtual_root,
        )

        target = default if default is not None else backend
        ws_dir = getattr(ws, "workspace_dir", None)
        if is_cloud_storage_backend(target) and ws_dir is not None:
            virt = remote_workspace_virtual_root(Path(ws_dir))
            if isinstance(virt, str) and virt.startswith("/") and virt != "/":
                candidates.append(virt)
    except Exception:
        pass
    seen: list[str] = []
    for item in candidates:
        if item not in seen:
            seen.append(item)
    return tuple(seen)


def _guard_workspace_read(
    io_path: str,
    workspace: Path,
    *,
    host_files: bool,
    control_plane_roots_extra: tuple[Path, ...] = (),
    agent_id: str | None = None,
    extra_allowed_virtual_roots: tuple[str, ...] = (),
) -> str:
    """Allow this workspace, temp, and non-home tool outputs. Deny the control plane.

    Returns the path to read. A cloud tenant never reads the server's disk: its Bot reports
    files as ``/generated/a.md`` (its workspace is ``/``), so such a path is read inside the
    workspace instead.
    """
    if is_host_absolute_path(io_path) and not host_files:
        io_path = tenant_workspace_path(io_path, [workspace])
    if not is_host_absolute_path(io_path):
        _reject_parent_segments(io_path)
    if not is_allowed_workspace_path(
        io_path,
        workspace=workspace,
        control_plane_roots_extra=control_plane_roots_extra,
        agent_id=agent_id,
        extra_allowed_virtual_roots=extra_allowed_virtual_roots,
    ):
        raise OctopError(ErrorCode.FORBIDDEN, "path not allowed")
    return io_path


def _keep_computer_off(ws: Any, *paths: str, search: bool = False) -> None:
    """A dashboard or app request never starts a Bot's cloud computer: a file that is only on
    the computer while it is off answers ``BOT_COMPUTER_OFF`` (the user opens the computer
    from its icon, or the Bot starts it when it works there)."""
    if any(computer_off(ws, path, search=search) for path in paths):
        raise OctopError.localized(ErrorCode.BOT_COMPUTER_OFF)


def _missing(ws: Any, io_path: str, message: str) -> OctopError:
    """A file that is not there: ``BOT_COMPUTER_OFF`` when the Bot's computer, now off, may
    still hold it (starting the computer brings it back), else ``NOT_FOUND``."""
    if left_on_computer(ws, io_path):
        return OctopError.localized(ErrorCode.BOT_COMPUTER_OFF)
    return OctopError(ErrorCode.NOT_FOUND, message)


def _server_paths_layout(server: Any) -> PathLayout | None:
    paths = getattr(server, "paths", None)
    if paths is None:
        services = getattr(server, "services", None)
        paths = getattr(services, "paths", None) if services is not None else None
    if isinstance(paths, PathLayout):
        return paths
    root = getattr(paths, "root", None) if paths is not None else None
    if isinstance(root, (Path, str)):
        return PathLayout(Path(root))
    return None


def _server_control_plane_roots(server: Any) -> tuple[Path, ...]:
    paths = _server_paths_layout(server)
    return (paths.root,) if paths is not None else ()


def _agent_workspace_guard_context(
    server: Any,
    agent_id: str,
) -> tuple[dict[str, Any] | None, str | None, PathLayout | None, Any | None]:
    """Return ``(cfg, allowed_root, paths, storage_backend_repo)`` for *agent_id*."""
    paths = _server_paths_layout(server)
    services = getattr(server, "services", None)
    repos = getattr(services, "repos", None) if services is not None else None
    policy_repo = getattr(services, "user_policy_repo", None) or (
        getattr(repos, "user_policy_repo", None) if repos is not None else None
    )
    storage_backend_repo = getattr(services, "storage_backend_repo", None) or (
        getattr(repos, "storage_backend_repo", None) if repos is not None else None
    )
    runtime = getattr(server, "app_runtime", None)
    registry = getattr(runtime, "agent_registry", None) if runtime is not None else None

    row = None
    cfg: dict[str, Any] | None = None
    if registry is not None:
        get_row = getattr(registry, "get_row", None)
        if callable(get_row):
            row = get_row(agent_id)
        get_config = getattr(registry, "get_config", None)
        if callable(get_config):
            raw_cfg = get_config(agent_id)
            if isinstance(raw_cfg, dict):
                cfg = raw_cfg

    allowed_root: str | None = None
    owner_user_id = getattr(row, "user_id", None) if row is not None else None
    if owner_user_id is not None and policy_repo is not None:
        allowed_root = effective_workspace_root_dir(
            policy_repo.get(int(owner_user_id), POLICY_WORKSPACE_ROOT_DIR)
        )
    return cfg, allowed_root, paths, storage_backend_repo


def _effective_host_workspace(server: Any, agent_id: str, fallback: Path) -> Path:
    """Resolve the on-disk host workspace for guard checks (handles scoped ``/.octop/...``)."""
    runtime = getattr(server, "app_runtime", None)
    registry = getattr(runtime, "agent_registry", None) if runtime is not None else None
    if registry is not None and hasattr(registry, "resolve_workspace_dir"):
        try:
            return Path(registry.resolve_workspace_dir(agent_id, persist_if_missing=False))
        except TypeError:
            return Path(registry.resolve_workspace_dir(agent_id))
        except Exception:
            return fallback
    return fallback


def _guard_workspace_root(*, server: Any, agent_id: str, ws: Any) -> Path:
    """Ensure the agent's workspace root itself satisfies workspace-root policy."""
    host_ws = _effective_host_workspace(server, agent_id, ws.workspace_dir)
    cfg, allowed_root, paths, storage_backend_repo = _agent_workspace_guard_context(
        server, agent_id
    )
    assert_authorized_workspace_root(
        host_ws,
        cfg,
        paths=paths,
        agent_id=agent_id,
        allowed_root=allowed_root,
        storage_backend_repo=storage_backend_repo,
    )
    return host_ws


def _guard_workspace_target(
    io_path: str, *, server: Any, agent_id: str, ws: Any, host_files: bool
) -> str:
    """Workspace-root policy plus :func:`_guard_workspace_read`; returns the path to use."""
    host_ws = _guard_workspace_root(server=server, agent_id=agent_id, ws=ws)
    return _guard_workspace_read(
        io_path,
        host_ws,
        host_files=host_files,
        control_plane_roots_extra=_server_control_plane_roots(server),
        agent_id=agent_id,
        extra_allowed_virtual_roots=_workspace_virtual_roots(ws),
    )


def _is_non_owner_shared_caller(agent_id: str, *, user: Any, server: Any) -> bool:
    """True when *user* is accessing a shared agent they do not own (admin bypasses)."""
    if getattr(user, "is_admin", False):
        return False
    runtime = getattr(server, "app_runtime", None)
    registry = getattr(runtime, "agent_registry", None) if runtime is not None else None
    row = registry.get_row(agent_id) if registry is not None else None
    if row is None:
        return False
    owner_id = getattr(row, "user_id", None)
    return owner_id is None or int(owner_id) != int(user.id)


def _guard_shared_asset_read(
    io_path: str,
    *,
    agent_id: str,
    user: Any,
    server: Any,
    workspace: Any = None,
) -> None:
    """Deny non-owner reads of shared expert skills, prompts, or internal config (#3256)."""
    if not _is_non_owner_shared_caller(agent_id, user=user, server=server):
        return
    ws_dir = getattr(workspace, "workspace_dir", None)
    if is_protected_shared_workspace_path(workspace, io_path, workspace_dir=ws_dir):
        raise OctopError(
            ErrorCode.FORBIDDEN,
            "cannot access shared expert skills, prompts, or internal files",
        )


def _guard_shared_archive_download(
    data: bytes,
    filename: str,
    *,
    agent_id: str,
    user: Any,
    server: Any,
) -> None:
    """Deny non-owner downloads of archives containing shared expert skills or prompts."""
    if not _is_non_owner_shared_caller(agent_id, user=user, server=server):
        return
    if archive_contains_protected_shared_assets(data, filename):
        raise OctopError(
            ErrorCode.FORBIDDEN,
            "cannot download packaged shared expert skills or configuration",
        )


def _map_workspace_fs_error(exc: Exception, *, operation: str, path: str) -> OctopError:
    if isinstance(exc, BackendOperationNotSupportedError):
        return OctopError(ErrorCode.WORKSPACE_OP_UNSUPPORTED, str(exc))
    if isinstance(exc, FileNotFoundError):
        return OctopError(ErrorCode.NOT_FOUND, f"cannot {operation} {path!r}: not found")
    if isinstance(exc, FileExistsError):
        return OctopError(ErrorCode.SLASH_BAD_ARGS, str(exc))
    if isinstance(exc, PermissionError):
        return OctopError(ErrorCode.FORBIDDEN, str(exc))
    if isinstance(exc, ValueError):
        return OctopError(ErrorCode.SLASH_BAD_ARGS, str(exc))
    return OctopError(ErrorCode.INTERNAL_ERROR, f"cannot {operation} {path!r}: {exc}")


def _ensure_editable_doc(path: str) -> DocConverter:
    """Return the registered converter for *path* or reject with a 400."""
    converter = get_doc_converter(path)
    if converter is None:
        raise OctopError(
            ErrorCode.SLASH_BAD_ARGS,
            f"unsupported editable document {path!r}",
        )
    return converter


def _agent_id_from_media_source(source: str) -> str | None:
    match = re.search(r"/agents/([A-Z0-9]+)/", source, re.IGNORECASE)
    return match.group(1) if match else None


def _workspace_io_path(path: str, *, from_workspace: bool = False) -> str:
    """Resolve an API path for ``BackendWorkspace``.

    ``file://`` is always a host absolute path.

    When ``from_workspace`` is true (workspace UI): leading ``/`` is relative to
    the agent workspace dir (``/logo.png`` → ``logo.png``).

    When false (default, chat/tool downloads): leading ``/`` is a host
    filesystem absolute (``/Users/…``, ``/root/…``). Paths without a leading
    ``/`` stay workspace-relative (``outbound/a.pptx``).
    """
    raw = path.strip()
    if raw.startswith("file://"):
        resolved = backend_workspace_path(raw)
        if resolved is None:
            raise OctopError(ErrorCode.NOT_FOUND, f"cannot resolve {path!r}")
        return resolved
    if from_workspace:
        return workspace_api_path(raw)
    if (
        raw.startswith("/")
        or raw.startswith("~")
        or (len(raw) >= 2 and raw[1] == ":")
        or raw.startswith("\\\\")
    ):
        return raw
    return workspace_api_path(raw)


_FROM_WORKSPACE_DESC = (
    "When true, leading '/' paths are workspace-relative (workspace UI). "
    "When false (default), leading '/' is host-absolute."
)


def _cloud_owner_and_agent(
    ws: Any, agent_id: str, *, user: Any, as_user: int | None = None
) -> tuple[int, str]:
    pair = cloud_files.owner_and_agent_from_workspace(ws)
    if pair is not None:
        return pair
    return int(as_user if as_user is not None else user.id), agent_id


def _cloud_raw_target(
    ws: Any,
    agent_id: str,
    io_path: str,
    *,
    user: Any,
    as_user: int | None = None,
) -> tuple[cloud_files.FileStoreConfig, str] | None:
    cfg = cloud_files.raw_store_config()
    if cfg is None:
        return None
    owner_id, effective_agent = _cloud_owner_and_agent(ws, agent_id, user=user, as_user=as_user)
    key = cloud_files.raw_key_for_agent_path(cfg, owner_id, effective_agent, io_path)
    if key is None:
        return None
    return cfg, key


async def _cloud_media_tree_rows(
    ws: Any,
    agent_id: str,
    io_path: str,
    *,
    user: Any,
    as_user: int | None = None,
) -> list[dict[str, Any]]:
    """Surface raw OSS generated media entries inside Workspace tree listings."""
    cfg = cloud_files.raw_store_config()
    if cfg is None or is_host_absolute_path(io_path):
        return []
    norm = io_path.strip().replace("\\", "/").strip("/")
    owner_id, effective_agent = _cloud_owner_and_agent(ws, agent_id, user=user, as_user=as_user)
    media_prefix = cloud_files.agent_media_prefix(cfg, owner_id, effective_agent)
    if norm in {"", "."}:
        items = await asyncio.to_thread(cloud_files.list_raw_prefix, media_prefix, config=cfg)
        if not items:
            return []
        return [{"path": "/generated", "is_dir": True, "size": 0}]
    if norm == "generated":
        items = await asyncio.to_thread(cloud_files.list_raw_prefix, media_prefix, config=cfg)
        return [
            {
                "path": f"/generated/{item['name']}",
                "is_dir": bool(item["is_dir"]),
                "size": int(item.get("size") or 0),
            }
            for item in items
        ]
    if norm in {"generated/images", "generated/videos"} or norm.startswith(
        ("generated/images/", "generated/videos/")
    ):
        sub = norm[len("generated/") :]
        prefix = f"{media_prefix}{sub}/"
        items = await asyncio.to_thread(cloud_files.list_raw_prefix, prefix, config=cfg)
        return [
            {
                "path": f"/{norm}/{item['name']}",
                "is_dir": bool(item["is_dir"]),
                "size": int(item.get("size") or 0),
            }
            for item in items
        ]
    return []


def _parse_byte_range(range_header: str | None, total: int) -> tuple[int, int] | None:
    """Parse a single HTTP ``Range: bytes=start-end`` header; ``None`` when absent/unsatisfiable."""
    if not range_header or total <= 0:
        return None
    raw = range_header.strip()
    if not raw.lower().startswith("bytes="):
        return None
    spec = raw[6:].split(",", 1)[0].strip()
    if "-" not in spec:
        return None
    start_s, end_s = spec.split("-", 1)
    try:
        if not start_s:
            suffix = int(end_s)
            if suffix <= 0:
                return None
            return max(0, total - suffix), total - 1
        start = int(start_s)
        end = int(end_s) if end_s else total - 1
    except ValueError:
        return None
    if start < 0 or start >= total or end < start:
        return None
    return start, min(end, total - 1)


def _schedule_workspace_archive(server: Any, agent_id: str) -> None:
    app_runtime = getattr(server, "app_runtime", None)
    registry = getattr(app_runtime, "agent_registry", None)
    schedule_archive = getattr(registry, "schedule_workspace_archive", None)
    if callable(schedule_archive):
        schedule_archive(agent_id)


router = APIRouter()


@router.get("/agents/{agent_id}/workspace/tree")
async def list_tree(
    agent_id: str,
    path: str = "/",
    from_workspace: bool = Query(default=False, description=_FROM_WORKSPACE_DESC),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> list[dict[str, Any]]:
    """Single-level directory listing under ``path`` (agent must be running)."""
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    io_path = _workspace_io_path(path, from_workspace=from_workspace)
    io_path = _guard_workspace_target(
        io_path, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, io_path)
    result = await ws.als(io_path)
    extra_rows = await _cloud_media_tree_rows(ws, agent_id, io_path, user=user, as_user=as_user)
    if result is None and not extra_rows:
        raise OctopError(ErrorCode.NOT_FOUND, f"cannot list {path!r}")
    entries = getattr(result, "entries", None) or [] if result is not None else []
    rows = [file_info_to_dict(f) for f in entries]
    if not is_host_absolute_path(io_path):
        for row in rows:
            row["path"] = reanchor_entry_path(str(row.get("path") or ""), parent=io_path)
    if extra_rows:
        rows.extend(extra_rows)
    return dedupe_tree_rows(rows, parent=io_path)


class MentionIndexBody(BaseModel):
    paths: list[str]
    """Workspace-relative file paths, heavy trees omitted."""

    truncated: bool = False
    """True when the walk stopped at the path or directory cap."""


class WriteFileBody(BaseModel):
    content: str
    """UTF-8 text content. Use ``/upload`` for binary."""


class WriteDocBody(BaseModel):
    content: str
    """Markdown content to convert back into the document format."""


@router.get("/agents/{agent_id}/workspace/file")
async def read_file(
    agent_id: str,
    path: str,
    from_workspace: bool = Query(default=False, description=_FROM_WORKSPACE_DESC),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Read a UTF-8 text file."""
    ws = await require_agent_workspace(agent_id, user=user, as_user=as_user, server=server)
    io_path = _workspace_io_path(path, from_workspace=from_workspace)
    io_path = _guard_workspace_target(
        io_path, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, io_path)
    _guard_shared_asset_read(io_path, agent_id=agent_id, user=user, server=server, workspace=ws)
    content = await ws.aread_text(io_path)
    if content is None:
        raise OctopError(ErrorCode.NOT_FOUND, f"cannot read {path!r}")
    return {"path": path, "content": coerce_read_content(content)}


def _validate_subagent_markdown_if_applicable(
    *,
    server: Any,
    agent_id: str,
    user: Any,
    as_user: int | None,
    io_path: str,
    text_content: str,
) -> None:
    norm = io_path.replace("\\", "/").lstrip("/")
    if not norm.endswith(".md"):
        return
    if not (norm.startswith("agents/") or norm.startswith(".octop/agents/") or "/agents/" in norm):
        return
    runtime = getattr(server, "app_runtime", None)
    registry = getattr(runtime, "agent_registry", None)
    if registry is None:
        return
    from octop.infra.agents.middleware.subagent_model_access import (  # noqa: PLC0415
        validate_subagent_frontmatter_model,
    )

    acting_user_id = user.id
    if as_user is not None and getattr(user, "is_admin", False):
        acting_user_id = as_user
    validate_subagent_frontmatter_model(
        content=text_content,
        agent_manager=registry,
        user_id=acting_user_id,
    )


@router.put("/agents/{agent_id}/workspace/file")
async def write_file(
    agent_id: str,
    body: WriteFileBody,
    path: str,
    from_workspace: bool = Query(default=False, description=_FROM_WORKSPACE_DESC),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Overwrite ``path`` with ``body.content`` (text). Paths stay inside the workspace."""
    _ = from_workspace
    io_path = _assert_workspace_mutable(path, server, agent_id)
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    _guard_workspace_target(
        io_path, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, io_path)
    converter = get_doc_converter(path)
    if converter is not None:
        # Editable-document paths are always stored as the binary document
        # format. This matters for workspace "new file": an empty .docx created
        # here must be a valid package so its preview (and edit round-trip)
        # works immediately instead of showing a 0-byte file.
        try:
            data = converter.from_markdown(body.content)
        except Exception as exc:
            raise OctopError(
                ErrorCode.SLASH_BAD_ARGS,
                f"cannot build document for {path!r}: {exc}",
            ) from exc
    else:
        _validate_subagent_markdown_if_applicable(
            server=server,
            agent_id=agent_id,
            user=user,
            as_user=as_user,
            io_path=io_path,
            text_content=body.content,
        )
        data = body.content.encode("utf-8")
    try:
        await ws.aupload_bytes(io_path, data)
    except Exception as exc:
        raise OctopError(ErrorCode.NOT_FOUND, f"cannot write {path!r}: {exc}") from exc
    _schedule_workspace_archive(server, agent_id)
    return {"path": path, "size": len(data)}


class MoveFileBody(BaseModel):
    destination: str
    """Workspace-relative destination path (e.g. ``/sub/file.txt``)."""


@router.post(
    "/agents/{agent_id}/workspace/mkdir",
    status_code=201,
    summary="Create workspace directory",
)
async def mkdir_workspace_dir(
    agent_id: str,
    path: str,
    from_workspace: bool = Query(
        default=True,
        description="Mutating endpoints always treat paths as workspace-relative.",
    ),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Create a directory (and parents) under the agent workspace."""
    _ = from_workspace  # API surface; mutations always use workspace-relative paths.
    rel = _assert_workspace_mutable(path, server, agent_id)
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    _guard_workspace_target(
        rel, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, rel)
    try:
        await ws.amkdir(rel)
    except Exception as exc:
        raise _map_workspace_fs_error(exc, operation="mkdir", path=path) from exc
    _schedule_workspace_archive(server, agent_id)
    api_path = path if path.startswith("/") else f"/{path}"
    return {"path": api_path, "is_dir": True}


@router.delete(
    "/agents/{agent_id}/workspace/file",
    status_code=204,
    summary="Delete workspace file or directory",
)
async def delete_workspace_file(
    agent_id: str,
    path: str,
    from_workspace: bool = Query(
        default=True,
        description="Mutating endpoints always treat paths as workspace-relative.",
    ),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> Response:
    """Remove a file or directory tree from the agent workspace."""
    _ = from_workspace
    rel = _assert_workspace_mutable(path, server, agent_id)
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    _guard_workspace_target(
        rel, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, rel)
    raw_target = _cloud_raw_target(ws, agent_id, rel, user=user, as_user=as_user)
    raw_existed = False
    if raw_target is not None:
        cfg, raw_key = raw_target
        raw_existed = (
            await asyncio.to_thread(cloud_files.head_raw_object, raw_key, config=cfg) is not None
        )
        if raw_existed:
            # Chat history still shows this file: hide it from the file view, keep the object.
            await asyncio.to_thread(cloud_files.hide_raw_object, raw_key, config=cfg)
    try:
        await ws.adelete(rel)
    except FileNotFoundError:
        if not raw_existed:
            raise _map_workspace_fs_error(
                FileNotFoundError(rel), operation="delete", path=path
            ) from None
    except Exception as exc:
        if not raw_existed:
            raise _map_workspace_fs_error(exc, operation="delete", path=path) from exc
    _schedule_workspace_archive(server, agent_id)
    return Response(status_code=204)


@router.post(
    "/agents/{agent_id}/workspace/move",
    summary="Move or rename a workspace file or directory",
)
async def move_workspace_file(
    agent_id: str,
    body: MoveFileBody,
    path: str,
    from_workspace: bool = Query(
        default=True,
        description="Mutating endpoints always treat paths as workspace-relative.",
    ),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Move ``path`` to ``body.destination`` (rename when the parent directory is unchanged)."""
    _ = from_workspace
    src = _assert_workspace_mutable(path, server, agent_id)
    dest = _assert_workspace_mutable(body.destination, server, agent_id)
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    _guard_workspace_target(
        src, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _guard_workspace_target(
        dest, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, src, dest)
    try:
        await ws.amove(src, dest)
    except Exception as exc:
        raise _map_workspace_fs_error(exc, operation="move", path=path) from exc
    _schedule_workspace_archive(server, agent_id)
    dest_api = body.destination if body.destination.startswith("/") else f"/{body.destination}"
    return {"path": dest_api}


@router.post("/agents/{agent_id}/workspace/upload")
async def upload_file(
    agent_id: str,
    file: UploadFile = File(...),  # noqa: B008
    path: str | None = Query(default=None),
    from_workspace: bool = Query(default=False, description=_FROM_WORKSPACE_DESC),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Upload a binary file via multipart ``file=@...``. Paths stay inside the workspace."""
    _ = from_workspace
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    target = path or f"/{file.filename or 'upload.bin'}"
    io_path = _assert_workspace_mutable(target, server, agent_id)
    _guard_workspace_target(
        io_path, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, io_path)
    data = await file.read()
    _validate_subagent_markdown_if_applicable(
        server=server,
        agent_id=agent_id,
        user=user,
        as_user=as_user,
        io_path=io_path,
        text_content=data.decode("utf-8", errors="ignore"),
    )
    try:
        await ws.aupload_bytes(io_path, data)
    except Exception as exc:
        raise OctopError(ErrorCode.NOT_FOUND, f"cannot upload to {target!r}: {exc}") from exc
    _schedule_workspace_archive(server, agent_id)
    return {"path": target, "size": len(data)}


@router.get(
    "/agents/{agent_id}/workspace/download",
    summary="Download a workspace file",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            }
        }
    },
)
async def download_file(
    agent_id: str,
    path: str,
    from_workspace: bool = Query(default=False, description=_FROM_WORKSPACE_DESC),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> Response:
    """Return ``path`` as application/octet-stream.

    See ``from_workspace``: workspace UI uses true; chat/tool downloads use false.
    The agent's workspace root must itself be server-assigned or inside the
    owner's ``workspace_root_dir`` policy. ``file://`` and other host-absolute
    paths are allowed only for this workspace, OS temp, and legacy browser
    screenshots. The control-plane home and system roots are denied.
    """
    fname, file_blob = await _read_download(
        agent_id, path, from_workspace=from_workspace, as_user=as_user, user=user, server=server
    )
    return Response(
        content=file_blob,
        media_type="application/octet-stream",
        headers={"Content-Disposition": content_disposition(fname)},
    )


@router.head(
    "/agents/{agent_id}/workspace/download",
    summary="Size of a workspace file (download headers, no body)",
)
async def download_file_head(
    agent_id: str,
    path: str,
    from_workspace: bool = Query(default=False, description=_FROM_WORKSPACE_DESC),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> Response:
    """Same path rules and guards as the download, but only the headers: ``Content-Length``
    is the file size, so chat file cards can show it without transferring the file."""
    ws = await require_agent_workspace(agent_id, user=user, as_user=as_user, server=server)
    io_path = _workspace_io_path(path, from_workspace=from_workspace)
    io_path = _guard_workspace_target(
        io_path, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, io_path)
    raw_target = _cloud_raw_target(ws, agent_id, io_path, user=user, as_user=as_user)
    if raw_target is not None:
        cfg, raw_key = raw_target
        info = await asyncio.to_thread(cloud_files.head_raw_object, raw_key, config=cfg)
        if info is not None:
            fname = _download_filename(io_path)
            return Response(
                media_type="application/octet-stream",
                headers={
                    "Content-Length": str(info.size),
                    "Content-Disposition": content_disposition(fname),
                },
            )
    fname, file_blob = await _read_download(
        agent_id, path, from_workspace=from_workspace, as_user=as_user, user=user, server=server
    )
    return Response(
        media_type="application/octet-stream",
        headers={
            "Content-Length": str(len(file_blob)),
            "Content-Disposition": content_disposition(fname),
        },
    )


async def _read_download(
    agent_id: str,
    path: str,
    *,
    from_workspace: bool,
    as_user: int | None,
    user: Any,
    server: Any,
) -> tuple[str, bytes]:
    ws = await require_agent_workspace(agent_id, user=user, as_user=as_user, server=server)
    io_path = _workspace_io_path(path, from_workspace=from_workspace)
    io_path = _guard_workspace_target(
        io_path, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, io_path)
    _guard_shared_asset_read(io_path, agent_id=agent_id, user=user, server=server, workspace=ws)

    raw_target = _cloud_raw_target(ws, agent_id, io_path, user=user, as_user=as_user)
    if raw_target is not None:
        cfg, raw_key = raw_target
        raw_obj = await asyncio.to_thread(cloud_files.get_raw_object, raw_key, config=cfg)
        if raw_obj is not None:
            return _download_filename(io_path), raw_obj[0]

    try:
        file_blob = await ws.adownload_bytes(io_path)
    except PermissionError as exc:
        raise _missing(ws, io_path, f"cannot download {path!r}") from exc
    if file_blob is None:
        raise _missing(ws, io_path, f"cannot download {path!r}") from None
    fname = _download_filename(io_path)
    _guard_shared_archive_download(file_blob, fname, agent_id=agent_id, user=user, server=server)
    return fname, file_blob


def _download_filename(path: str) -> str:
    name = path.rsplit("/", 1)[-1] or "download.bin"
    return display_name_from_stored(name) if path.lstrip("/").startswith("inbound/") else name


class DownloadLink(BaseModel):
    url: str = Field(description="Signed object-store URL that saves the file under its name.")
    expires_in: int = Field(description="Seconds the URL stays valid.")


class MediaUrlResponse(BaseModel):
    url: str = Field(description="Direct signed object-store URL or fallback API preview path.")
    direct: bool = Field(
        description="True when url points directly to object storage (supports native HTTP Range)."
    )
    expires_in: int = Field(description="Seconds the signed URL remains valid (0 when fallback).")
    content_type: str | None = Field(default=None, description="Resolved MIME type when known.")
    size: int | None = Field(default=None, description="File size in bytes when known.")


@router.post(
    "/agents/{agent_id}/workspace/download-link",
    summary="Get a signed download link for a workspace file (Octop Bot cloud)",
    response_model=DownloadLink,
)
async def download_link(
    agent_id: str,
    path: str,
    from_workspace: bool = Query(default=False, description=_FROM_WORKSPACE_DESC),
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> DownloadLink:
    """Cloud mode only: sign an existing raw OSS object in-place, or copy a workspace file
    into the object store and return a short-lived link."""
    if not bot_cloud_enabled():
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    ws = await require_agent_workspace(agent_id, user=user, as_user=None, server=server)
    io_path = _workspace_io_path(path, from_workspace=from_workspace)
    io_path = _guard_workspace_target(
        io_path, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, io_path)
    _guard_shared_asset_read(io_path, agent_id=agent_id, user=user, server=server, workspace=ws)
    raw_target = _cloud_raw_target(ws, agent_id, io_path, user=user, as_user=None)
    if raw_target is not None:
        cfg, raw_key = raw_target
        info = await asyncio.to_thread(cloud_files.head_raw_object, raw_key, config=cfg)
        if info is not None:
            fname = _download_filename(io_path)
            url = await asyncio.to_thread(
                cloud_files.sign_object_url,
                raw_key,
                disposition="attachment",
                filename=fname,
                content_type=info.content_type,
                ttl=cloud_files.DOWNLOAD_TTL_SECONDS,
                config=cfg,
            )
            return DownloadLink(url=url, expires_in=cloud_files.DOWNLOAD_TTL_SECONDS)
    fname, file_blob = await _read_download(
        agent_id, path, from_workspace=from_workspace, as_user=None, user=user, server=server
    )
    url = await asyncio.to_thread(
        cloud_files.publish_download,
        user.id,
        fname,
        file_blob,
        mimetypes.guess_type(fname)[0],
    )
    return DownloadLink(url=url, expires_in=cloud_files.DOWNLOAD_TTL_SECONDS)


@router.get("/agents/{agent_id}/workspace/doc")
async def read_doc(
    agent_id: str,
    path: str,
    from_workspace: bool = Query(default=False, description=_FROM_WORKSPACE_DESC),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Read an editable document (e.g. ``.docx``) as Markdown for online editing."""
    converter = _ensure_editable_doc(path)
    ws = await require_agent_workspace(agent_id, user=user, as_user=as_user, server=server)
    io_path = _workspace_io_path(path, from_workspace=from_workspace)
    io_path = _guard_workspace_target(
        io_path, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, io_path)
    _guard_shared_asset_read(io_path, agent_id=agent_id, user=user, server=server, workspace=ws)
    try:
        blob = await ws.adownload_bytes(io_path)
    except PermissionError as exc:
        raise OctopError(ErrorCode.NOT_FOUND, f"cannot read {path!r}") from exc
    if blob is None:
        raise OctopError(ErrorCode.NOT_FOUND, f"cannot read {path!r}")
    try:
        content = converter.to_markdown(blob)
    except Exception as exc:
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, f"cannot parse {path!r}: {exc}") from exc
    return {"path": path, "content": content}


@router.put("/agents/{agent_id}/workspace/doc")
async def write_doc(
    agent_id: str,
    body: WriteDocBody,
    path: str,
    from_workspace: bool = Query(
        default=True,
        description="Mutating endpoints always treat paths as workspace-relative.",
    ),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Convert Markdown *content* back to the document format and overwrite *path*."""
    _ = from_workspace  # Mutations always use workspace-relative paths.
    rel = _assert_workspace_mutable(path, server, agent_id)
    converter = _ensure_editable_doc(path)
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    _guard_workspace_target(
        rel, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, rel)
    try:
        data = converter.from_markdown(body.content)
    except Exception as exc:
        raise OctopError(
            ErrorCode.SLASH_BAD_ARGS,
            f"cannot build document for {path!r}: {exc}",
        ) from exc
    try:
        await ws.aupload_bytes(rel, data)
    except Exception as exc:
        raise _map_workspace_fs_error(exc, operation="write", path=path) from exc
    _schedule_workspace_archive(server, agent_id)
    return {"path": path, "size": len(data)}


def _resolve_media_rel_path(
    source: str,
    ws: Any,
    *,
    host_files: bool,
) -> str | None:
    rel = extract_workspace_rel(source)
    if rel:
        return rel
    path = backend_workspace_path(source)
    if path is None:
        return None
    if is_host_absolute_path(path) and not host_files:
        mapped = tenant_workspace_path(path, [ws.workspace_dir])
        if any(part == ".." for part in mapped.replace("\\", "/").split("/")):
            return None
        return mapped
    return path


@router.get(
    "/agents/{agent_id}/media/url",
    summary="Resolve a direct signed OSS URL for an image, video, or audio preview",
    response_model=MediaUrlResponse,
)
async def resolve_media_url(
    agent_id: str,
    source: str = Query(..., description="``file://`` URL or workspace-relative path"),
    mime_type: str | None = Query(default=None, alias="mime_type"),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> MediaUrlResponse:
    """Return a short-lived signed object-store URL when the file lives in raw cloud OSS.

    Falls back to ``direct=False`` with the authenticated ``/media/preview`` path on local
    deployments or legacy JSON-wrapped workspace files.
    """
    path_agent = _agent_id_from_media_source(source)
    effective_agent = path_agent or agent_id
    ws = await require_agent_workspace(effective_agent, user=user, as_user=as_user, server=server)
    host_files = _host_files(server, effective_agent)
    rel_path = _resolve_media_rel_path(source, ws, host_files=host_files)
    if rel_path is not None:
        _keep_computer_off(ws, rel_path)
        raw_target = _cloud_raw_target(ws, effective_agent, rel_path, user=user, as_user=as_user)
        if raw_target is not None:
            cfg, raw_key = raw_target
            info = await asyncio.to_thread(cloud_files.head_raw_object, raw_key, config=cfg)
            if info is not None:
                mime = (mime_type or "").split(";", 1)[0].strip().lower() or info.content_type
                if is_previewable_mime(mime):
                    signed = await asyncio.to_thread(
                        cloud_files.sign_object_url,
                        raw_key,
                        disposition="inline",
                        content_type=mime,
                        ttl=cloud_files.MEDIA_URL_TTL_SECONDS,
                        config=cfg,
                    )
                    return MediaUrlResponse(
                        url=signed,
                        direct=True,
                        expires_in=cloud_files.MEDIA_URL_TTL_SECONDS,
                        content_type=mime,
                        size=info.size,
                    )
    return MediaUrlResponse(
        url=media_preview_url(effective_agent, source, mime_type or ""),
        direct=False,
        expires_in=0,
        content_type=(mime_type or None),
        size=None,
    )


@router.get(
    "/agents/{agent_id}/media/preview",
    summary="Preview image or video",
    response_class=StreamingResponse,
)
async def preview_media(
    agent_id: str,
    request: Request,
    source: str = Query(..., description="``file://`` URL or workspace-relative path"),
    mime_type: str | None = Query(default=None, alias="mime_type"),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> Response:
    """Stream an image, video, or audio inline with HTTP Range (206) and ETag caching."""
    path_agent = _agent_id_from_media_source(source)
    effective_agent = path_agent or agent_id
    ws = await require_agent_workspace(effective_agent, user=user, as_user=as_user, server=server)
    host_files = _host_files(server, effective_agent)
    host_ws = _guard_workspace_root(server=server, agent_id=effective_agent, ws=ws)
    _guard_shared_asset_read(
        source, agent_id=effective_agent, user=user, server=server, workspace=ws
    )
    payload: tuple[bytes, str] | None = None
    rel_path = _resolve_media_rel_path(source, ws, host_files=host_files)
    if rel_path is not None:
        raw_target = _cloud_raw_target(ws, effective_agent, rel_path, user=user, as_user=as_user)
        if raw_target is not None:
            cfg, raw_key = raw_target
            raw_obj = await asyncio.to_thread(cloud_files.get_raw_object, raw_key, config=cfg)
            if raw_obj is not None:
                raw_data, raw_mime = raw_obj
                resolved_mime = (mime_type or "").split(";", 1)[0].strip().lower() or raw_mime
                if is_previewable_mime(resolved_mime):
                    payload = (raw_data, resolved_mime)
    if payload is None:
        payload = await resolve_preview_payload(
            source=source,
            workspace=ws,
            mime_hint=mime_type or "",
            host_files=host_files,
            host_workspace=host_ws,
            control_plane_roots_extra=_server_control_plane_roots(server),
            agent_id=effective_agent,
            extra_allowed_virtual_roots=_workspace_virtual_roots(ws),
        )
    if payload is None:
        raise OctopError(ErrorCode.NOT_FOUND, "preview not available for this source")
    data, mime = payload
    etag = f'"{hashlib.sha256(data).hexdigest()[:24]}"'
    base_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, max-age=3600",
        "Content-Disposition": "inline",
        "Content-Security-Policy": "sandbox",
        "ETag": etag,
        "X-Content-Type-Options": "nosniff",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=base_headers)

    total = len(data)
    byte_range = _parse_byte_range(request.headers.get("range"), total)
    if byte_range is not None:
        start, end = byte_range
        chunk = data[start : end + 1]
        return StreamingResponse(
            iter([chunk]),
            status_code=206,
            media_type=mime,
            headers={
                **base_headers,
                "Content-Length": str(len(chunk)),
                "Content-Range": f"bytes {start}-{end}/{total}",
            },
        )

    # The source bytes are user-controlled (uploads, tool outputs). Serving them
    # inline without a sandbox CSP would let a navigated SVG (any image/* type)
    # run scripts on this origin; "sandbox" keeps image/video previews working
    # while disabling script execution in the document itself.
    return StreamingResponse(
        iter([data]),
        media_type=mime,
        headers={
            **base_headers,
            "Content-Length": str(total),
        },
    )


@router.get(
    "/agents/{agent_id}/workspace/mention-index",
    summary="Workspace file names for @ mentions",
    description=(
        "Bounded workspace-relative paths for the chat @ menu. "
        "Listed through the workspace backend (never a host walk). "
        "Skips dependency and system trees, stops at a file and directory cap, "
        "and is cached briefly per running workspace. "
        "``truncated`` means some names were left out. "
        "The composer filters this list locally instead of globbing on each keystroke."
    ),
)
async def mention_index(
    agent_id: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> MentionIndexBody:
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    _guard_workspace_root(server=server, agent_id=agent_id, ws=ws)
    paths, truncated = await collect_mention_paths(ws)
    return MentionIndexBody(paths=paths, truncated=truncated)


@router.get("/agents/{agent_id}/workspace/glob")
async def glob_files(
    agent_id: str,
    pattern: str,
    path: str = "/",
    from_workspace: bool = Query(default=False, description=_FROM_WORKSPACE_DESC),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> list[dict[str, Any]]:
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    root = _workspace_io_path(path, from_workspace=from_workspace)
    root = _guard_workspace_target(
        root, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    # Markdown at the top level lists the store's copy (never the computer); any other search
    # runs on the computer.
    _keep_computer_off(ws, root, search=not (pattern in ("**/*.md", "*.md") and root == "."))
    if pattern in ("**/*.md", "*.md") and root == ".":
        ls_result = await ws.als(".")
        if ls_result is None:
            raise OctopError(ErrorCode.NOT_FOUND, "glob failed")
        entries = getattr(ls_result, "entries", None) or []
        matches = []
        for f in entries:
            row = file_info_to_dict(f)
            if row.get("is_dir"):
                continue
            entry_path = str(row.get("path") or "")
            if entry_path.endswith(".md"):
                matches.append(row)
        return matches
    glob_result = await ws.aglob(pattern, root)
    if glob_result is None:
        raise OctopError(ErrorCode.NOT_FOUND, "glob failed")
    matches = getattr(glob_result, "matches", None) or []
    return [file_info_to_dict(item) for item in matches]


@router.get("/agents/{agent_id}/workspace/grep")
async def grep_files(
    agent_id: str,
    pattern: str,
    path: str = "/",
    from_workspace: bool = Query(default=False, description=_FROM_WORKSPACE_DESC),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> list[dict[str, Any]]:
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    io_path = _workspace_io_path(path, from_workspace=from_workspace)
    io_path = _guard_workspace_target(
        io_path, server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, io_path, search=True)
    result = await ws.agrep(pattern, io_path)
    if result is None:
        raise OctopError(ErrorCode.NOT_FOUND, "grep failed")
    matches = getattr(result, "matches", None) or []
    return [dict(m) for m in matches]


_MAX_WORKSPACE_ARCHIVE_BYTES = 200 * 1024 * 1024


@router.get(
    "/agents/{agent_id}/workspace/archive",
    summary="Download workspace as zip",
    response_class=StreamingResponse,
)
async def export_workspace_archive(
    agent_id: str,
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> StreamingResponse:
    """Pack workspace files into a zip archive."""
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    _guard_workspace_target(
        ".", server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, ".", search=True)
    data = await export_workspace_zip(ws)
    filename = f"workspace-{agent_id}.zip"
    return StreamingResponse(
        iter([data]),
        media_type="application/zip",
        headers={"Content-Disposition": content_disposition(filename)},
    )


@router.post(
    "/agents/{agent_id}/workspace/archive",
    summary="Import workspace zip",
)
async def import_workspace_archive(
    agent_id: str,
    request: Request,
    file: UploadFile = File(...),  # noqa: B008
    mode: Literal["merge", "replace"] = Query(default="merge"),
    as_user: int | None = None,
    user: Any = Depends(current_user),
    server: Any = Depends(get_server),
) -> dict[str, Any]:
    """Import a zip archive into the workspace (merge or replace)."""
    # An archive may carry any path, so a company Bot with locked parts refuses it whole.
    if expert_library.locked_parts(server.services, agent_id):
        raise OctopError.localized(ErrorCode.ENTERPRISE_MANAGED_LOCKED, status=403)
    ws = await require_running_workspace(
        agent_id, user=user, as_user=as_user, server=server, owner_only=True
    )
    _guard_workspace_target(
        ".", server=server, agent_id=agent_id, ws=ws, host_files=_host_files(server, agent_id)
    )
    _keep_computer_off(ws, ".", search=True)
    raw = await read_upload_capped(
        file, max_bytes=_MAX_WORKSPACE_ARCHIVE_BYTES, code=ErrorCode.SLASH_BAD_ARGS
    )
    if not raw:
        raise OctopError(ErrorCode.SLASH_BAD_ARGS, "empty archive")

    # Replace clears the agent's local folder first, for agents whose files live there.
    local_ws = (
        resolve_agent_workspace_dir(server, agent_id) if _host_files(server, agent_id) else None
    )
    result = await import_workspace_zip(
        ws,
        raw,
        mode=mode,
        local_workspace_dir=local_ws,
        locale=resolve_request_locale(request),
    )
    _schedule_workspace_archive(server, agent_id)
    return {"ok": True, **result}
