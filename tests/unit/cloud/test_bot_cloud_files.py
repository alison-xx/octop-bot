"""The S3-compatible store behind Octop Bot cloud."""

from typing import Any
from urllib.parse import unquote

import pytest

from octop.infra.backend.resolver import resolve_agent_backend_spec
from octop.infra.cloud.bot_cloud import files
from octop.infra.errors import OctopError

ENV = {
    "OCTOP_FILE_STORE_BUCKET": "octop-bot-files-1250000000",
    "OCTOP_FILE_STORE_ACCESS_KEY_ID": "AKID",
    "OCTOP_FILE_STORE_SECRET_ACCESS_KEY": "secret",
    "OCTOP_FILE_STORE_ENDPOINT": "cos.ap-guangzhou.myqcloud.com",
    "OCTOP_FILE_STORE_REGION": "ap-guangzhou",
    "OCTOP_FILE_STORE_PREFIX": "/prod/",
}


def test_config_needs_bucket_and_keys() -> None:
    assert files.FileStoreConfig.from_env({}) is None
    assert files.FileStoreConfig.from_env({"OCTOP_FILE_STORE_BUCKET": "b"}) is None
    config = files.FileStoreConfig.from_env(ENV)
    assert config is not None
    assert config.endpoint_url == "https://cos.ap-guangzhou.myqcloud.com"
    assert config.addressing == "virtual"
    assert config.prefix == "prod/"


def test_agent_backends_reference_the_store_without_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    ref = files.agent_backend(7, "AbC123")
    assert ref == {"type": "bot_cloud", "user_id": 7, "agent_id": "AbC123"}
    assert "secret" not in str(ref)
    spec = resolve_agent_backend_spec(ref, repo=None)
    assert spec["type"] == "s3"
    assert spec["prefix"] == "prod/users/7/agents/AbC123/"
    assert spec["bucket"] == ENV["OCTOP_FILE_STORE_BUCKET"]
    assert spec["addressing_style"] == "virtual"
    with pytest.raises(OctopError):
        files.harness_spec({"type": "bot_cloud", "user_id": 7, "agent_id": "../x"})


