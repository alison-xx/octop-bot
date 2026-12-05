"""Deleted Octop Bot cloud accounts: marked on request, purged after the cooling-off period."""

import json
from pathlib import Path
from typing import Any

import pytest

from octop.infra.agents.manager import AgentCreateSpec
from octop.infra.cloud.bot_cloud import accounts
from octop.infra.cloud.bot_cloud import deletion_purge as purge
from octop.infra.cloud.bot_cloud import files as cloud_files
from tests.integration.test_octop_bot_cloud import _sign_in
from tests.integration.test_octop_bot_cloud import upstream as cloud_upstream  # noqa: F401
from tests.support.app import octop_client

DELETE = "/api/octop-bot/account/delete"


class FakeS3:
    def __init__(self, keys: list[str]) -> None:
        self.objects = dict.fromkeys(keys, b"x")
        self.fail_deletes = 0

    def list_objects_v2(self, **kwargs: Any) -> dict[str, Any]:
        keys = sorted(k for k in self.objects if k.startswith(kwargs["Prefix"]))
        return {"Contents": [{"Key": k} for k in keys], "IsTruncated": False}

    def delete_object(self, *, Bucket: str, Key: str) -> None:  # noqa: N803
        del Bucket
        if self.fail_deletes:
            self.fail_deletes -= 1
            raise OSError("store unavailable")
        self.objects.pop(Key, None)


def _objects(uid: int) -> list[str]:
    return [
        f"users/{uid}/agents/A{uid}/memory.json",
        f"media/{uid}/agents/A{uid}/images/1.png",
        f"attachments/{uid}/agents/A{uid}/inbound/a.pdf",
        f"attachments/{uid}/groups/G{uid}/b.txt",
        f"downloads/{uid}/01J/c.pdf",
    ]


async def _bot(srv: Any, uid: int, name: str) -> str:
    row = await srv.app_runtime.agent_registry.create(
        AgentCreateSpec(user_id=uid, name=name), defer_bootstrap=True
    )
    return str(row.agent_id)


@pytest.mark.usefixtures("cloud_upstream")
async def test_a_deletion_request_records_a_marker_and_signing_in_again_drops_it(
    tmp_octop_home: Path,
) -> None:
    async with octop_client(tmp_octop_home) as (client, srv):
        signed = await _sign_in(client, "13800000060")
        uid = signed["user"]["id"]
        auth = {"Authorization": f"Bearer {signed['access_token']}"}
        assert (await client.post(DELETE, headers=auth)).json() == {"cooling_days": 7}
        markers = purge.load_markers(srv.services)
        assert [m.user_id for m in markers] == [uid]
        marker = markers[0]
        assert marker.cooling_days == 7
        assert marker.purge_after == (marker.requested_at + 7 * 86400 + purge.GRACE_MARGIN_SECONDS)
        assert marker.username == srv.services.user_repo.get(uid).username

        # Cancelled during the cooling-off period: nothing is ever purged.
        await _sign_in(client, "13800000060")
        assert purge.load_markers(srv.services) == []
        summary = await purge.run_due_purges(
            srv.services,
            srv.user_manager,
            srv.app_runtime.agent_registry,
            now=marker.purge_after + 365 * 86400,
        )
        assert summary.purged == [] and summary.failed == 0
        assert not srv.services.user_repo.get(uid).disabled


@pytest.mark.usefixtures("cloud_upstream")
async def test_historical_deletions_without_a_marker_are_counted_not_purged(
    tmp_octop_home: Path,
) -> None:
    async with octop_client(tmp_octop_home) as (client, srv):
        old = (await _sign_in(client, "13800000061"))["user"]["id"]
        username = srv.services.user_repo.get(old).username
        await srv.user_manager.disable(username, reason=accounts.DELETION_PENDING)
        assert purge.unmarked_pending_deletions(srv.services) == [old]
        assert purge.deletion_overview(srv.services)["unmarked_historical"] == 1

        summary = await purge.run_due_purges(
            srv.services,
            srv.user_manager,
            srv.app_runtime.agent_registry,
            now=4_000_000_000,
        )
        assert summary.purged == []
        assert srv.services.user_repo.get(old) is not None


