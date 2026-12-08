"""Room artifacts and per-member execution state, stored under the group owner.

In cloud mode (``OCTOP_BOT_CLOUD`` + ``OCTOP_FILE_STORE_*``), group uploads and
shared files are stored directly as raw binary objects in Aliyun OSS under
``<prefix>attachments/<uid>/groups/<group_id>/...``, with transparent read
fallback to legacy local disk files.
"""

from __future__ import annotations

import mimetypes
from pathlib import Path, PureWindowsPath
from typing import Any, Literal

from octop_harness.backends.workspace import BackendWorkspace

from octop.infra.backend.resolve_backend import resolve_octop_backend
from octop.infra.cloud.bot_cloud import files as cloud_files
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.users.resource_policy import (
    POLICY_WORKSPACE_ROOT_DIR,
    effective_workspace_root_dir,
)
from octop.infra.utils.ulid import new_ulid
from octop.infra.utils.user_downloads import sanitize_download_filename


def _owner(services: Any, user_id: int, group_id: str) -> int:
    """The group's owner, when ``user_id`` may use the group (owner or active member)."""
    row = services.repos.bot_group_repo.get(group_id, user_id)
    if not row:
        raise OctopError(ErrorCode.TEAM_NOT_FOUND, "unknown bot group")
    return int(row["user_id"])


def room_root(services: Any, user_id: int, group_id: str) -> Path:
    """The group's shared files, kept under its owner for every member."""
    return owner_room_dir(services, _owner(services, user_id, group_id), group_id)


def owner_rooms_dir(services: Any, owner: int) -> Path:
    """The folder holding the local files of every group ``owner`` owns."""
    allowed = effective_workspace_root_dir(
        services.user_policy_repo.get(owner, POLICY_WORKSPACE_ROOT_DIR)
    )
    parent = Path(allowed) if allowed else services.paths.root
    return parent / "bot-groups" / str(owner)


def owner_room_dir(services: Any, owner: int, group_id: str) -> Path:
    """Where ``owner`` keeps the local files of their group ``group_id``."""
    return owner_rooms_dir(services, owner) / group_id


def room_files(root: Path) -> BackendWorkspace:
    spec = {"type": "filesystem", "virtual_mode": True, "root_dir": str(root)}
    return BackendWorkspace(resolve_octop_backend(spec, workspace_dir=root), root)


def artifact_path(root: Path, path: str) -> str:
    """Only expose room content; member checkpoints stay under the system directory."""
    relative = Path(path.replace("\\", "/"))
    if (
        relative.drive
        or relative.is_absolute()
        or any(ord(char) < 32 or ord(char) == 127 for char in path)
        or any(part.startswith(".") or ":" in part for part in relative.parts)
    ):
        raise OctopError(ErrorCode.FORBIDDEN, "invalid artifact path")
    resolved = (root / relative).resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise OctopError(ErrorCode.FORBIDDEN, "invalid artifact path")
    actual = resolved.relative_to(root.resolve())
    if any(part.startswith(".") for part in actual.parts):
        raise OctopError(ErrorCode.FORBIDDEN, "internal room file")
    return actual.as_posix()


def _validate_upload_filename(filename: str) -> None:
    if (
        not filename
        or sanitize_download_filename(filename) != filename
        or filename.endswith(".")
        or PureWindowsPath(filename).is_reserved()
        or len(filename.encode("utf-8")) > 255
    ):
        raise OctopError.localized(ErrorCode.SLASH_BAD_ARGS)


def upload_artifact(root: Path, filename: str, data: bytes) -> dict[str, Any]:
    _validate_upload_filename(filename)
    rel = artifact_path(root, f"inbound/{new_ulid()}/{filename}")
    room_files(root).upload_bytes(rel, data)
    return {"name": filename, "path": rel, "is_dir": False}


def upload_group_artifact(
    services: Any,
    user_id: int,
    group_id: str,
    filename: str,
    data: bytes,
    *,
    content_type: str | None = None,
) -> dict[str, Any]:
    """Upload a group attachment to raw OSS in cloud mode, or local room disk otherwise."""
    root = room_root(services, user_id, group_id)
    owner = _owner(services, user_id, group_id)
    _validate_upload_filename(filename)
    rel = artifact_path(root, f"inbound/{new_ulid()}/{filename}")
    cfg = cloud_files.raw_store_config()
    if cfg is not None:
        key = cloud_files.group_artifact_key(cfg, owner, group_id, rel)
        mime = (content_type or "").split(";", 1)[0].strip().lower() or mimetypes.guess_type(
            filename
        )[0]
        cloud_files.put_raw_object(key, data, mime, config=cfg)
        return {"name": filename, "path": rel, "is_dir": False}
    room_files(root).upload_bytes(rel, data)
    return {"name": filename, "path": rel, "is_dir": False}


