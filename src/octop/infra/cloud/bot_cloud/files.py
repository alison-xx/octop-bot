"""The object store behind Octop Bot cloud mode (any S3-compatible service: Aliyun OSS, Tencent COS, MinIO).

Layout under ``<prefix>`` (e.g. ``octop-bot/``):

- ``users/<uid>/agents/<agent_id>/...`` — harness ``s3`` workspace backend (JSON-wrapped files for
  text, code, memory, skills, and legacy artifacts).
- ``media/<uid>/agents/<agent_id>/<images|videos>/<file>`` — raw binary generated images/videos
  with native ``Content-Type`` and ``Cache-Control`` for direct presigned playback (HTTP 206 Range).
- ``attachments/<uid>/agents/<agent_id>/<inbound|outbound>/<file>`` — raw binary chat attachments.
- ``attachments/<uid>/groups/<group_id>/<rel_path>`` — raw binary Bot group uploads and deliverables.
- ``downloads/<uid>/<ulid>/<name>`` — fallback temporary copies for non-media workspace files
  (expire via bucket lifecycle rule after 1–2 days).

Credentials come from the environment only; they never reach the database or an agent's config.
"""

from __future__ import annotations

import hashlib
import logging
import mimetypes
import os
import posixpath
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal
from urllib.parse import quote, unquote, urlparse

from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.ulid import new_ulid

logger = logging.getLogger(__name__)

BACKEND_TYPE = "bot_cloud"
DOWNLOAD_TTL_SECONDS = 600
MEDIA_URL_TTL_SECONDS = 900
REFERENCE_URL_TTL_SECONDS = 900
IMMUTABLE_CACHE_CONTROL = "private, max-age=31536000, immutable"

_SAFE_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
_CLIENT_CACHE_LOCK = threading.Lock()
_CLIENT_CACHE: dict[tuple[str, ...], Any] = {}


def _normalize_endpoint(raw: str) -> str | None:
    text = raw.strip()
    if not text:
        return None
    if "://" not in text:
        text = f"https://{text}"
    return text.rstrip("/")


@dataclass(frozen=True)
class FileStoreConfig:
    bucket: str
    access_key_id: str
    secret_access_key: str
    endpoint_url: str | None
    region: str | None
    addressing: Literal["virtual", "path"]
    prefix: str
    internal_endpoint_url: str | None = None
    public_endpoint_url: str | None = None

    @property
    def server_endpoint_url(self) -> str | None:
        """Endpoint for server-side Put/Get/Head/Copy (internal VPC endpoint when set)."""
        return self.internal_endpoint_url or self.endpoint_url

    @property
    def signing_endpoint_url(self) -> str | None:
        """Endpoint embedded in browser-facing presigned URLs (public/CDN endpoint when set)."""
        return self.public_endpoint_url or self.endpoint_url

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> FileStoreConfig | None:
        """``OCTOP_FILE_STORE_*``; ``None`` until bucket and keys are all set."""
        source = os.environ if env is None else env

        def read(name: str) -> str:
            return (source.get(f"OCTOP_FILE_STORE_{name}") or "").strip()

        bucket, key, secret = read("BUCKET"), read("ACCESS_KEY_ID"), read("SECRET_ACCESS_KEY")
        if not (bucket and key and secret):
            return None
        # COS and OSS only accept virtual-hosted requests; MinIO usually wants path style.
        addressing: Literal["virtual", "path"] = (
            "path" if read("ADDRESSING") == "path" else "virtual"
        )
        prefix = read("PREFIX").strip("/")
        return cls(
            bucket=bucket,
            access_key_id=key,
            secret_access_key=secret,
            endpoint_url=_normalize_endpoint(read("ENDPOINT")),
            region=read("REGION") or None,
            addressing=addressing,
            prefix=f"{prefix}/" if prefix else "",
            internal_endpoint_url=_normalize_endpoint(read("INTERNAL_ENDPOINT")),
            public_endpoint_url=_normalize_endpoint(read("PUBLIC_ENDPOINT")),
        )


@dataclass(frozen=True)
class RawObjectInfo:
    """Metadata for a raw binary object stored directly in the cloud bucket."""

    key: str
    size: int
    content_type: str
    etag: str | None = None


def require_config() -> FileStoreConfig:
    config = FileStoreConfig.from_env()
    if config is None:
        raise OctopError(ErrorCode.INTERNAL_ERROR, "the cloud file store is not configured")
    return config


