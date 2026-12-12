"""Per-turn (account / room) agents still distill their conversation into memory."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from octop.config import OctopConfig
from octop.infra.agents.memory.turn_extraction import (
    MAX_SESSIONS_PER_JOB,
    ExtractionJobs,
    ExtractSchedule,
    ParkedTurnAgents,
    PendingExtraction,
    extraction_schedule,
    host_driven_extraction,
    pending_extraction,
    turn_session_id,
)
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.utils.paths import PathLayout


class FakeAgent:
    """Stands in for HarnessAgent: records extraction and close calls."""

    instances: list["FakeAgent"] = []

    def __init__(self, config=None, **_kwargs):
        self.config = config
        if config is not None:
            # Skips the built-in skill sync, which needs a real workspace.
            config.managed_runner = "test"
        self.extracted: list[tuple[str, bool]] = []
        self.closed = False
        FakeAgent.instances.append(self)

    async def stream(self, request):
        yield {"type": "token", "content": "ok"}

    async def call(self, request):
        return {"result": "ok"}

    def end_session(self, session_id, *, background=True):
        self.extracted.append((session_id, background))

    def cancel(self, thread_id):
        pass

    async def aclose(self):
        self.closed = True


class FakeAccount:
    """A Lynxce account selection: every turn builds and closes its own agent."""

    def harness_config(self, config, services, bot_id):
        return config

    def request(self, request):
        return request


@pytest.fixture
def manager(tmp_path, monkeypatch):
    from octop.infra.agents import manager as manager_module
    from octop.infra.agents.manager import AgentManager

    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    services = build_shared_services(db=pool, paths=PathLayout(tmp_path), config=OctopConfig())
    uid = services.user_repo.create(username="owner", role="user")
    services.agent_repo.create(
        agent_id="a",
        user_id=uid,
        name="Chief",
        config_json=json.dumps({"memory": {"extract_idle_seconds": 0.05}}),
    )
    FakeAgent.instances = []
    monkeypatch.setattr(manager_module, "HarnessAgent", FakeAgent)
    mgr = AgentManager(repos=services.repos, paths=services.paths)
    mgr._harness_manager = SimpleNamespace(shared_factory=None)
    yield mgr, uid
    pool.close()


async def _turn(mgr, uid, thread="T"):
    request = {"thread_id": thread, "user": str(uid)}
    return [
        chunk async for chunk in mgr._run_in_bot_room("a", None, request, account=FakeAccount())
    ]


@pytest.mark.asyncio
async def test_account_turn_extracts_after_the_conversation_goes_quiet(manager):
    mgr, uid = manager
    assert await _turn(mgr, uid) == [{"type": "token", "content": "ok"}]
    agent = FakeAgent.instances[0]
    # The harness timer would die with the agent; the host owns the timing.
    assert agent.config.memory_extract_idle_seconds > 24 * 3600
    assert agent.config.memory_extract_trigger_mode == "idle"
    assert not agent.closed and agent.extracted == []

    await asyncio.sleep(0.3)
    assert agent.extracted == [("T", False)]
    assert agent.closed
    assert len(mgr._parked_turn_agents) == 0


@pytest.mark.asyncio
async def test_next_turn_replaces_the_parked_agent_without_extracting_twice(manager):
    mgr, uid = manager
    await _turn(mgr, uid)
    await _turn(mgr, uid)
    first, second = FakeAgent.instances
    assert first.closed and first.extracted == []
    assert not second.closed

    await asyncio.sleep(0.3)
    assert second.extracted == [("T", False)] and second.closed


@pytest.mark.asyncio
async def test_stopping_the_expert_closes_parked_agents_without_extracting(manager):
    mgr, uid = manager
    await _turn(mgr, uid)
    await mgr._parked_turn_agents.close("a")
    agent = FakeAgent.instances[0]
    assert agent.closed and agent.extracted == []


@pytest.mark.asyncio
async def test_memory_off_closes_the_turn_agent_immediately(manager):
    mgr, uid = manager
    mgr._repos.agent_repo.update_config(
        "a", config_json=json.dumps({"memory": {"memory_enabled": False}})
    )
    await _turn(mgr, uid)
    assert FakeAgent.instances[0].closed
    assert len(mgr._parked_turn_agents) == 0


def test_extraction_schedule_follows_the_memory_settings():
    on = SimpleNamespace(
        memory_enabled=True,
        memory_capture_enabled=True,
        memory_extract_on_session_end=True,
        memory_extract_idle_seconds=120.0,
        memory_extract_interval_seconds=900.0,
    )
    assert extraction_schedule(on) == ExtractSchedule(120.0)
    for field in ("memory_enabled", "memory_capture_enabled", "memory_extract_on_session_end"):
        assert extraction_schedule(SimpleNamespace(**{**vars(on), field: False})) is None
    assert extraction_schedule(
        SimpleNamespace(**{**vars(on), "memory_extract_idle_seconds": 0})
    ) == ExtractSchedule(300.0)
    interval = SimpleNamespace(**{**vars(on), "memory_extract_trigger_mode": "interval"})
    assert extraction_schedule(interval) == ExtractSchedule(900.0, fixed=True)


def test_host_driven_extraction_keeps_end_session_working():
    from octop_harness.config import HarnessAgentConfig

    cfg = host_driven_extraction(
        HarnessAgentConfig(
            name="x", memory_extract_on_session_end=False, memory_extract_trigger_mode="interval"
        )
    )
    assert cfg.memory_extract_on_session_end is True
    assert cfg.memory_extract_trigger_mode == "idle"
    assert cfg.memory_extract_idle_seconds > 24 * 3600


def test_turn_session_prefers_an_explicit_session():
    assert turn_session_id({"thread_id": "T"}) == "T"
    assert turn_session_id({"thread_id": "T", "configurable": {"session_id": "S"}}) == "S"


class FakeMemory:
    def __init__(self, events, meta):
        self._events = events
        self._meta = meta

    def list_raw(self, limit):
        return self._events[:limit]

    def get_meta(self, key):
        return self._meta.get(key)


def _event(event_id, session, minutes):
    when = datetime(2026, 12, 1, tzinfo=UTC) + timedelta(minutes=minutes)
    return SimpleNamespace(id=event_id, session_id=session, timestamp=when)


def test_pending_extraction_skips_distilled_events_and_orders_oldest_first():
    memory = FakeMemory(
        [
            _event("n1", "new", 30),
            _event("o2", "old", 20),
            _event("d1", "done", 15),
            _event("o1", "old", 10),
            _event("x", None, 5),
        ],
        {
            "extracted_ids/v1/done": json.dumps(["d1"]),
            "extracted_ids/v1/old": json.dumps(["o1"]),
            "extracted_ids/v1/new": "not json",
        },
    )
    pending = pending_extraction(memory)
    assert pending.events == 2
    assert pending.sessions == ["old", "new"]
    assert pending.latest_at == datetime(2026, 12, 1, 0, 30, tzinfo=UTC).isoformat()


@pytest.mark.asyncio
async def test_extraction_job_reports_progress_and_closes_its_agent():
    jobs = ExtractionJobs()
    agent = FakeAgent()
    closed = []

    async def open_agent():
        async def close():
            closed.append(True)

        return agent, close

    sessions = [f"s{i}" for i in range(MAX_SESSIONS_PER_JOB + 2)]
    job = jobs.start("a", PendingExtraction(events=99, sessions=sessions), open_agent)
    assert job.phase == "running" and job.remaining_sessions == 2
    # A second click while running returns the same run.
    assert jobs.start("a", PendingExtraction(events=1, sessions=["z"]), open_agent) is job
    await jobs._tasks["a"]
    assert job.phase == "done"
    assert job.done_sessions == MAX_SESSIONS_PER_JOB
    assert [s for s, _ in agent.extracted] == sessions[:MAX_SESSIONS_PER_JOB]
    assert all(background is False for _, background in agent.extracted)
    assert closed == [True]


@pytest.mark.asyncio
async def test_extraction_job_failure_is_reported():
    jobs = ExtractionJobs()

    async def open_agent():
        raise RuntimeError("expert not running")

    job = jobs.start("a", PendingExtraction(events=1, sessions=["s"]), open_agent)
    await jobs._tasks["a"]
    assert job.phase == "failed"
    assert "expert not running" in (job.error or "")
    assert job.finished_at is not None


@pytest.mark.asyncio
async def test_parked_agent_extraction_failure_still_closes_it():
    parked = ParkedTurnAgents()

    class Broken(FakeAgent):
        def end_session(self, session_id, *, background=True):
            raise RuntimeError("boom")

    agent = Broken()
    parked.park(("a", "T"), agent, "T", ExtractSchedule(0.01))
    await asyncio.sleep(0.1)
    assert agent.closed and len(parked) == 0


@pytest.mark.asyncio
async def test_fixed_interval_extracts_on_schedule_while_the_conversation_goes_on(manager):
    mgr, uid = manager
    mgr._repos.agent_repo.update_config(
        "a",
        config_json=json.dumps(
            {"memory": {"extract_trigger_mode": "interval", "extract_interval_seconds": 0.3}}
        ),
    )
    await _turn(mgr, uid)
    await asyncio.sleep(0.2)
    # A new turn does not restart the wait, unlike idle mode.
    await _turn(mgr, uid)
    first, second = FakeAgent.instances
    assert first.closed and first.extracted == []
    await asyncio.sleep(0.2)
    assert second.extracted == [("T", False)] and second.closed

    # The interval starts again with the next turn after an extraction.
    await _turn(mgr, uid)
    third = FakeAgent.instances[2]
    await asyncio.sleep(0.15)
    assert third.extracted == []
    await asyncio.sleep(0.3)
    assert third.extracted == [("T", False)]


@pytest.mark.asyncio
async def test_idle_turn_drops_a_pending_fixed_interval():
    parked = ParkedTurnAgents()
    first, second = FakeAgent(), FakeAgent()
    parked.park(("a", "T"), first, "T", ExtractSchedule(0.05, fixed=True))
    await parked.take(("a", "T"))
    # The expert switched back to idle mode: its wait starts from this turn.
    parked.park(("a", "T"), second, "T", ExtractSchedule(0.3))
    await asyncio.sleep(0.15)
    assert second.extracted == []
    await parked.close()
