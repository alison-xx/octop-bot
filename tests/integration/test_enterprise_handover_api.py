"""Enterprise offboarding handover: the recipient gets the leaver's Bots, knowledge bases and
scheduled tasks, never their chats; the leaver's archive is deleted after 90 days.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from octop.infra.cron.manager import CronCreateSpec
from octop.infra.db.repos.thread_messages import ThreadMessageInput
from octop.infra.enterprise import handover
from octop.infra.enterprise.directory import LEFT, LEFT_REASON
from octop.infra.enterprise.license import state as license_state
from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from octop.infra.utils.ulid import new_cron_id
from tests.support.auth import create_user, resolve_user_id

SECRET = "alice-private-chat-7Q"

FILES = {
    "SOUL.md": b"# Sales helper",
    "AGENTS.md": b"Be brief.",
    "notes/pricing.md": b"price list",
    "skills/quote/SKILL.md": b"---\nname: quote\n---\nquote",
    ".octop/skills/followup/SKILL.md": b"---\nname: followup\n---\nfollow up",
    ".octop/agents/helper.md": b"helper",
    # Everything below holds the chats or what the Bot learned from them.
    "MEMORY.md": SECRET.encode(),
    "USER.md": SECRET.encode(),
    "daily/2026-12-01.md": SECRET.encode(),
    "inbound/contract.txt": SECRET.encode(),
    "outbound/reply.txt": SECRET.encode(),
    ".octop/sessions/chat.json": SECRET.encode(),
    ".octop/file_checkpoints/t/m.json": SECRET.encode(),
}
KEPT = {
    "SOUL.md",
    "AGENTS.md",
    "notes/pricing.md",
    "skills/quote/SKILL.md",
    ".octop/skills/followup/SKILL.md",
    ".octop/agents/helper.md",
}


@pytest.mark.parametrize(
    ("path", "kept"),
    [(p, p in KEPT) for p in FILES]
    + [
        (".octop/avatar.png", True),
        (".octop/memory.sqlite", False),
        ("memory.sqlite-wal", False),
        ("_builtin_skills/web/SKILL.md", False),
        ("media/a.png", False),
        ("generated/a.png", False),
        (".env", False),
        ("docs/.hidden/a.md", False),
    ],
)
def test_only_the_bots_make_up_is_handed_over(path: str, kept: bool) -> None:
    assert handover.handed_over(path) is kept


@pytest.fixture
async def company(env_with_provider, monkeypatch):
    c, srv, auth = env_with_provider
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.setattr(license_state, "license_enforced", lambda: False)
    seed_enterprise_roles(srv.services.db)
    ops = await create_user(
        c, auth, username="ops", role="org_admin", permissions=sorted(ORG_ADMIN_PERMISSIONS)
    )
    alice = await create_user(c, auth, username="alice")
    bob = await create_user(c, auth, username="bob")
    ids = {n: await resolve_user_id(c, auth, n) for n in ("ops", "alice", "bob")}
    return c, srv, {"ops": ops, "alice": alice, "bob": bob}, ids


async def _alices_bot(
    c: Any, srv: Any, auth: dict[str, str], ids: dict[str, int]
) -> dict[str, Any]:
    """Alice's Bot with files, a chat, a scheduled task, a knowledge base and a connector."""
    r = await c.post(
        "/api/agents",
        headers=auth,
        json={
            "name": "Sales",
            "config": {"providers": ["openai"], "default_model": "openai:gpt-4o-mini"},
        },
    )
    r.raise_for_status()
    agent = r.json()["agent_id"]
    services = srv.services
    runtime = srv.app_runtime
    workspace = runtime.agent_registry.workspace_for_agent(agent)
    await workspace.aupload_many(list(FILES.items()))
    services.thread_repo.insert(
        thread_id="alice-thread",
        agent_id=agent,
        user_id=ids["alice"],
        channel_type="dashboard",
        session_key="alice-thread",
        title="客户报价",
    )
    services.thread_message_repo.replace_all(
        "alice-thread",
        [
            ThreadMessageInput("one", "human", json.dumps({"data": {"content": SECRET}}), 1),
            ThreadMessageInput("two", "ai", json.dumps({"data": {"content": "好的"}}), 2),
        ],
    )
    await runtime.cron_manager.create(
        CronCreateSpec(
            cron_id=new_cron_id(),
            agent_id=agent,
            user_id=ids["alice"],
            trigger="cron:0 9 * * 1",
            prompt="weekly pipeline report",
            name="Weekly report",
        )
    )
    kb = services.knowledge_repo.create_base(owner_user_id=ids["alice"], name="Price book")
    services.connector_repo.create(
        instance_id="alice-github",
        user_id=ids["alice"],
        kind="github",
        display_name="GitHub",
        mcp_server_name="github_alice",
    )
    return {"agent": agent, "kb": kb.id}