class FakeS3:
    def __init__(self) -> None:
        self.put: dict[str, Any] = {}
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.copies: list[dict[str, Any]] = []

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self.put = kwargs
        self.objects[kwargs["Key"]] = (kwargs["Body"], kwargs.get("ContentType", ""))
        return {"ETag": '"etag-1"'}

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        del Bucket
        if Key not in self.objects:
            err: Any = Exception("not found")
            err.response = {"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}}
            raise err
        body, ct = self.objects[Key]
        return {"ContentLength": len(body), "ContentType": ct, "ETag": '"etag-1"'}

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:  # noqa: N803
        del Bucket
        if Key not in self.objects:
            err: Any = Exception("not found")
            err.response = {
                "Error": {"Code": "NoSuchKey"},
                "ResponseMetadata": {"HTTPStatusCode": 404},
            }
            raise err
        body, ct = self.objects[Key]
        return {"Body": body, "ContentType": ct}

    def copy_object(self, **kwargs: Any) -> dict[str, Any]:
        self.copies.append(kwargs)
        src = kwargs["CopySource"]["Key"]
        body, ct = self.objects[src]
        self.objects[kwargs["Key"]] = (body, kwargs.get("ContentType") or ct)
        return {"CopyObjectResult": {"ETag": '"etag-copy"'}}

    def list_objects_v2(
        self,
        *,
        Bucket: str,
        Prefix: str,
        Delimiter: str = "/",
        MaxKeys: int = 1000,  # noqa: N803
    ) -> dict[str, Any]:
        del Bucket, Delimiter, MaxKeys
        prefixes: set[str] = set()
        contents: list[dict[str, Any]] = []
        for key, (body, _ct) in sorted(self.objects.items()):
            if not key.startswith(Prefix):
                continue
            rest = key[len(Prefix) :]
            if "/" in rest:
                prefixes.add(Prefix + rest.split("/", 1)[0] + "/")
            elif rest:
                contents.append({"Key": key, "Size": len(body)})
        return {
            "CommonPrefixes": [{"Prefix": p} for p in sorted(prefixes)],
            "Contents": contents,
            "IsTruncated": False,
        }

    def generate_presigned_url(self, op: str, *, Params: dict[str, Any], ExpiresIn: int) -> str:  # noqa: N803
        assert op == "get_object" and ExpiresIn > 0
        cd = Params.get("ResponseContentDisposition", "")
        return f"https://signed/{Params['Key']}?cd={cd}&ttl={ExpiresIn}"


def test_downloads_are_plain_copies_under_the_users_prefix() -> None:
    config = files.FileStoreConfig.from_env(ENV)
    assert config is not None
    s3 = FakeS3()
    url = files.publish_download(
        7, "../../报告 v1.pdf", b"%PDF", "application/pdf", config=config, client=s3
    )
    key = s3.put["Key"]
    assert key.startswith("prod/downloads/7/") and key.endswith("/报告 v1.pdf")
    assert s3.put["Body"] == b"%PDF" and s3.put["ContentType"] == "application/pdf"
    assert url.startswith("https://signed/prod/downloads/7/")
    assert unquote(url.split("cd=", 1)[1]).startswith("attachment; filename*=UTF-8''")


def test_dual_endpoints_split_server_and_signing_paths() -> None:
    config = files.FileStoreConfig.from_env(
        {
            **ENV,
            "OCTOP_FILE_STORE_ENDPOINT": "https://oss-cn-hangzhou.aliyuncs.com",
            "OCTOP_FILE_STORE_INTERNAL_ENDPOINT": "oss-cn-hangzhou-internal.aliyuncs.com",
            "OCTOP_FILE_STORE_PUBLIC_ENDPOINT": "https://media.lynxce.cn/",
        }
    )
    assert config is not None
    assert config.server_endpoint_url == "https://oss-cn-hangzhou-internal.aliyuncs.com"
    assert config.signing_endpoint_url == "https://media.lynxce.cn"
    spec = files.harness_spec({"type": "bot_cloud", "user_id": 1, "agent_id": "a1"}, config=config)
    assert spec["endpoint_url"] == "https://oss-cn-hangzhou-internal.aliyuncs.com"


def test_raw_key_mapping_and_same_bucket_copy() -> None:
    config = files.FileStoreConfig.from_env(
        {
            **ENV,
            "OCTOP_FILE_STORE_BUCKET": "lynxce-aigc",
            "OCTOP_FILE_STORE_ENDPOINT": "https://oss-cn-hangzhou.aliyuncs.com",
            "OCTOP_FILE_STORE_PREFIX": "octop-bot",
        }
    )
    assert config is not None
    assert (
        files.raw_key_for_agent_path(config, 9, "bot1", "generated/images/a.png")
        == "octop-bot/media/9/agents/bot1/images/a.png"
    )
    assert (
        files.raw_key_for_agent_path(config, 9, "bot1", "/generated/videos/v.mp4")
        == "octop-bot/media/9/agents/bot1/videos/v.mp4"
    )
    assert (
        files.raw_key_for_agent_path(config, 9, "bot1", "inbound/123_pic.jpg")
        == "octop-bot/attachments/9/agents/bot1/inbound/123_pic.jpg"
    )
    assert files.raw_key_for_agent_path(config, 9, "bot1", "notes/plan.md") is None
    assert (
        files.group_artifact_key(config, 9, "grp1", "inbound/u1/doc.pdf")
        == "octop-bot/attachments/9/groups/grp1/inbound/u1/doc.pdf"
    )

    assert (
        files.extract_same_bucket_key(
            "https://lynxce-aigc.oss-cn-hangzhou.aliyuncs.com/aigc/out/v1.mp4?Expires=123",
            config,
        )
        == "aigc/out/v1.mp4"
    )
    assert (
        files.extract_same_bucket_key(
            "https://oss-cn-hangzhou.aliyuncs.com/lynxce-aigc/aigc/out/v1.mp4",
            config,
        )
        == "aigc/out/v1.mp4"
    )
    assert (
        files.extract_same_bucket_key(
            "https://other-bucket.oss-cn-hangzhou.aliyuncs.com/a.mp4", config
        )
        is None
    )

    s3 = FakeS3()
    s3.objects["aigc/out/v1.mp4"] = (b"MP4DATA", "video/mp4")
    dst = files.agent_media_key(config, 9, "bot1", "generated/videos/v1.mp4")
    info = files.copy_same_bucket_object(
        "aigc/out/v1.mp4", dst, content_type="video/mp4", config=config, client=s3
    )
    assert info is not None and info.size == 7 and info.content_type == "video/mp4"
    assert files.get_raw_object(dst, config=config, client=s3) == (b"MP4DATA", "video/mp4")
    inline_url = files.sign_object_url(dst, disposition="inline", config=config, client=s3)
    assert f"https://signed/{dst}?cd=inline" in inline_url

    listed = files.list_raw_prefix(
        files.agent_media_prefix(config, 9, "bot1"), config=config, client=s3
    )
    assert listed == [
        {
            "name": "videos",
            "key": "octop-bot/media/9/agents/bot1/videos/",
            "is_dir": True,
            "size": 0,
        }
    ]


def test_signed_urls_never_override_the_content_type() -> None:
    """Alibaba Cloud OSS rejects ``response-content-type`` with 400 (issue #234)."""
    config = files.FileStoreConfig.from_env(ENV)
    seen: list[dict] = []

    class Signer:
        def generate_presigned_url(self, op: str, Params: dict, ExpiresIn: int) -> str:  # noqa: N803
            seen.append(Params)
            return "https://signed/x"

    for disposition in ("inline", "attachment"):
        files.sign_object_url(
            "octop-bot/attachments/2/agents/a/inbound/1_image.png",
            disposition=disposition,  # type: ignore[arg-type]
            filename="image.png",
            content_type="image/png",
            config=config,
            client=Signer(),
        )
    assert [p["ResponseContentDisposition"][:6] for p in seen] == ["inline", "attach"]
    assert all("ResponseContentType" not in p for p in seen)