def raw_store_config() -> FileStoreConfig | None:
    """Return the active cloud store config when Octop Bot cloud mode and real store envs are set."""
    from octop.infra.desktop import bot_cloud_enabled  # noqa: PLC0415

    if not bot_cloud_enabled():
        return None
    config = FileStoreConfig.from_env()
    return config if isinstance(config, FileStoreConfig) else None


def clear_client_cache() -> None:
    """Drop cached boto3 clients (primarily for tests)."""
    with _CLIENT_CACHE_LOCK:
        _CLIENT_CACHE.clear()


def _validate_entity_id(value: str, label: str) -> str:
    if not _SAFE_ID_RE.fullmatch(value):
        raise OctopError(ErrorCode.FORBIDDEN, f"invalid {label}")
    return value


def _normalize_rel_path(path: str) -> str | None:
    raw = (path or "").strip().replace("\\", "/")
    if not raw or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        return None
    trimmed = raw.lstrip("/")
    if not trimmed:
        return None
    parts = [part for part in trimmed.split("/") if part and part != "."]
    if not parts or any(part == ".." for part in parts):
        return None
    return "/".join(parts)


def agent_backend(user_id: int, agent_id: str) -> dict[str, Any]:
    """What a cloud agent's ``config.backend`` holds: a reference, no secrets."""
    return {"type": BACKEND_TYPE, "user_id": int(user_id), "agent_id": agent_id}


def agent_prefix(config: FileStoreConfig, user_id: int, agent_id: str) -> str:
    _validate_entity_id(agent_id, "agent id")
    return f"{config.prefix}users/{int(user_id)}/agents/{agent_id}/"


def agent_media_prefix(config: FileStoreConfig, user_id: int, agent_id: str) -> str:
    _validate_entity_id(agent_id, "agent id")
    return f"{config.prefix}media/{int(user_id)}/agents/{agent_id}/"


def agent_attachments_prefix(config: FileStoreConfig, user_id: int, agent_id: str) -> str:
    _validate_entity_id(agent_id, "agent id")
    return f"{config.prefix}attachments/{int(user_id)}/agents/{agent_id}/"


def agent_media_key(config: FileStoreConfig, user_id: int, agent_id: str, rel_path: str) -> str:
    """Map workspace-relative ``generated/...`` path to a raw binary OSS key under ``media/``."""
    _validate_entity_id(agent_id, "agent id")
    clean = _normalize_rel_path(rel_path)
    if clean is None:
        raise OctopError(ErrorCode.FORBIDDEN, "invalid media path")
    sub = clean[len("generated/") :] if clean.startswith("generated/") else clean
    if not sub:
        raise OctopError(ErrorCode.FORBIDDEN, "invalid media path")
    return f"{agent_media_prefix(config, user_id, agent_id)}{sub}"


def agent_attachment_key(
    config: FileStoreConfig, user_id: int, agent_id: str, rel_path: str
) -> str:
    """Map workspace-relative ``inbound/...`` or ``outbound/...`` path to a raw OSS key."""
    _validate_entity_id(agent_id, "agent id")
    clean = _normalize_rel_path(rel_path)
    if clean is None or not clean.startswith(("inbound/", "outbound/")):
        raise OctopError(ErrorCode.FORBIDDEN, "invalid attachment path")
    return f"{agent_attachments_prefix(config, user_id, agent_id)}{clean}"


_AGENT_PREFIX_RE = re.compile(r"(?:^|/)users/(\d+)/agents/([A-Za-z0-9_-]{1,64})/?$")


def owner_and_agent_from_workspace(workspace: Any) -> tuple[int, str] | None:
    """Extract ``(user_id, agent_id)`` from a cloud ``BackendWorkspace``, or ``None``."""
    backend = getattr(workspace, "backend", None)
    for candidate in (backend, getattr(backend, "default", None), getattr(backend, "_store", None)):
        if candidate is None:
            continue
        uid = getattr(candidate, "_user_id", None)
        aid = getattr(candidate, "_agent_id", None)
        if isinstance(uid, int) and isinstance(aid, str) and aid:
            return uid, aid
        prefix = getattr(candidate, "prefix", None)
        if isinstance(prefix, str):
            match = _AGENT_PREFIX_RE.search(prefix.strip("/"))
            if match:
                return int(match.group(1)), match.group(2)
    return None


