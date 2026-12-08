"""A cloud Bot's file tools see its raw generated media and chat attachments."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

import pytest
from botocore.exceptions import ClientError
from octop_harness.backends.workspace import BackendWorkspace
from octop_harness.builtin.tools.send_file import build_send_file_to_user_tool

from octop.infra.backend.resolve_backend import resolve_octop_backend
from octop.infra.backend.resolver import resolve_agent_backend_spec
from octop.infra.cloud.bot_cloud import files
from octop.infra.cloud.bot_cloud.store import RawRoutedS3Backend
from octop.infra.cloud.computers.backend import CloudComputer

ENV = {
    "OCTOP_FILE_STORE_BUCKET": "octop-bot-files",
    "OCTOP_FILE_STORE_ACCESS_KEY_ID": "AKID",
    "OCTOP_FILE_STORE_SECRET_ACCESS_KEY": "secret",
    "OCTOP_FILE_STORE_ENDPOINT": "oss-cn-hangzhou.aliyuncs.com",
    "OCTOP_FILE_STORE_PREFIX": "octop-bot",
}
WS = "octop-bot/users/7/agents/bot1/"
MEDIA = "octop-bot/media/7/agents/bot1/"
ATTACH = "octop-bot/attachments/7/agents/bot1/"
PNG = b"\x89PNG\r\n\x1a\n\x00\xff binary"


def _missing() -> ClientError:
    return ClientError(
        {"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}},
        "GetObject",
    )


class FakeS3:
    """The boto3 calls ``S3Backend`` makes, on an in-memory bucket."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, **_: Any) -> dict[str, Any]:  # noqa: N803
        self.objects[Key] = Body
        return {}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        if Key not in self.objects:
            raise _missing()
        return {"Body": io.BytesIO(self.objects[Key])}

    def copy_object(
        self,
        *,
        Bucket: str,  # noqa: N803
        Key: str,  # noqa: N803
        CopySource: dict[str, str],  # noqa: N803
        **_: Any,
    ) -> dict[str, Any]:
        if CopySource["Key"] not in self.objects:
            raise _missing()
        self.objects[Key] = self.objects[CopySource["Key"]]
        return {}

    def delete_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        self.objects.pop(Key, None)
        return {}

    def list_objects_v2(
        self,
        *,
        Bucket: str,  # noqa: N803
        Prefix: str,  # noqa: N803
        Delimiter: str | None = None,  # noqa: N803
        MaxKeys: int = 1000,  # noqa: N803
        **_: Any,
    ) -> dict[str, Any]:
        prefixes: set[str] = set()
        contents: list[dict[str, Any]] = []
        for key, body in sorted(self.objects.items()):
            if not key.startswith(Prefix):
                continue
            rest = key[len(Prefix) :]
            if Delimiter and Delimiter in rest:
                prefixes.add(Prefix + rest.split(Delimiter, 1)[0] + Delimiter)
            else:
                contents.append({"Key": key, "Size": len(body), "LastModified": "2026-12-05"})
        return {
            "CommonPrefixes": [{"Prefix": p} for p in sorted(prefixes)],
            "Contents": contents[:MaxKeys],
            "IsTruncated": False,
        }


@pytest.fixture
def s3() -> FakeS3:
    fake = FakeS3()
    fake.objects[f"{MEDIA}images/image-1.png"] = PNG
    fake.objects[f"{MEDIA}videos/video-1.mp4"] = b"\x00\x00\x00\x18ftypmp42"
    fake.objects[f"{ATTACH}outbound/report.txt"] = b"quarterly numbers"
    fake.objects[f"{WS}SOUL.md"] = json.dumps(
        {"content": "soul", "encoding": "utf-8", "created_at": "", "modified_at": ""}
    ).encode()
    return fake


@pytest.fixture
def backend(tmp_path: Path, s3: FakeS3) -> RawRoutedS3Backend:
    config = files.FileStoreConfig.from_env(ENV)
    assert config is not None
    spec = files.harness_spec(files.agent_backend(7, "bot1"), config=config)
    resolved = resolve_octop_backend(spec, workspace_dir=tmp_path)
    assert isinstance(resolved, RawRoutedS3Backend)
    resolved._client = s3
    return resolved


def test_send_file_to_user_on_a_cloud_computer(tmp_path: Path, backend: RawRoutedS3Backend) -> None:
    """Production: the Bot's files go through its cloud computer, whose store is the backend."""
    manager: Any = SimpleNamespace(on_wake=lambda *_: None)
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=backend, root_dir=tmp_path)
    workspace = BackendWorkspace(computer, tmp_path)

    local = workspace.materialize_local("generated/images/image-1.png")
    assert local is not None and local.read_bytes() == PNG

    tool = build_send_file_to_user_tool(workspace)
    block = tool.invoke({"file_path": "generated/videos/video-1.mp4"})
    assert block["type"] == "video" and block["path"] == "generated/videos/video-1.mp4"
    local = Path(url2pathname(urlsplit(block["source"]["url"]).path))
    assert local.read_bytes().endswith(b"mp42")
    assert [e["path"] for e in computer.ls("/generated/images").entries or []] == [
        "/generated/images/image-1.png"
    ]