@pytest.mark.usefixtures("cloud_upstream")
async def test_purge_removes_only_the_deleted_tenants_data_and_is_retryable(
    tmp_octop_home: Path,
) -> None:
    async with octop_client(tmp_octop_home) as (client, srv):
        services = srv.services
        repos = services.repos
        alice_in = await _sign_in(client, "13800000062")
        bob_in = await _sign_in(client, "13800000063")
        alice, bob = alice_in["user"]["id"], bob_in["user"]["id"]
        alice_name = services.user_repo.get(alice).username
        bob_name = services.user_repo.get(bob).username
        chief = await _bot(srv, alice, "Chief")
        helper = await _bot(srv, alice, "Helper")
        bob_bot = await _bot(srv, bob, "Bobbot")
        services.settings_repo.set(f"octop_bot:chief:{alice}", chief)
        services.settings_repo.set(f"octop_bot:chief:{bob}", bob_bot)

        # Alice's own group, and Bob's group that Alice and her Helper joined.
        repos.bot_group_repo.create(alice, "Mine", chief, [chief, helper], "auto")
        shared = repos.bot_group_repo.create(bob, "Shared", bob_bot, [bob_bot, helper], "auto")
        repos.bot_group_repo.add_person(
            shared,
            lynxce_id="lx-13800000062",
            user_id=alice,
            display_name="Alice",
            avatar_url="",
            invited_by=bob,
        )
        repos.bot_group_repo.system_line(shared, "people", "Bob's own history")

        for uid, name, bot in ((alice, alice_name, helper), (bob, bob_name, bob_bot)):
            repos.usage_repo.record(
                agent_id=bot,
                user_id=uid,
                input_tokens=10,
                output_tokens=5,
                model="tencent/x",
                agent_name="Bot name",
                username=name,
            )
            services.settings_repo.set(f"octop_bot:layout:{uid}", "{}")
            services.settings_repo.set(f"octop_bot:appearance:{uid}:{bot}", "{}")
            services.settings_repo.set(f"octop_bot:placement:{bot}", "x")
            services.secret_repo.put(f"octop_bot:own_model_keys:{uid}", b"sealed")
            repos.audit_repo.user_event(name, "friends.remove", "lx-friend")

        s3 = FakeS3(_objects(alice) + _objects(bob) + [f"users/{alice}0/agents/X/a.json"])
        store = cloud_files.FileStoreConfig.from_env()
        assert store is not None

        auth = {"Authorization": f"Bearer {alice_in['access_token']}"}
        assert (await client.post(DELETE, headers=auth)).status_code == 200
        [marker] = purge.load_markers(services)

        async def run(now: float) -> purge.PurgeSummary:
            return await purge.run_due_purges(
                services,
                srv.user_manager,
                srv.app_runtime.agent_registry,
                now=now,
                store=store,
                client=s3,
            )

        # Still in the grace period: nothing happens.
        early = await run(marker.purge_after - 1)
        assert early.waiting == 1 and early.purged == []
        assert services.agent_repo.get(chief) is not None

        # The object store fails half way: the marker stays and the next pass finishes.
        s3.fail_deletes = 1
        failed = await run(marker.purge_after)
        assert failed.failed == 1 and failed.purged == []
        [kept] = purge.load_markers(services)
        assert kept.attempts == 1
        assert services.user_repo.get(alice) is None
        assert s3.objects.keys() >= set(_objects(alice))

        done = await run(marker.purge_after + 3600)
        [result] = done.purged
        assert result.user_id == alice and result.objects == len(_objects(alice))
        assert purge.load_markers(services) == []

        # Alice's data is gone.
        assert services.agent_repo.list_by_user(alice, include_shadows=True) == []
        assert repos.bot_group_repo.list_by_owner(alice) == []
        for key in (
            f"octop_bot:chief:{alice}",
            f"octop_bot:layout:{alice}",
            f"octop_bot:appearance:{alice}:{helper}",
            f"octop_bot:placement:{helper}",
            f"users.disabled_reason.{alice}",
            purge.marker_key(alice),
        ):
            assert services.settings_repo.get(key) is None, key
        assert services.secret_repo.get(f"octop_bot:own_model_keys:{alice}") is None
        assert not any(
            k.startswith((f"users/{alice}/", f"media/{alice}/", f"attachments/{alice}/"))
            for k in s3.objects
        )

        # Ledger rows stay, without names.
        rows = repos.usage_repo.list_rows_in_range(start=0, end=4_000_000_000)
        by_user = {r.user_id: r for r in rows}
        assert by_user[alice].username == "" and by_user[alice].agent_name == ""
        assert by_user[alice].total_tokens == 15 and by_user[alice].model == "tencent/x"
        assert by_user[bob].username == bob_name and by_user[bob].agent_name == "Bot name"
        actors = {row.actor for row in repos.audit_repo.query(limit=500)}
        assert alice_name not in actors and f"deleted-user:{alice}" in actors
        assert bob_name in actors
        targets = {row.target for row in repos.audit_repo.query(limit=500)}
        assert alice_name not in targets

        # Bob keeps everything, including his group with its history; Alice left it.
        assert services.user_repo.get(bob) is not None
        assert services.agent_repo.get(bob_bot) is not None
        assert services.settings_repo.get(f"octop_bot:chief:{bob}") == bob_bot
        assert services.settings_repo.get(f"octop_bot:layout:{bob}") == "{}"
        assert services.settings_repo.get(f"octop_bot:placement:{bob_bot}") == "x"
        assert services.secret_repo.get(f"octop_bot:own_model_keys:{bob}") == b"sealed"
        group = repos.bot_group_repo.owned(shared, bob)
        assert group is not None and json.loads(group["member_ids"]) == [bob_bot]
        assert repos.bot_group_repo.messages(shared)
        assert all(k in s3.objects for k in _objects(bob))
        assert f"users/{alice}0/agents/X/a.json" in s3.objects

        # Nothing left to do: a later pass is a no-op.
        again = await run(marker.purge_after + 7200)
        assert again.purged == [] and again.failed == 0