def require_artifacts(services: Any, user_id: int, group_id: str, paths: list[str]) -> None:
    root = room_root(services, user_id, group_id)
    owner = _owner(services, user_id, group_id)
    cfg = cloud_files.raw_store_config()
    for path in paths:
        rel = artifact_path(root, path)
        if rel != path:
            raise OctopError.localized(ErrorCode.NOT_FOUND)
        if cfg is not None:
            key = cloud_files.group_artifact_key(cfg, owner, group_id, rel)
            if cloud_files.head_raw_object(key, config=cfg) is not None:
                continue
        if not (root / rel).is_file():
            raise OctopError.localized(ErrorCode.NOT_FOUND)


def list_artifacts(services: Any, user_id: int, group_id: str, path: str) -> list[dict[str, Any]]:
    root = room_root(services, user_id, group_id)
    owner = _owner(services, user_id, group_id)
    rel = artifact_path(root, path)
    cfg = cloud_files.raw_store_config()
    merged: dict[str, dict[str, Any]] = {}
    oss_hit = False
    if cfg is not None:
        base_prefix = cloud_files.group_prefix(cfg, owner, group_id)
        prefix = base_prefix if rel == "." else f"{base_prefix}{rel}/"
        for item in cloud_files.list_raw_prefix(prefix, config=cfg):
            name = str(item.get("name") or "")
            if not name or name.startswith("."):
                continue
            child_rel = name if rel == "." else f"{rel}/{name}"
            try:
                visible = artifact_path(root, child_rel)
            except OctopError:
                continue
            oss_hit = True
            merged[visible] = {
                "name": Path(visible).name,
                "path": visible,
                "is_dir": bool(item.get("is_dir")),
            }

    local_dir = root / rel
    if local_dir.is_dir():
        entries = room_files(root).list_dir(rel) or []
        for item in entries:
            child = str(item.get("path", "")) if isinstance(item, dict) else ""
            if not child:
                continue
            try:
                visible = artifact_path(root, child)
            except OctopError:
                continue
            merged.setdefault(
                visible,
                {"name": Path(visible).name, "path": visible, "is_dir": bool(item.get("is_dir"))},
            )
    elif not oss_hit and rel != ".":
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    return list(merged.values())


def download_artifact(services: Any, user_id: int, group_id: str, path: str) -> tuple[str, bytes]:
    root = room_root(services, user_id, group_id)
    owner = _owner(services, user_id, group_id)
    rel = artifact_path(root, path)
    cfg = cloud_files.raw_store_config()
    if cfg is not None:
        key = cloud_files.group_artifact_key(cfg, owner, group_id, rel)
        raw = cloud_files.get_raw_object(key, config=cfg)
        if raw is not None:
            return Path(rel).name, raw[0]
    if not (root / rel).is_file():
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    data = room_files(root).download_bytes(rel)
    if data is None:
        raise OctopError.localized(ErrorCode.NOT_FOUND)
    return Path(rel).name, data


def sign_group_artifact_url(
    services: Any,
    user_id: int,
    group_id: str,
    path: str,
    *,
    disposition: Literal["inline", "attachment"] = "attachment",
) -> tuple[str, str, int, int] | None:
    """Return ``(signed_url, content_type, size, ttl)`` when the group artifact lives in OSS."""
    root = room_root(services, user_id, group_id)
    owner = _owner(services, user_id, group_id)
    rel = artifact_path(root, path)
    cfg = cloud_files.raw_store_config()
    if cfg is None:
        return None
    key = cloud_files.group_artifact_key(cfg, owner, group_id, rel)
    info = cloud_files.head_raw_object(key, config=cfg)
    if info is None:
        return None
    ttl = (
        cloud_files.MEDIA_URL_TTL_SECONDS
        if disposition == "inline"
        else cloud_files.DOWNLOAD_TTL_SECONDS
    )
    url = cloud_files.sign_object_url(
        key,
        disposition=disposition,
        filename=Path(rel).name,
        content_type=info.content_type,
        ttl=ttl,
        config=cfg,
    )
    return url, info.content_type, info.size, ttl