async def test_plain_workspace_nests_and_still_finds_raw_objects(
    tmp_path: Path, backend: RawRoutedS3Backend
) -> None:
    workspace = BackendWorkspace(backend, tmp_path)
    local = workspace.materialize_local("generated/images/image-1.png")
    assert local is not None and local.read_bytes() == PNG
    assert await workspace.adownload_bytes("outbound/report.txt") == b"quarterly numbers"
    listing = await workspace.als("generated/videos")
    assert listing is not None
    assert [Path(str(e["path"])).name for e in listing.entries or []] == ["video-1.mp4"]


def test_read_file_sees_raw_objects(backend: RawRoutedS3Backend) -> None:
    image = backend.read("/generated/images/image-1.png")
    assert image.error is None and image.file_data is not None
    assert image.file_data["encoding"] == "base64"
    text = backend.read("outbound/report.txt")
    assert text.error is None and text.file_data is not None
    assert text.file_data["content"] == "quarterly numbers"
    assert backend.read("/generated/images/missing.png").error is not None
    # Paths outside the raw folders never reach a raw key.
    assert backend.read("/generated/images/../../../media/7/x").error is not None


def test_ls_and_glob_list_raw_objects(backend: RawRoutedS3Backend) -> None:
    root = {e["path"]: e["is_dir"] for e in backend.ls("/").entries or []}
    assert root == {"/generated": True, "/outbound": True, "/SOUL.md": False}
    generated = {e["path"] for e in backend.ls("/generated").entries or []}
    assert generated == {"/generated/images", "/generated/videos"}
    images = backend.ls("/generated/images").entries or []
    assert [(e["path"], e.get("size")) for e in images] == [
        ("/generated/images/image-1.png", len(PNG))
    ]

    assert [m["path"] for m in backend.glob("**/*.png", "/").matches or []] == [
        "/generated/images/image-1.png"
    ]
    assert [m["path"] for m in backend.glob("*.mp4", "/generated/videos").matches or []] == [
        "/generated/videos/video-1.mp4"
    ]


def test_writes_stay_in_the_workspace_prefix(backend: RawRoutedS3Backend, s3: FakeS3) -> None:
    assert backend.upload_files([("/generated/images/new.png", b"new")])[0].error is None
    assert f"{WS}generated/images/new.png" in s3.objects
    assert f"{MEDIA}images/new.png" not in s3.objects
    # A workspace copy wins over the raw object of the same path.
    s3.objects[f"{MEDIA}images/new.png"] = b"raw"
    assert backend.download_files(["/generated/images/new.png"])[0].content == b"new"
    listed = [e["path"] for e in backend.ls("/generated/images").entries or []]
    assert listed.count("/generated/images/new.png") == 1


def test_delete_and_move_hide_the_raw_object_chat_still_links(
    backend: RawRoutedS3Backend, s3: FakeS3
) -> None:
    backend.move_path("/outbound/report.txt", "/docs/report.txt")
    assert s3.objects[f"{WS}docs/report.txt"] == b"quarterly numbers"
    backend.delete_path("/generated/images/image-1.png")
    # Chat history links the originals: they stay, only the file view loses them.
    assert s3.objects[f"{ATTACH}outbound/report.txt"] == b"quarterly numbers"
    assert s3.objects[f"{MEDIA}images/image-1.png"] == PNG
    assert backend.ls("/outbound").entries == []
    assert backend.ls("/generated/images").entries == []
    assert backend.glob("**/*.png", "/").matches == []
    assert backend.read("/generated/images/image-1.png").error is not None
    with pytest.raises(FileNotFoundError):
        backend.delete_path("/generated/images/image-1.png")
    # The image can take its old name again.
    backend.upload_files([("/generated/images/image-1.png", b"new")])
    assert backend.download_files(["/generated/images/image-1.png"])[0].content == b"new"


def test_deleting_a_folder_hides_its_raw_objects_too(
    backend: RawRoutedS3Backend, s3: FakeS3
) -> None:
    backend.delete_path("/generated")
    assert s3.objects[f"{MEDIA}images/image-1.png"] == PNG
    assert s3.objects[f"{MEDIA}videos/video-1.mp4"].endswith(b"mp42")
    assert backend.glob("**/*", "/generated").matches == []
    assert backend.ls("/generated/videos").entries == []
    assert [e["path"] for e in backend.ls("/outbound").entries or []] == ["/outbound/report.txt"]


def test_the_file_views_raw_listing_skips_hidden_objects(s3: FakeS3) -> None:
    config = files.FileStoreConfig.from_env(ENV)
    assert config is not None
    files.hide_raw_object(f"{MEDIA}images/image-1.png", config=config, client=s3)
    s3.objects[f"{MEDIA}images/image-2.png"] = PNG
    listed = files.list_raw_prefix(f"{MEDIA}images/", config=config, client=s3)
    assert [item["name"] for item in listed] == ["image-2.png"]
    assert s3.objects[f"{MEDIA}images/image-1.png"] == PNG


def test_cloud_computer_store_sees_raw_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    from octop.infra.cloud.computers import manager as computers

    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(
        computers, "current_manager", lambda: SimpleNamespace(on_wake=lambda *_: None)
    )
    computer = resolve_agent_backend_spec(files.agent_backend(7, "bot1"), repo=None)
    assert isinstance(computer._store, RawRoutedS3Backend)
