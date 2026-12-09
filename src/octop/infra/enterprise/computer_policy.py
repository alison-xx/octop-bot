"""Company limits on members' cloud computers (``docs/octop-bot-enterprise.md`` §7.5).

``ComputerManager`` reads these whenever a computer starts or resumes (every Bot tool use, a
command, the screen) and on every reaper pass, so a stricter policy pauses running computers
within one pass. Admins and other editions get no extra limit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from octop.infra.enterprise import policies
from octop.infra.enterprise.policies import (
    COMPUTER_ALLOWED,
    COMPUTER_IDLE_PAUSE,
    COMPUTER_MAX_RUNNING,
    COMPUTER_MAX_SPEC,
)

SPECS = ("standard", "pro")


@dataclass(frozen=True)
class ComputerLimits:
    allowed: bool
    max_spec: str
    max_running: int | None
    """``None``: only the server's own per-account limit."""
    idle_seconds: float | None
    """``None``: the server's own idle pause."""

    def spec_allowed(self, spec: str) -> bool:
        return spec in SPECS and SPECS.index(spec) <= SPECS.index(self.max_spec)


NO_LIMITS = ComputerLimits(allowed=True, max_spec="pro", max_running=None, idle_seconds=None)
"""Off an enterprise instance."""


def limits(repos: Any, user_id: int) -> ComputerLimits:
    idle = policies.enforced(repos, user_id, COMPUTER_IDLE_PAUSE)
    return ComputerLimits(
        allowed=bool(policies.enforced(repos, user_id, COMPUTER_ALLOWED)),
        max_spec=str(policies.enforced(repos, user_id, COMPUTER_MAX_SPEC)),
        max_running=policies.enforced(repos, user_id, COMPUTER_MAX_RUNNING),
        idle_seconds=None if idle is None else idle * 60.0,
    )


# ---------------------------------------------------------------- admin console

MAX_BULK = 500


@dataclass(frozen=True)
class MemberComputer:
    agent_id: str
    bot_name: str
    user_id: int
    username: str
    state: str
    """running, paused, or none (set up but no instance now)."""
    spec: str
    running_since: float | None


def member_computers(repos: Any, manager: Any) -> list[MemberComputer]:
    """Every member's cloud computer; the operator's admin accounts are not members."""
    out: list[MemberComputer] = []
    users: dict[int, Any] = {}
    for record in manager.records():
        if record.user_id not in users:
            users[record.user_id] = repos.user_repo.get(record.user_id)
        user = users[record.user_id]
        bot = repos.agent_repo.get(record.agent_id)
        if user is None or user.role == "admin" or bot is None or bot.user_id != record.user_id:
            continue
        state = "running" if record.running else "paused" if record.instance_id else "none"
        out.append(
            MemberComputer(
                agent_id=record.agent_id,
                bot_name=bot.name,
                user_id=record.user_id,
                username=user.username,
                state=state,
                spec=record.spec,
                running_since=(record.started_at or record.running_since)
                if record.running
                else None,
            )
        )
    out.sort(key=lambda c: (c.state != "running", c.username, c.bot_name))
    return out


def bulk(
    repos: Any, manager: Any, action: str, agent_ids: list[str], *, actor: str
) -> tuple[list[str], list[str]]:
    """Pause or delete members' computers: (done, failed) agent ids, audited as one entry."""
    import json  # noqa: PLC0415

    from octop.infra.utils.audit_categories import SECURITY  # noqa: PLC0415

    members = {c.agent_id: c for c in member_computers(repos, manager)}
    done: list[str] = []
    failed: list[str] = []
    for agent_id in dict.fromkeys(agent_ids):
        computer = members.get(agent_id)
        if computer is None:
            failed.append(agent_id)
            continue
        try:
            if action == "pause":
                manager.pause(agent_id, computer.user_id)
            else:
                manager.discard(agent_id, computer.user_id)
        except Exception:  # noqa: BLE001 - reported back; the rest still run
            failed.append(agent_id)
            continue
        done.append(agent_id)
    repos.audit_repo.write(
        actor=actor,
        action=f"enterprise.computers.{action}",
        target=",".join(done)[:500],
        payload=json.dumps({"done": done, "failed": failed}),
        category=SECURITY,
    )
    return done, failed
