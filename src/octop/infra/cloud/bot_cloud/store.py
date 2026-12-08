"""A cloud Bot's workspace backend: the harness ``s3`` backend plus its raw objects.

Generated images and videos and chat attachments are stored as raw objects outside the
workspace prefix (see ``files``), so the plain backend cannot see them and file tools
(``read_file``, ``ls``, ``glob``, ``send_file_to_user``) report them missing. This backend
falls back to those raw objects when reading and lists them beside the workspace files.
Writes still go to the workspace prefix. Chat history links the raw objects themselves, so
deleting or moving one only hides it from this view (``files.hide_raw_object``).
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterator, Mapping
from typing import Any

from botocore.exceptions import ClientError
from deepagents.backends.protocol import FileData, FileInfo, GlobResult
from octop_harness.backends.s3_backend import S3Backend, S3Config
from octop_harness.backends.storage_errors import format_storage_error
from wcmatch import glob as wcglob

from octop.infra.cloud.bot_cloud.files import (
    HIDDEN_SUFFIX,
    RAW_ROUTES_KEY,
    hidden_marker_key,
    visible_raw_keys,
)

_GLOB_FLAGS = wcglob.BRACE | wcglob.GLOBSTAR | wcglob.DOTGLOB


# ``BackendWorkspace`` nests a plain object-store workspace under this folder; a cloud
# computer's store sees the workspace at ``/``.
_NESTED_ROOT_RE = re.compile(r"(/\.octop/workspaces/[^/]+)(/.*)?")


def _split(path: str | None) -> tuple[str, str]:
    """``(workspace root, path inside it)``, both normalized virtual paths."""
    virtual = posixpath.normpath("/" + (path or "").replace("\\", "/").lstrip("/"))
    nested = _NESTED_ROOT_RE.fullmatch(virtual)
    if nested is None:
        return "", virtual
    return nested.group(1), nested.group(2) or "/"


def _not_found(exc: ClientError) -> bool:
    code = str(exc.response.get("Error", {}).get("Code", ""))
    status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return code in {"NoSuchKey", "404", "NotFound"} or status == 404


class RawRoutedS3Backend(S3Backend):
    """``S3Backend`` that also sees the raw objects behind ``routes``.

    ``routes`` maps a workspace folder (``/generated/images/``) to its raw key prefix.
    """

    def __init__(self, config: S3Config, routes: Mapping[str, str]) -> None:
        super().__init__(config)
        self._raw_routes = tuple(routes.items())

    def _raw_key(self, path: str) -> str | None:
        _root, virtual = _split(path)
        if virtual.endswith(HIDDEN_SUFFIX):
            return None
        for folder, prefix in self._raw_routes:
            if virtual.startswith(folder) and len(virtual) > len(folder):
                return prefix + virtual[len(folder) :]
        return None

    def _raw_pages(self, prefix: str, **kwargs: Any) -> Iterator[dict[str, Any]]:
        token: str | None = None
        while True:
            page_kwargs = {"Bucket": self._config.bucket, "Prefix": prefix, **kwargs}
            if token:
                page_kwargs["ContinuationToken"] = token
            resp = self._list_objects_page(**page_kwargs)
            yield resp
            token = resp.get("NextContinuationToken") if resp.get("IsTruncated") else None
            if not token:
                return

    def _raw_has_objects(self, prefix: str) -> bool:
        resp = self._list_objects_page(Bucket=self._config.bucket, Prefix=prefix, MaxKeys=1)
        return bool(resp.get("Contents"))

    def _raw_exists(self, key: str) -> bool:
        resp = self._list_objects_page(Bucket=self._config.bucket, Prefix=key, MaxKeys=1)
        return any(_object_key(obj) == key for obj in resp.get("Contents") or [])

    def _visible_raw(self, key_prefix: str, **kwargs: Any) -> tuple[list[str], list[Any]]:
        """Folders and the objects not hidden from the file view under ``key_prefix``."""
        folders: list[str] = []
        objects: list[Any] = []
        for resp in self._raw_pages(key_prefix, MaxKeys=1000, **kwargs):
            folders.extend(
                str(cp["Prefix"] if isinstance(cp, dict) else cp)
                for cp in resp.get("CommonPrefixes") or []
            )
            objects.extend(resp.get("Contents") or [])
        visible = visible_raw_keys([_object_key(obj) for obj in objects])
        return folders, [obj for obj in objects if _object_key(obj) in visible]

    # -- reads ------------------------------------------------------------------

    def _get_file_data(self, path: str) -> FileData | None:
        found = super()._get_file_data(path)
        if found is not None:
            return found
        key = self._raw_key(path)
        if key is None or self._get_object_bytes(hidden_marker_key(key)) is not None:
            return None
        raw = self._get_object_bytes(key)
        return None if raw is None else self._bytes_to_file_data(raw)

    def _ls_entries(self, path: str) -> list[FileInfo]:
        entries = super()._ls_entries(path)
        root, inner = _split(path)
        folder = inner.rstrip("/") + "/"
        listed = {str(entry.get("path") or "").rstrip("/") for entry in entries}
        for route, prefix in self._raw_routes:
            if folder.startswith(route):
                key_prefix = prefix + folder[len(route) :]
                folders, objects = self._visible_raw(key_prefix, Delimiter="/")
                for key in folders:
                    sub = key[len(prefix) :].rstrip("/")
                    entries.append({"path": root + route + sub, "is_dir": True})
                for obj in objects:
                    key = _object_key(obj)
                    if key == key_prefix or key.endswith("/"):
                        continue
                    info: FileInfo = {
                        "path": root + route + key[len(prefix) :],
                        "is_dir": False,
                    }
                    if isinstance(obj, dict):
                        if (size := obj.get("Size")) is not None:
                            info["size"] = int(size)
                        if last_mod := obj.get("LastModified"):
                            info["modified_at"] = str(last_mod)
                    entries.append(info)
            elif route.startswith(folder):
                # A folder above the route: show its first level once it holds raw objects.
                child = root + folder + route[len(folder) :].split("/", 1)[0]
                if child not in listed and self._raw_has_objects(prefix):
                    entries.append({"path": child, "is_dir": True})
                    listed.add(child)
        return entries

    def glob(self, pattern: str, path: str | None = None) -> GlobResult:
        result = super().glob(pattern, path)
        if result.error:
            return result
        root, inner = _split(path)
        base = (root + inner).rstrip("/") or "/"
        folder = inner.rstrip("/") + "/"
        matches = list(result.matches or [])
        seen = {str(match.get("path") or "") for match in matches}
        try:
            for route, prefix in self._raw_routes:
                if folder.startswith(route):
                    key_prefix = prefix + folder[len(route) :]
                elif route.startswith(folder):
                    key_prefix = prefix
                else:
                    continue
                for obj in self._visible_raw(key_prefix)[1]:
                    key = _object_key(obj)
                    if key.endswith("/"):
                        continue
                    found = root + route + key[len(prefix) :]
                    rel = found[len(base) + 1 :] if found.startswith(base + "/") else found
                    if found not in seen and (
                        wcglob.globmatch(found, pattern, flags=_GLOB_FLAGS)
                        or wcglob.globmatch(rel.lstrip("/"), pattern, flags=_GLOB_FLAGS)
                    ):
                        matches.append({"path": found, "is_dir": False})
                        seen.add(found)
        except self._storage_error_types() as exc:
            return GlobResult(error=f"Error during glob: {format_storage_error(exc)}")
        matches.sort(key=lambda match: str(match.get("path") or ""))
        return GlobResult(matches=matches)

    # -- moves copy the raw object; deletes only hide it -------------------------

    def _copy_object(self, src: str, dest: str) -> None:
        try:
            super()._copy_object(src, dest)
        except ClientError as exc:
            key = self._raw_key(src)
            if key is None or not _not_found(exc):
                raise
            self._client.copy_object(
                Bucket=self._config.bucket,
                Key=self._key(dest),
                CopySource={"Bucket": self._config.bucket, "Key": key},
            )

    def _hide(self, key: str) -> None:
        self._client.put_object(Bucket=self._config.bucket, Key=hidden_marker_key(key), Body=b"")

    def delete_object(self, path: str) -> None:
        super().delete_object(path)
        key = self._raw_key(path)
        if key is not None and self._raw_exists(key):
            self._hide(key)

    def delete_prefix(self, path: str) -> int:
        deleted = super().delete_prefix(path)
        _root, inner = _split(path)
        folder = inner.rstrip("/") + "/"
        for route, prefix in self._raw_routes:
            if folder.startswith(route):
                key_prefix = prefix + folder[len(route) :]
            elif route.startswith(folder):
                key_prefix = prefix
            else:
                continue
            for obj in self._visible_raw(key_prefix)[1]:
                key = _object_key(obj)
                if not key.endswith("/"):
                    self._hide(key)
                    deleted += 1
        return deleted


def _object_key(obj: Any) -> str:
    return str(obj["Key"] if isinstance(obj, dict) else obj)


def backend_from_spec(spec: Mapping[str, Any]) -> RawRoutedS3Backend:
    kwargs = {key: value for key, value in spec.items() if key not in {"type", RAW_ROUTES_KEY}}
    routes = spec.get(RAW_ROUTES_KEY) or {}
    return RawRoutedS3Backend(
        S3Config.from_kwargs(**kwargs), {str(k): str(v) for k, v in routes.items()}
    )
