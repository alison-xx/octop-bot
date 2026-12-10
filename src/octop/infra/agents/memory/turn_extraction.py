"""Memory extraction for experts that run on a per-turn harness agent.

Bot turns billed to a Lynxce account, and turns in a Bot room, build a fresh
``HarnessAgent`` for every turn and close it as soon as the turn ends. The
harness arms its idle-extraction timer on that agent; closing the agent
cancels the timer, so the conversation is captured but never distilled.

``ParkedTurnAgents`` keeps such an agent after its turn and runs extraction
once the conversation has been quiet for the configured idle window. The next
turn on the same conversation closes the parked agent instead; its own agent
is parked in turn and extracts every event not yet distilled. In fixed-interval
mode a new turn does not restart the wait: extraction runs one interval after
the first turn still waiting for it, even while the conversation goes on.

``ExtractionJobs`` runs extraction on demand, for conversations captured
before this fix or while waiting for the idle window is not wanted.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any

logger = logging.getLogger(__name__)

# octop-memory persists, per session, the ids of the raw events it already
# distilled under this meta key (``MemoryRuntime._persist_seen_ids``).
_EXTRACTED_IDS_META_PREFIX = "extracted_ids/v1/"
_RAW_SCAN_LIMIT = 20_000
# The parked agent decides when to extract; the harness timer must not fire first.
_HARNESS_TIMER_OFF_SECONDS = 30 * 24 * 3600.0
MAX_SESSIONS_PER_JOB = 50


@dataclass(frozen=True)
class ExtractSchedule:
    """When a per-turn agent extracts: after *seconds* of quiet, or every *seconds* (fixed)."""

    seconds: float
    fixed: bool = False


def extraction_schedule(config: Any) -> ExtractSchedule | None:
    """The expert's extraction timing, or ``None`` when extraction is off."""
    if not getattr(config, "memory_enabled", True):
        return None
    if not getattr(config, "memory_capture_enabled", True):
        return None
    if not getattr(config, "memory_extract_on_session_end", True):
        return None
    if getattr(config, "memory_extract_trigger_mode", "idle") == "interval":
        return ExtractSchedule(
            _positive(getattr(config, "memory_extract_interval_seconds", None), 21600.0),
            fixed=True,
        )
    return ExtractSchedule(_positive(getattr(config, "memory_extract_idle_seconds", None), 300.0))


def _positive(value: Any, default: float) -> float:
    if not isinstance(value, int | float) or isinstance(value, bool) or value <= 0:
        return default
    return float(value)


def host_driven_extraction(config: Any) -> Any:
    """Return *config* with the harness's own extraction timers switched off.

    ``HarnessAgent.end_session`` still runs extraction; only the automatic
    timers are neutralised so the host decides when it happens.
    """
    return replace(
        config,
        memory_extract_on_session_end=True,
        memory_extract_trigger_mode="idle",
        memory_extract_idle_seconds=_HARNESS_TIMER_OFF_SECONDS,
    )


def turn_session_id(request: dict[str, Any]) -> str:
    """The memory session a turn is captured under (the harness falls back to the thread)."""
    configurable = request.get("configurable") or {}
    session = configurable.get("session_id") if isinstance(configurable, dict) else None
    return str(session or request.get("thread_id") or "")


@dataclass(frozen=True)
class PendingExtraction:
    """Raw events that octop-memory has not distilled yet."""

    events: int
    sessions: list[str]
    latest_at: str | None = None


def pending_extraction(memory: Any) -> PendingExtraction:
    """Count captured events per session that have not been extracted yet.

    Sessions are ordered oldest first. Events without a session cannot be
    extracted by the host lifecycle and are left out.
    """
    events = memory.list_raw(limit=_RAW_SCAN_LIMIT)
    by_session: dict[str, list[Any]] = {}
    for event in events:
        session = getattr(event, "session_id", None)
        if session:
            by_session.setdefault(str(session), []).append(event)
    pending: list[tuple[str, str]] = []
    total = 0
    latest: str | None = None
    for session, rows in by_session.items():
        seen = _extracted_ids(memory, session)
        fresh = [row for row in rows if getattr(row, "id", None) not in seen]
        if not fresh:
            continue
        total += len(fresh)
        newest = max(_timestamp(row) for row in fresh)
        oldest = min(_timestamp(row) for row in fresh)
        pending.append((oldest, session))
        if latest is None or newest > latest:
            latest = newest
    pending.sort()
    return PendingExtraction(
        events=total, sessions=[session for _, session in pending], latest_at=latest or None
    )


def _timestamp(event: Any) -> str:
    value = getattr(event, "timestamp", None)
    if value is None:
        return ""
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _extracted_ids(memory: Any, session: str) -> set[str]:
    try:
        raw = memory.get_meta(f"{_EXTRACTED_IDS_META_PREFIX}{session}")
    except Exception:  # noqa: BLE001 - a missing cursor only means "not extracted yet"
        logger.debug("memory extraction cursor unreadable session=%s", session, exc_info=True)
        return set()
    if not raw:
        return set()
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return set()
    return {item for item in data if isinstance(item, str)} if isinstance(data, list) else set()


@dataclass
class _Parked:
    agent: Any
    session_id: str
    task: asyncio.Task[None] | None = None
    extracting: bool = False
    closed: bool = False


