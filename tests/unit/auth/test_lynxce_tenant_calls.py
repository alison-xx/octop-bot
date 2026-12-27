"""Which Lynxce account calls the desktop may make with its signed-in session."""

from __future__ import annotations

import asyncio
import threading
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest

from octop.infra.auth import lynxce_cloud
from octop.infra.db.pool import PostgresPool
from octop.infra.errors import ErrorCode, OctopError


async def test_the_desktop_may_lift_its_own_keys_cap_but_not_bill_computers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lynxce_cloud, "bot_desktop_enabled", lambda: True)
    monkeypatch.setattr(lynxce_cloud, "bot_cloud_enabled", lambda: False)
    services = SimpleNamespace(
        db=SimpleNamespace(dialect="sqlite"),
        paths=SimpleNamespace(root=tmp_path),
        secret_repo=SimpleNamespace(get=lambda key: None),
    )

    async def call(method: str, path: str) -> ErrorCode:
        with pytest.raises(OctopError) as refused:
            await lynxce_cloud.tenant_call(services, 1, method, path, {})  # type: ignore[arg-type]
        return refused.value.code

    # Allowed through to the session (none is stored here).
    assert (
        await call("PATCH", "/api/user/personal-api-keys/key-1")
        == ErrorCode.BOT_CLOUD_ACCOUNT_REQUIRED
    )
    assert await call("POST", "/api/billing/octop-bot/compute/reserve") == ErrorCode.FORBIDDEN


async def test_an_account_call_finishes_while_every_default_thread_is_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Default threads can be waiting for a computer whose billing waits for this same lock:
    queueing behind them would be a deadlock (bot.lynxce.cn sign-in outage, 2026-12-26)."""
    monkeypatch.setattr(lynxce_cloud, "bot_cloud_enabled", lambda: True)
    granted = SimpleNamespace(fetchone=lambda: (True,))
    session = SimpleNamespace(execute=lambda *args: granted, close=lambda: None)
    monkeypatch.setattr(psycopg, "connect", lambda *args, **kwargs: session)
    pool: Any = PostgresPool.__new__(PostgresPool)
    pool._conninfo = ""
    pool._lock_slots = defaultdict(lambda: threading.BoundedSemaphore(1))
    services = SimpleNamespace(
        db=pool,
        paths=SimpleNamespace(root=tmp_path),
        secret_repo=SimpleNamespace(get=lambda key: None),
    )
    loop = asyncio.get_running_loop()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
    release = threading.Event()
    # Bounded, so the old deadlock fails this test instead of hanging it.
    blocked = loop.run_in_executor(None, release.wait, 8)
    try:
        with pytest.raises(OctopError) as refused:
            async with asyncio.timeout(5):
                await lynxce_cloud.tenant_call(
                    services,  # type: ignore[arg-type]
                    1,
                    "GET",
                    "/api/user/profile",
                )
    finally:
        release.set()
        await blocked
    assert refused.value.code == ErrorCode.BOT_CLOUD_ACCOUNT_REQUIRED