def raw_key_for_agent_path(
    config: FileStoreConfig, user_id: int, agent_id: str, rel_path: str
) -> str | None:
    """Deterministic raw OSS key for generated media and chat attachments, else ``None``."""
    clean = _normalize_rel_path(rel_path)
    if clean is None:
        return None
    if clean.startswith(("generated/images/", "generated/videos/")):
        return agent_media_key(config, user_id, agent_id, clean)
    if clean.startswith(("inbound/", "outbound/")):
        return agent_attachment_key(config, user_id, agent_id, clean)
    return None


RAW_ROUTES_KEY = "octop_raw_routes"


def raw_routes(config: FileStoreConfig, user_id: int, agent_id: str) -> dict[str, str]:
    """Workspace folders kept as raw objects → their raw key prefix (see ``raw_key_for_agent_path``)."""
    media = agent_media_prefix(config, user_id, agent_id)
    attachments = agent_attachments_prefix(config, user_id, agent_id)
    return {
        "/generated/images/": f"{media}images/",
        "/generated/videos/": f"{media}videos/",
        "/inbound/": f"{attachments}inbound/",
        "/outbound/": f"{attachments}outbound/",
    }


def group_prefix(config: FileStoreConfig, user_id: int, group_id: str) -> str:
    _validate_entity_id(group_id, "group id")
    return f"{config.prefix}attachments/{int(user_id)}/groups/{group_id}/"


def group_artifact_key(config: FileStoreConfig, user_id: int, group_id: str, rel_path: str) -> str:
    _validate_entity_id(group_id, "group id")
    clean = _normalize_rel_path(rel_path)
    if clean is None or any(part.startswith(".") for part in clean.split("/")):
        raise OctopError(ErrorCode.FORBIDDEN, "invalid group artifact path")
    return f"{group_prefix(config, user_id, group_id)}{clean}"


def harness_spec(spec: Mapping[str, Any], config: FileStoreConfig | None = None) -> dict[str, Any]:
    """Expand a ``bot_cloud`` reference into the harness ``s3`` backend spec."""
    store = config or require_config()
    user_id, agent_id = spec.get("user_id"), spec.get("agent_id")
    if not isinstance(user_id, int) or not isinstance(agent_id, str):
        raise ValueError("bot_cloud backend needs user_id and agent_id")
    out: dict[str, Any] = {
        "type": "s3",
        "bucket": store.bucket,
        "access_key_id": store.access_key_id,
        "secret_access_key": store.secret_access_key,
        "prefix": agent_prefix(store, user_id, agent_id),
        "addressing_style": store.addressing,
        # Read by ``store.RawRoutedS3Backend``: generated media and chat attachments live
        # outside the workspace prefix (see the module docstring).
        RAW_ROUTES_KEY: raw_routes(store, user_id, agent_id),
    }
    endpoint = store.server_endpoint_url
    if endpoint:
        out["endpoint_url"] = endpoint
    if store.region:
        out["region"] = store.region
    return out


def _build_client(config: FileStoreConfig, endpoint_url: str | None) -> Any:
    secret_hash = hashlib.sha256(config.secret_access_key.encode("utf-8")).hexdigest()[:16]
    cache_key = (
        endpoint_url or "",
        config.region or "",
        config.addressing,
        config.access_key_id,
        secret_hash,
    )
    with _CLIENT_CACHE_LOCK:
        cached = _CLIENT_CACHE.get(cache_key)
        if cached is not None:
            return cached

    import boto3  # noqa: PLC0415
    from botocore.config import Config  # noqa: PLC0415

    client_config = Config(
        signature_version="s3v4",
        s3={"addressing_style": config.addressing},
        request_checksum_calculation="when_required",
        response_checksum_validation="when_required",
        max_pool_connections=64,
        connect_timeout=5,
        read_timeout=120,
        retries={"max_attempts": 2, "mode": "standard"},
    )
    created = boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        region_name=config.region,
        aws_access_key_id=config.access_key_id,
        aws_secret_access_key=config.secret_access_key,
        config=client_config,
    )
    with _CLIENT_CACHE_LOCK:
        _CLIENT_CACHE[cache_key] = created
    return created


def _client(config: FileStoreConfig) -> Any:
    return _build_client(config, config.server_endpoint_url)


def _signing_client(config: FileStoreConfig) -> Any:
    return _build_client(config, config.signing_endpoint_url)


