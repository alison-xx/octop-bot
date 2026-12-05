"""Which deleted cloud accounts are due for purging, and the object-store prefix delete."""

from typing import Any

import pytest

from octop.infra.cloud.bot_cloud import deletion_purge as purge
from octop.infra.cloud.bot_cloud import files
from octop.infra.cloud.bot_cloud.accounts import DELETION_PENDING

DAY = 86400


def _marker(user_id: int, requested_at: int = 1_000_000, days: int = 7) -> purge.DeletionMarker:
    return purge.DeletionMarker(
        user_id=user_id,
        username=f"u{user_id}",
        requested_at=requested_at,
        cooling_days=days,
        purge_after=requested_at + days * DAY + purge.GRACE_MARGIN_SECONDS,
    )


def test_marker_round_trips_and_rejects_garbage() -> None:
    marker = _marker(3)
    assert purge.DeletionMarker.load(marker.dump()) == marker
    assert purge.DeletionMarker.load("not json") is None
    assert purge.DeletionMarker.load('{"user_id": 3}') is None


def test_due_only_after_the_cooling_off_period_and_the_margin() -> None:
    marker = _marker(1)
    pending = purge.TenantState(disabled=True, reason=DELETION_PENDING)
    cooled = marker.requested_at + 7 * DAY
    assert purge.decide(marker, pending, cooled) == "wait"
    assert purge.decide(marker, pending, cooled + purge.GRACE_MARGIN_SECONDS - 1) == "wait"
    assert purge.decide(marker, pending, marker.purge_after) == "due"
    # A purge that stopped half way is still due.
    purging = purge.TenantState(disabled=True, reason=purge.DELETION_PURGING)
    assert purge.decide(marker, purging, marker.purge_after) == "due"
    # The user row is gone already (e.g. deleted by the operator): the rest is still purged.
    assert purge.decide(marker, None, marker.purge_after) == "due"


def test_signed_in_again_or_held_by_the_operator_is_never_due() -> None:
    later = _marker(1).purge_after + 30 * DAY
    enabled = purge.TenantState(disabled=False, reason=None)
    operator = purge.TenantState(disabled=True, reason=None)
    out = purge.due_accounts(
        [_marker(1), _marker(2), _marker(3)],
        {1: enabled, 2: operator, 3: purge.TenantState(disabled=True, reason=DELETION_PENDING)},
        later,
    )
    assert [m.user_id for m in out["cancelled"]] == [1]
    assert [m.user_id for m in out["held"]] == [2]
    assert [m.user_id for m in out["due"]] == [3]
    assert out["wait"] == []


def test_record_deletion_uses_the_cooling_days_plus_the_margin() -> None:
    class Settings:
        def __init__(self) -> None:
            self.values: dict[str, str] = {}

        def set(self, key: str, value: str) -> None:
            self.values[key] = value

    class Services:
        settings_repo = Settings()

    services: Any = Services()
    marker = purge.record_deletion(services, 9, "alice", 15, now=2_000_000)
    assert marker.purge_after == 2_000_000 + 15 * DAY + purge.GRACE_MARGIN_SECONDS
    assert purge.DeletionMarker.load(services.settings_repo.values["octop_bot:deletion:9"]) == (
        marker
    )
    fallback = purge.record_deletion(services, 9, "alice", -1, now=2_000_000)
    assert fallback.cooling_days == purge.DEFAULT_COOLING_DAYS


class ListingS3:
    """Recursive listing with small pages, and deletes."""

    def __init__(self, keys: list[str], page: int = 2) -> None:
        self.objects = dict.fromkeys(keys, b"x")
        self.page = page
        self.deleted: list[str] = []

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        assert "Delimiter" not in kwargs
        keys = sorted(k for k in self.objects if k.startswith(kwargs["Prefix"]))
        start = kwargs.get("ContinuationToken")
        if start:
            keys = [k for k in keys if k > start]
        chunk = keys[: self.page]
        more = len(keys) > self.page
        return {
            "Contents": [{"Key": k, "Size": 1} for k in chunk],
            "IsTruncated": more,
            "NextContinuationToken": chunk[-1] if more else None,
        }

    def delete_object(self, *, Bucket: str, Key: str) -> None:  # noqa: N803
        del Bucket
        self.objects.pop(Key)
        self.deleted.append(Key)


def _store() -> files.FileStoreConfig:
    config = files.FileStoreConfig.from_env(
        {
            "OCTOP_FILE_STORE_BUCKET": "b",
            "OCTOP_FILE_STORE_ACCESS_KEY_ID": "k",
            "OCTOP_FILE_STORE_SECRET_ACCESS_KEY": "s",
            "OCTOP_FILE_STORE_PREFIX": "prod",
        }
    )
    assert config is not None
    return config


def test_delete_prefix_takes_every_page_of_one_user_only() -> None:
    store = _store()
    mine = [
        "prod/users/1/agents/A/a.json",
        "prod/users/1/agents/A/deep/b.json",
        "prod/users/1/agents/B/c.json",
        "prod/media/1/agents/A/images/d.png",
        "prod/attachments/1/groups/G/e.txt",
        "prod/downloads/1/01J/f.pdf",
    ]
    others = [
        "prod/users/12/agents/C/a.json",
        "prod/media/10/agents/D/x.png",
        "prod/users/2/agents/E/a.json",
        "other/users/1/agents/A/a.json",
    ]
    s3 = ListingS3(mine + others)
    deleted = sum(
        files.delete_prefix(p, config=store, client=s3) for p in files.user_prefixes(store, 1)
    )
    assert deleted == len(mine)
    assert sorted(s3.objects) == sorted(others)
    # Idempotent: a second run finds nothing.
    assert files.delete_prefix("prod/users/1/", config=store, client=s3) == 0


def test_delete_prefix_refuses_the_whole_store() -> None:
    store = _store()
    s3 = ListingS3(["prod/users/1/a"])
    for prefix in ("", "/", "prod/", "prod"):
        with pytest.raises(ValueError):
            files.delete_prefix(prefix, config=store, client=s3)
    assert s3.deleted == []