async def _leave(srv: Any, user_id: int) -> None:
    row = srv.services.user_repo.get(user_id)
    srv.services.user_repo.set_directory_fields(user_id, department_id=None, employment_status=LEFT)
    await srv.app_runtime.user_manager.disable(row.username, reason=LEFT_REASON)


async def test_handover_is_hidden_off_enterprise_and_needs_the_permission(env):
    c, _srv, auth = env
    assert (await c.get("/api/enterprise/handovers", headers=auth)).status_code == 404


async def test_recipient_gets_the_bot_but_never_the_chats(company):
    c, srv, auth, ids = company
    services = srv.services
    made = await _alices_bot(c, srv, auth["alice"], ids)
    old = made["agent"]

    # Only members who left can be handed over.
    r = await c.post(
        "/api/enterprise/handovers",
        headers=auth["ops"],
        json={"from_user_id": ids["alice"], "to_user_id": ids["bob"]},
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "ENTERPRISE_HANDOVER_NOT_LEFT"

    await _leave(srv, ids["alice"])
    assert (await c.get("/api/enterprise/handovers", headers=auth["bob"])).status_code == 403
    listed = (await c.get("/api/enterprise/handovers", headers=auth["ops"])).json()
    [waiting] = listed["pending"]
    assert waiting["username"] == "alice"
    assert (waiting["bots"], waiting["knowledge_bases"], waiting["cron_jobs"]) == (1, 1, 1)

    # The leaver cannot receive, and a recipient must still be in the company.
    r = await c.post(
        "/api/enterprise/handovers",
        headers=auth["ops"],
        json={"from_user_id": ids["alice"], "to_user_id": ids["alice"]},
    )
    assert r.json()["error"]["code"] == "ENTERPRISE_HANDOVER_RECIPIENT"

    r = await c.post(
        "/api/enterprise/handovers",
        headers=auth["ops"],
        json={"from_user_id": ids["alice"], "to_user_id": ids["bob"]},
    )
    assert r.status_code == 200, r.text
    record = r.json()
    [copied] = record["bots"]
    new = copied["to"]
    assert copied["from"] == old and new != old
    assert record["knowledge_bases"] == [made["kb"]]
    assert (record["cron_jobs"], record["connectors_deleted"]) == (1, 1)
    assert record["purge_after"] - record["created_at"] == 90 * 86_400

    again = await c.post(
        "/api/enterprise/handovers",
        headers=auth["ops"],
        json={"from_user_id": ids["alice"], "to_user_id": ids["bob"]},
    )
    assert again.status_code == 409

    # Bob's copy: persona, skills and files; nothing that came from Alice's chats.
    bob = auth["bob"]
    bots = {b["agent_id"]: b for b in (await c.get("/api/agents", headers=bob)).json()}
    assert new in bots and old not in bots
    workspace = srv.app_runtime.agent_registry.workspace_for_agent(new)
    for path, data in FILES.items():
        # A newer Bot keeps its skills under ``.octop``: either place is the same skill.
        got = await workspace.adownload_bytes(path) or await workspace.adownload_bytes(
            f".octop/{path}"
        )
        assert (got == data) is (path in KEPT), path
    from octop.infra.backup.workspace_archive import export_workspace_zip

    assert SECRET.encode() not in await export_workspace_zip(workspace)

    # No interface gives Bob Alice's chats.
    threads = await c.get(f"/api/agents/{new}/threads", headers=bob)
    assert threads.status_code == 200
    assert "alice-thread" not in threads.text and SECRET not in threads.text
    for path in (
        f"/api/agents/{old}/threads",
        f"/api/agents/{old}/threads/alice-thread/history",
        f"/api/agents/{new}/threads/alice-thread/history",
        f"/api/agents/{old}",
    ):
        r = await c.get(path, headers=bob)
        assert r.status_code in (403, 404), (path, r.status_code)
        assert SECRET not in r.text
    search = await c.get("/api/octop-bot/history/search", params={"q": SECRET}, headers=bob)
    assert SECRET not in search.text

    # Knowledge base and task moved; Alice's connector and channels are gone.
    assert services.knowledge_repo.get_base(made["kb"]).owner_user_id == ids["bob"]
    jobs = [j for j in services.cron_repo.list_all() if j.prompt == "weekly pipeline report"]
    assert {(j.agent_id, j.user_id, bool(j.enabled)) for j in jobs} == {
        (old, ids["alice"], False),
        (new, ids["bob"], True),
    }
    assert services.connector_repo.get("alice-github") is None
    # The chat is still in Alice's archive until the purge.
    assert services.thread_repo.get("alice-thread") is not None


async def test_archive_is_deleted_after_90_days(company):
    c, srv, auth, ids = company
    services = srv.services
    made = await _alices_bot(c, srv, auth["alice"], ids)
    await _leave(srv, ids["alice"])
    row = await handover.hand_over(
        services,
        registry=srv.app_runtime.agent_registry,
        gateway=srv.app_runtime.gateway,
        cron_manager=srv.app_runtime.cron_manager,
        user_manager=srv.app_runtime.user_manager,
        from_user_id=ids["alice"],
        to_user_id=None,
        actor="ops",
        actor_user_id=ids["ops"],
        now=1_000_000,
    )
    assert row.to_user_id is None
    purge = {
        "registry": srv.app_runtime.agent_registry,
        "user_manager": srv.app_runtime.user_manager,
    }

    assert await handover.purge_due(services, now=1_000_000 + 89 * 86_400, **purge) == 0
    assert services.thread_repo.get("alice-thread") is not None

    assert await handover.purge_due(services, now=1_000_000 + 90 * 86_400, **purge) == 1
    assert services.user_repo.get(ids["alice"]) is None
    assert services.agent_repo.get(made["agent"]) is None
    assert services.thread_repo.get("alice-thread") is None
    assert services.thread_message_repo.head("alice-thread") == 0
    assert services.org_handover_repo.for_user(ids["alice"]) is None
    assert services.org_handover_repo.recent()[0].purged_at is not None
    assert await handover.purge_due(services, now=1_000_000 + 200 * 86_400, **purge) == 0


async def test_member_who_came_back_keeps_their_account(company):
    c, srv, auth, ids = company
    services = srv.services
    await _alices_bot(c, srv, auth["alice"], ids)
    await _leave(srv, ids["alice"])
    await handover.hand_over(
        services,
        registry=srv.app_runtime.agent_registry,
        gateway=srv.app_runtime.gateway,
        cron_manager=srv.app_runtime.cron_manager,
        user_manager=srv.app_runtime.user_manager,
        from_user_id=ids["alice"],
        to_user_id=ids["bob"],
        actor="ops",
        actor_user_id=ids["ops"],
        now=1_000_000,
    )
    services.user_repo.set_directory_fields(
        ids["alice"], department_id=None, employment_status="active"
    )
    purge = {
        "registry": srv.app_runtime.agent_registry,
        "user_manager": srv.app_runtime.user_manager,
    }
    assert await handover.purge_due(services, now=1_000_000 + 91 * 86_400, **purge) == 0
    assert services.user_repo.get(ids["alice"]) is not None
    assert services.thread_repo.get("alice-thread") is not None
    assert services.org_handover_repo.for_user(ids["alice"]) is None
    assert services.org_handover_repo.recent()[0].cancelled_at is not None


async def test_member_who_leaves_again_is_handed_over_again(company):
    c, srv, auth, ids = company
    services = srv.services
    rt = srv.app_runtime
    await _alices_bot(c, srv, auth["alice"], ids)
    body = {"from_user_id": ids["alice"], "to_user_id": ids["bob"]}

    await _leave(srv, ids["alice"])
    first = await handover.hand_over(
        services,
        registry=rt.agent_registry,
        gateway=rt.gateway,
        cron_manager=rt.cron_manager,
        user_manager=rt.user_manager,
        from_user_id=ids["alice"],
        to_user_id=ids["bob"],
        actor="ops",
        actor_user_id=ids["ops"],
        now=1_000_000,
    )

    # Back in the directory: the sync marks the member active and re-enables the account,
    # which cancels the archive at once.
    services.user_repo.set_directory_fields(
        ids["alice"], department_id=None, employment_status="active"
    )
    await rt.user_manager.enable("alice")
    assert services.org_handover_repo.for_user(ids["alice"]) is None

    await _leave(srv, ids["alice"])
    listed = (await c.get("/api/enterprise/handovers", headers=auth["ops"])).json()
    assert [p["user_id"] for p in listed["pending"]] == [ids["alice"]]
    r = await c.post("/api/enterprise/handovers", headers=auth["ops"], json=body)
    assert r.status_code == 200, r.text
    assert len(r.json()["bots"]) == 1 and r.json()["cron_jobs"] == 1
    sales = [b for b in services.agent_repo.list_by_user(ids["bob"]) if b.name.startswith("Sales")]
    assert len(sales) == 2  # one copy per departure

    # The first departure's 90 days end before the second's: nothing is deleted then.
    purge = {"registry": rt.agent_registry, "user_manager": rt.user_manager}
    assert await handover.purge_due(services, now=first.purge_after, **purge) == 0
    assert services.user_repo.get(ids["alice"]) is not None
    assert [h.cancelled_at is not None for h in services.org_handover_repo.recent()] == [
        False,
        True,
    ]


def _company_connector(srv: Any, monkeypatch: pytest.MonkeyPatch, instance_id: str) -> None:
    """Mark one connector as a company connector (E2d ``org_owned``) for this test."""
    repo = srv.services.connector_repo
    real = repo.list_by_user

    def listed(user_id: int) -> list[Any]:
        return [
            SimpleNamespace(**vars(c), org_owned=int(c.instance_id == instance_id))
            for c in real(user_id)
        ]

    monkeypatch.setattr(repo, "list_by_user", listed)


async def test_company_connectors_go_to_the_acting_admin(company, monkeypatch):
    c, srv, auth, ids = company
    services = srv.services
    await _alices_bot(c, srv, auth["alice"], ids)
    for owner, instance in (("alice", "alice-crm"), ("ops", "ops-crm")):
        services.connector_repo.create(
            instance_id=instance,
            user_id=ids[owner],
            kind="github",
            display_name="Company CRM",
            mcp_server_name=f"crm_{owner}",
        )
    _company_connector(srv, monkeypatch, "alice-crm")
    await _leave(srv, ids["alice"])

    # The admin already has a connector with that name: refused before anything changes.
    r = await c.post(
        "/api/enterprise/handovers",
        headers=auth["ops"],
        json={"from_user_id": ids["alice"], "to_user_id": ids["bob"]},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "ENTERPRISE_HANDOVER_CONNECTOR_NAME"
    assert "Company CRM" in r.json()["error"]["message"]
    assert services.connector_repo.get("alice-github") is not None
    assert services.org_handover_repo.for_user(ids["alice"]) is None

    services.connector_repo.delete("ops-crm")
    r = await c.post(
        "/api/enterprise/handovers",
        headers=auth["ops"],
        json={"from_user_id": ids["alice"], "to_user_id": ids["bob"]},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["connectors_moved"], r.json()["connectors_deleted"]) == (1, 1)
    assert services.connector_repo.get("alice-crm").user_id == ids["ops"]
    assert services.connector_repo.get("alice-github") is None


async def test_a_retry_after_a_failure_copies_nothing_twice(company, monkeypatch):
    c, srv, auth, ids = company
    services = srv.services
    await _alices_bot(c, srv, auth["alice"], ids)
    await _leave(srv, ids["alice"])
    real_delete = services.connector_repo.delete
    calls = {"n": 0}

    def flaky(instance_id: str) -> None:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("store unavailable")
        real_delete(instance_id)

    monkeypatch.setattr(services.connector_repo, "delete", flaky)
    body = {"from_user_id": ids["alice"], "to_user_id": ids["bob"]}
    with pytest.raises(RuntimeError):
        await c.post("/api/enterprise/handovers", headers=auth["ops"], json=body)
    r = await c.post("/api/enterprise/handovers", headers=auth["ops"], json=body)
    assert r.status_code == 200, r.text
    assert len(r.json()["bots"]) == 1 and r.json()["cron_jobs"] == 1
    bob_bots = [
        b for b in services.agent_repo.list_by_user(ids["bob"]) if b.name.startswith("Sales")
    ]
    assert len(bob_bots) == 1
    jobs = [j for j in services.cron_repo.list_all() if j.user_id == ids["bob"]]
    assert len(jobs) == 1 and jobs[0].enabled