def _is_not_found_error(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = str((response.get("Error") or {}).get("Code") or "")
        status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
        if status == 404 or code in {"404", "NoSuchKey", "NotFound", "NoSuchBucket"}:
            return True
    return False


def safe_filename(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1].strip() or "file"
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    return base[:180]


def download_key(config: FileStoreConfig, user_id: int, filename: str) -> str:
    return f"{config.prefix}downloads/{int(user_id)}/{new_ulid()}/{safe_filename(filename)}"


def _guess_content_type(key_or_name: str, explicit: str | None = None) -> str:
    if explicit:
        cleaned = explicit.split(";", 1)[0].strip().lower()
        if cleaned:
            return cleaned
    guessed, _ = mimetypes.guess_type(key_or_name)
    return (guessed or "application/octet-stream").lower()


def put_raw_object(
    key: str,
    data: bytes,
    content_type: str | None = None,
    *,
    cache_control: str | None = IMMUTABLE_CACHE_CONTROL,
    config: FileStoreConfig | None = None,
    client: Any | None = None,
) -> RawObjectInfo:
    """Write raw bytes directly to the cloud bucket with native Content-Type."""
    store = config or require_config()
    s3 = client or _client(store)
    mime = _guess_content_type(key, content_type)
    kwargs: dict[str, Any] = {
        "Bucket": store.bucket,
        "Key": key,
        "Body": data,
        "ContentType": mime,
    }
    if cache_control:
        kwargs["CacheControl"] = cache_control
    reply = s3.put_object(**kwargs)
    etag = reply.get("ETag") if isinstance(reply, dict) else None
    return RawObjectInfo(
        key=key,
        size=len(data),
        content_type=mime,
        etag=str(etag) if isinstance(etag, str) and etag else None,
    )


def head_raw_object(
    key: str,
    *,
    config: FileStoreConfig | None = None,
    client: Any | None = None,
) -> RawObjectInfo | None:
    """Return object metadata via ``head_object`` (0 bytes transferred), or ``None`` if absent."""
    store = config or require_config()
    s3 = client or _client(store)
    try:
        resp = s3.head_object(Bucket=store.bucket, Key=key)
    except Exception as exc:  # noqa: BLE001 - botocore ClientError or mock
        if _is_not_found_error(exc):
            return None
        logger.warning("head_raw_object failed for %s: %s", key, exc)
        return None
    if not isinstance(resp, dict):
        return None
    size = int(resp.get("ContentLength") or 0)
    mime = _guess_content_type(key, resp.get("ContentType"))
    etag = resp.get("ETag")
    return RawObjectInfo(
        key=key,
        size=size,
        content_type=mime,
        etag=str(etag) if isinstance(etag, str) and etag else None,
    )


def get_raw_object(
    key: str,
    *,
    config: FileStoreConfig | None = None,
    client: Any | None = None,
) -> tuple[bytes, str] | None:
    """Read raw object bytes and Content-Type, or ``None`` when not found."""
    store = config or require_config()
    s3 = client or _client(store)
    try:
        resp = s3.get_object(Bucket=store.bucket, Key=key)
    except Exception as exc:  # noqa: BLE001 - botocore ClientError or mock
        if _is_not_found_error(exc):
            return None
        logger.warning("get_raw_object failed for %s: %s", key, exc)
        return None
    body = resp.get("Body") if isinstance(resp, dict) else None
    if body is None:
        return None
    data = body.read() if hasattr(body, "read") else bytes(body)
    mime = _guess_content_type(key, resp.get("ContentType"))
    return data, mime


# Chat history links a Bot's raw media and attachments by key, so removing one from the Bot's
# file view only hides it: an empty ``<key>.octop-hidden`` beside it. The object itself goes
# with the account (``delete_prefix``).
HIDDEN_SUFFIX = ".octop-hidden"


def hidden_marker_key(key: str) -> str:
    return key + HIDDEN_SUFFIX


def visible_raw_keys(keys: list[str]) -> set[str]:
    """``keys`` without hide markers and without the objects they hide."""
    present = set(keys)
    return {
        key
        for key in present
        if not key.endswith(HIDDEN_SUFFIX) and hidden_marker_key(key) not in present
    }


def hide_raw_object(
    key: str,
    *,
    config: FileStoreConfig | None = None,
    client: Any | None = None,
) -> None:
    """Take a raw object out of the Bot's file view; links to it keep working."""
    store = config or require_config()
    s3 = client or _client(store)
    s3.put_object(Bucket=store.bucket, Key=hidden_marker_key(key), Body=b"")


USER_ROOTS = ("users", "media", "attachments", "downloads")


def user_prefixes(config: FileStoreConfig, user_id: int) -> list[str]:
    """Every prefix that holds only ``user_id``'s objects (the layout in the module docstring)."""
    return [f"{config.prefix}{root}/{int(user_id)}/" for root in USER_ROOTS]


def delete_prefix(
    prefix: str,
    *,
    config: FileStoreConfig | None = None,
    client: Any | None = None,
) -> int:
    """Delete every object under ``prefix``, recursively; returns how many were deleted.

    Errors propagate, so a caller can retry: a second run finds only what is left.
    """
    store = config or require_config()
    norm = prefix.lstrip("/")
    if not norm.endswith("/"):
        norm += "/"
    if norm in {"/", store.prefix}:
        raise ValueError("refusing to delete the whole store")
    s3 = client or _client(store)
    deleted = 0
    token: str | None = None
    while True:
        kwargs: dict[str, Any] = {"Bucket": store.bucket, "Prefix": norm, "MaxKeys": 1000}
        if token:
            kwargs["ContinuationToken"] = token
        resp = s3.list_objects_v2(**kwargs)
        for obj in resp.get("Contents") or ():
            key = str(obj.get("Key") or "")
            if key.startswith(norm):
                s3.delete_object(Bucket=store.bucket, Key=key)
                deleted += 1
        token = resp.get("NextContinuationToken") if resp.get("IsTruncated") else None
        if not token:
            return deleted


def copy_prefix(
    source: str,
    target: str,
    *,
    config: FileStoreConfig | None = None,
    client: Any | None = None,
) -> int:
    """Server-side copy of every object under ``source`` to the same path under ``target``
    (metadata kept); returns how many. Overwrites, so a retry is safe; errors propagate."""
    store = config or require_config()
    src = source.lstrip("/").rstrip("/") + "/"
    dst = target.lstrip("/").rstrip("/") + "/"
    s3 = client or _client(store)
    copied = 0
    token: str | None = None
    while True:
        kwargs: dict[str, Any] = {"Bucket": store.bucket, "Prefix": src, "MaxKeys": 1000}
        if token:
            kwargs["ContinuationToken"] = token
        resp = s3.list_objects_v2(**kwargs)
        for obj in resp.get("Contents") or ():
            key = str(obj.get("Key") or "")
            if key.startswith(src) and not key.endswith("/"):
                s3.copy_object(
                    Bucket=store.bucket,
                    CopySource={"Bucket": store.bucket, "Key": key},
                    Key=dst + key[len(src) :],
                )
                copied += 1
        token = resp.get("NextContinuationToken") if resp.get("IsTruncated") else None
        if not token:
            return copied


def list_raw_prefix(
    prefix: str,
    *,
    config: FileStoreConfig | None = None,
    client: Any | None = None,
) -> list[dict[str, Any]]:
    """List immediate children (directories and files) under ``prefix`` using ``Delimiter='/'``."""
    store = config or require_config()
    s3 = client or _client(store)
    norm_prefix = prefix.lstrip("/")
    if norm_prefix and not norm_prefix.endswith("/"):
        norm_prefix += "/"
    entries: list[dict[str, Any]] = []
    token: str | None = None
    while True:
        kwargs: dict[str, Any] = {
            "Bucket": store.bucket,
            "Prefix": norm_prefix,
            "Delimiter": "/",
            "MaxKeys": 1000,
        }
        if token:
            kwargs["ContinuationToken"] = token
        resp = s3.list_objects_v2(**kwargs)
        for cp in resp.get("CommonPrefixes") or ():
            raw = str(cp.get("Prefix") or "")
            if not raw or raw == norm_prefix:
                continue
            rel = raw[len(norm_prefix) :].rstrip("/")
            if rel:
                entries.append({"name": rel, "key": raw, "is_dir": True, "size": 0})
        for obj in resp.get("Contents") or ():
            key = str(obj.get("Key") or "")
            if not key or key == norm_prefix or key.endswith("/"):
                continue
            rel = key[len(norm_prefix) :]
            if rel and "/" not in rel:
                entries.append(
                    {
                        "name": rel,
                        "key": key,
                        "is_dir": False,
                        "size": int(obj.get("Size") or 0),
                    }
                )
        if not resp.get("IsTruncated"):
            break
        token = resp.get("NextContinuationToken")
        if not token:
            break
    visible = visible_raw_keys([str(e["key"]) for e in entries if not e["is_dir"]])
    return [e for e in entries if e["is_dir"] or e["key"] in visible]


def extract_same_bucket_key(url: str, config: FileStoreConfig) -> str | None:
    """Return the S3/OSS object key if *url* points to the same bucket as *config*, else ``None``."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    host = parsed.hostname.lower() if parsed.hostname else ""
    if not host:
        return None
    bucket = config.bucket.lower()
    endpoint_hosts: set[str] = set()
    for ep in (config.endpoint_url, config.internal_endpoint_url, config.public_endpoint_url):
        if ep:
            ep_host = urlparse(ep).hostname
            if ep_host:
                endpoint_hosts.add(ep_host.lower())
    path = unquote(parsed.path.lstrip("/"))
    if not path:
        return None
    for ep_host in endpoint_hosts:
        # Virtual-hosted style: <bucket>.<endpoint_host>/<key>
        if host == f"{bucket}.{ep_host}":
            return path
        # Path style: <endpoint_host>/<bucket>/<key>
        if host == ep_host and path.lower().startswith(f"{bucket}/"):
            return path[len(bucket) + 1 :] or None
    return None


def copy_same_bucket_object(
    src_key: str,
    dst_key: str,
    *,
    content_type: str | None = None,
    cache_control: str | None = IMMUTABLE_CACHE_CONTROL,
    config: FileStoreConfig | None = None,
    client: Any | None = None,
) -> RawObjectInfo | None:
    """Server-side copy within the same bucket (0 bytes transferred through Octop)."""
    store = config or require_config()
    s3 = client or _client(store)
    mime = _guess_content_type(dst_key, content_type)
    kwargs: dict[str, Any] = {
        "Bucket": store.bucket,
        "CopySource": {"Bucket": store.bucket, "Key": src_key},
        "Key": dst_key,
        "MetadataDirective": "REPLACE",
        "ContentType": mime,
    }
    if cache_control:
        kwargs["CacheControl"] = cache_control
    try:
        s3.copy_object(**kwargs)
        info = head_raw_object(dst_key, config=store, client=s3)
        if info is not None:
            return info
        return RawObjectInfo(key=dst_key, size=0, content_type=mime)
    except Exception as exc:  # noqa: BLE001 - fall back to HTTP download on permission/cross-prefix errors
        logger.warning("copy_same_bucket_object %s -> %s failed: %s", src_key, dst_key, exc)
        return None


def sign_object_url(
    key: str,
    *,
    disposition: Literal["inline", "attachment"] = "inline",
    filename: str | None = None,
    content_type: str | None = None,
    ttl: int = MEDIA_URL_TTL_SECONDS,
    config: FileStoreConfig | None = None,
    client: Any | None = None,
) -> str:
    """Generate a presigned GET URL directly against an existing raw object (zero copy).

    ``content_type`` is accepted for callers but not sent: Alibaba Cloud OSS answers a
    ``response-content-type`` override with 400 "Can not override response header on
    content-type", and uploads already store the right ``Content-Type``.
    """
    del content_type
    store = config or require_config()
    s3 = client or _signing_client(store)
    params: dict[str, Any] = {"Bucket": store.bucket, "Key": key}
    if disposition == "attachment":
        name = safe_filename(filename or posixpath.basename(key) or "file")
        params["ResponseContentDisposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    else:
        params["ResponseContentDisposition"] = "inline"
    url: str = s3.generate_presigned_url("get_object", Params=params, ExpiresIn=ttl)
    return url


def publish_download(
    user_id: int,
    filename: str,
    data: bytes,
    content_type: str | None,
    *,
    config: FileStoreConfig | None = None,
    client: Any | None = None,
) -> str:
    """Store a copy for download and return a signed URL that saves it as ``filename``."""
    store = config or require_config()
    put_s3 = client or _client(store)
    sign_s3 = client or _signing_client(store)
    key = download_key(store, user_id, filename)
    put_s3.put_object(
        Bucket=store.bucket,
        Key=key,
        Body=data,
        ContentType=content_type or "application/octet-stream",
    )
    return sign_object_url(
        key,
        disposition="attachment",
        filename=filename,
        ttl=DOWNLOAD_TTL_SECONDS,
        config=store,
        client=sign_s3,
    )