class ParkedTurnAgents:
    """Per-turn agents kept until their conversation goes quiet, then extracted and closed."""

    def __init__(self) -> None:
        self._parked: dict[tuple[str, str], _Parked] = {}
        # Fixed-interval mode: when each conversation's next extraction is due (loop time).
        self._due: dict[tuple[str, str], float] = {}

    def __len__(self) -> int:
        return len(self._parked)

    def park(
        self, key: tuple[str, str], agent: Any, session_id: str, schedule: ExtractSchedule
    ) -> None:
        """Keep *agent* and extract *session_id* when *schedule* says so."""
        delay = schedule.seconds
        if schedule.fixed:
            now = asyncio.get_running_loop().time()
            delay = max(0.0, self._due.setdefault(key, now + schedule.seconds) - now)
        else:
            self._due.pop(key, None)
        entry = _Parked(agent=agent, session_id=session_id)
        self._parked[key] = entry
        entry.task = asyncio.create_task(
            self._extract_when_quiet(key, entry, delay),
            name=f"memory-idle-extract:{key[0]}",
        )

    async def take(self, key: tuple[str, str]) -> None:
        """A new turn continues this conversation: drop the parked agent without extracting.

        An extraction that already started is left to finish and close its agent.
        """
        entry = self._parked.get(key)
        if entry is None or entry.extracting:
            return
        self._parked.pop(key, None)
        await self._cancel(entry)

    async def close(self, agent_id: str | None = None) -> None:
        """Close parked agents (all, or one expert's) without waiting for the idle window."""
        keys = [key for key in self._parked if agent_id is None or key[0] == agent_id]
        entries = [self._parked.pop(key) for key in keys]
        for key in [key for key in self._due if agent_id is None or key[0] == agent_id]:
            self._due.pop(key, None)
        for entry in entries:
            await self._cancel(entry)

    async def _cancel(self, entry: _Parked) -> None:
        task = entry.task
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        # A task cancelled before it first ran never reaches its own cleanup.
        await self._close_agent(entry)

    async def _close_agent(self, entry: _Parked) -> None:
        if entry.closed:
            return
        entry.closed = True
        try:
            await entry.agent.aclose()
        except Exception:
            logger.warning("closing parked turn agent failed", exc_info=True)

    async def _extract_when_quiet(self, key: tuple[str, str], entry: _Parked, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            entry.extracting = True
            # Turns from now on wait for the next interval.
            self._due.pop(key, None)
            await asyncio.to_thread(entry.agent.end_session, entry.session_id, background=False)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning(
                "memory idle extraction failed agent=%s session=%s",
                key[0],
                entry.session_id,
                exc_info=True,
            )
        finally:
            if self._parked.get(key) is entry:
                self._parked.pop(key, None)
            await self._close_agent(entry)


@dataclass
class ExtractionJob:
    """Progress of one on-demand extraction run for an expert."""

    agent_id: str
    total_sessions: int
    total_events: int
    done_sessions: int = 0
    phase: str = "running"  # running | done | failed
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    remaining_sessions: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "total_sessions": self.total_sessions,
            "done_sessions": self.done_sessions,
            "total_events": self.total_events,
            "remaining_sessions": self.remaining_sessions,
            "error": self.error,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


AgentFactory = Callable[[], Awaitable[tuple[Any, Callable[[], Awaitable[None]]]]]


class ExtractionJobs:
    """In-process on-demand extraction runs, one at a time per expert."""

    def __init__(self) -> None:
        self._jobs: dict[str, ExtractionJob] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def get(self, agent_id: str) -> ExtractionJob | None:
        return self._jobs.get(agent_id)

    def running(self, agent_id: str) -> bool:
        task = self._tasks.get(agent_id)
        return task is not None and not task.done()

    def start(
        self,
        agent_id: str,
        pending: PendingExtraction,
        open_agent: AgentFactory,
    ) -> ExtractionJob:
        """Extract the oldest pending sessions in the background; returns the live job."""
        if self.running(agent_id):
            return self._jobs[agent_id]
        sessions = pending.sessions[:MAX_SESSIONS_PER_JOB]
        job = ExtractionJob(
            agent_id=agent_id,
            total_sessions=len(sessions),
            total_events=pending.events,
            remaining_sessions=len(pending.sessions) - len(sessions),
        )
        self._jobs[agent_id] = job
        self._tasks[agent_id] = asyncio.create_task(
            self._run(job, sessions, open_agent), name=f"memory-extract:{agent_id}"
        )
        return job

    async def close(self) -> None:
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task
        self._tasks.clear()

    async def _run(
        self, job: ExtractionJob, sessions: Iterable[str], open_agent: AgentFactory
    ) -> None:
        close: Callable[[], Awaitable[None]] | None = None
        try:
            agent, close = await open_agent()
            for session in sessions:
                await asyncio.to_thread(agent.end_session, session, background=False)
                job.done_sessions += 1
            job.phase = "done"
        except asyncio.CancelledError:
            job.phase = "failed"
            job.error = "cancelled"
            raise
        except Exception as exc:
            logger.warning("memory extraction job failed agent=%s", job.agent_id, exc_info=True)
            job.phase = "failed"
            job.error = f"{type(exc).__name__}: {exc}"
        finally:
            job.finished_at = time.time()
            if close is not None:
                try:
                    await close()
                except Exception:
                    logger.warning("closing extraction agent failed", exc_info=True)
