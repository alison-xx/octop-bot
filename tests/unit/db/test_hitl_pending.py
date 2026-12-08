"""Pending approval cards are shared through the database.

Octop Bot keeps these cards in ``bot_handoffs`` (``HandoffRepo``), so the upstream
checks run against that repo.
"""

from __future__ import annotations

from pathlib import Path

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import RepoBundle
from octop.infra.gateway.hitl.store import HitlPendingStore


def _register(store: HitlPendingStore, *, actions: list[dict[str, object]] | None = None):
    return store.register(
        thread_id="thr-room",
        agent_id="host",
        user_id=1,
        session_key="wecom:1",
        channel_type="wecom",
        action_requests=actions or [{"name": "edit", "args": {"path": "a"}}],
        review_configs=None,
    )


def _handoff_repo(pool: SqlitePool):
    repos = RepoBundle.from_pool(pool)
    user_id = repos.user_repo.create(username="room-owner", role="user")
    assert user_id == 1
    repos.agent_repo.create(agent_id="host", user_id=user_id, name="Host")
    return repos.handoff_repo


def test_register_stores_the_member_resume_target() -> None:
    store = HitlPendingStore()
    record = store.register(
        thread_id="thr-room",
        agent_id="host",
        user_id=1,
        session_key="wecom:1",
        channel_type="wecom",
        action_requests=[{"name": "edit", "args": {}}],
        review_configs=None,
        resume_agent_id="member",
        resume_thread_id="thr-room~member",
    )
    assert record.resume_thread_id == "thr-room~member"
    assert [row.pending_id for row in store.bound_to_thread("thr-room")] == [record.pending_id]
    assert [row.pending_id for row in store.bound_to_thread("thr-room~member")] == [
        record.pending_id
    ]


def test_pending_card_is_visible_to_another_store(tmp_path: Path) -> None:
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = _handoff_repo(pool)
    first = HitlPendingStore(repo=repo)
    second = HitlPendingStore(repo=repo)

    record = first.register(
        thread_id="thr-room",
        agent_id="host",
        user_id=1,
        session_key="wecom:1",
        channel_type="wecom",
        action_requests=[{"name": "edit", "args": {"path": "a"}}],
        review_configs=None,
        resume_agent_id="member",
        resume_thread_id="thr-room~member",
    )

    seen = second.get(record.pending_id)
    assert seen is not None
    assert seen.status == "pending"
    assert seen.resume_thread_id == "thr-room~member"
    assert seen.action_requests == [{"name": "edit", "args": {"path": "a"}}]

    first.mark_resolved(record.pending_id, "approved")
    resolved = second.get(record.pending_id)
    assert resolved is not None
    assert resolved.status == "approved"
    pool.close()


def test_same_slot_replaces_the_previous_card(tmp_path: Path) -> None:
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    repo = _handoff_repo(pool)
    first = HitlPendingStore(repo=repo)
    second = HitlPendingStore(repo=repo)

    original = _register(first)
    replacement = _register(first, actions=[{"name": "write", "args": {}}])
    assert replacement.pending_id != original.pending_id

    expired = second.get(original.pending_id)
    assert expired is not None
    assert expired.status == "expired"
    pending = second.list_pending_for_session("wecom:1", agent_id="host")
    assert [row.pending_id for row in pending] == [replacement.pending_id]
    pool.close()
