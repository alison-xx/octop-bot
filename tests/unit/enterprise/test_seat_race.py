"""Seat checks hold while several connections create accounts at the same time."""

from __future__ import annotations

import threading
import time
from contextlib import nullcontext
from typing import Any

import pytest

from octop.infra.db.pool import DatabasePool, PostgresPool, SqlitePool
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise.license import UNLICENSED_SEATS, seat_taken
from octop.infra.enterprise.license import state as license_state
from octop.infra.errors import ErrorCode, OctopError


@pytest.fixture(autouse=True)
def private_deployment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    monkeypatch.delenv("OCTOP_BOT_CLOUD", raising=False)
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE_ORG_ID", raising=False)


def _another_pool(pool: DatabasePool) -> DatabasePool:
    """A second connection to the same database, as another server process would open."""
    if isinstance(pool, SqlitePool):
        return SqlitePool(pool.path)
    assert isinstance(pool, PostgresPool)
    return PostgresPool(pool._conninfo, max_size=2)


def test_last_seat_goes_to_one_of_several_racers(
    repos: RepoBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    repos.user_repo.create(username="admin", password_hash=None, role="admin")
    # Leave only the database lock between the racers: the in-process lock would hide a
    # missing one, and the pause lets every racer reach the check before anyone writes.
    monkeypatch.setattr(license_state, "_seat_lock", nullcontext())
    check = license_state.ensure_seat_available

    def slow_check(services: Any, *, now: int | None = None) -> None:
        check(services, now=now)
        time.sleep(0.2)

    monkeypatch.setattr(license_state, "ensure_seat_available", slow_check)

    racers = 5
    pools = [_another_pool(repos.db) for _ in range(racers)]
    start = threading.Barrier(racers)
    created: list[str] = []
    refused: list[ErrorCode] = []

    def race(i: int) -> None:
        bundle = RepoBundle.from_pool(pools[i])
        start.wait()
        try:
            with seat_taken(bundle):
                bundle.user_repo.create(username=f"racer{i}", password_hash=None, role="user")
            created.append(f"racer{i}")
        except OctopError as exc:
            refused.append(exc.code)

    threads = [threading.Thread(target=race, args=(i,)) for i in range(racers)]
    try:
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
    finally:
        for pool in pools:
            pool.close()

    assert len(created) == UNLICENSED_SEATS - 1
    assert refused == [ErrorCode.ENTERPRISE_SEATS_FULL] * (racers - len(created))
    assert repos.user_repo.count_active() == UNLICENSED_SEATS


def test_a_failed_write_gives_the_seat_back(repos: RepoBundle) -> None:
    repos.user_repo.create(username="admin", password_hash=None, role="admin")
    with pytest.raises(RuntimeError), seat_taken(repos):
        repos.user_repo.create(username="half", password_hash=None, role="user")
        raise RuntimeError("audit write failed")
    if isinstance(repos.db, SqlitePool):
        # One SQLite transaction: the account goes with the failure.
        assert repos.user_repo.get_by_username("half") is None
    with seat_taken(repos):
        repos.user_repo.create(username="next", password_hash=None, role="user")


def test_no_lock_off_private_deployments(
    repos: RepoBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_BOT_CLOUD", "1")
    for i in range(UNLICENSED_SEATS + 1):
        with seat_taken(repos):
            repos.user_repo.create(username=f"u{i}", password_hash=None, role="user")
