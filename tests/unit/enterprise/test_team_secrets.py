"""Team secrets: write-only values, set in the instance's environment, masked in tool output.

Runs on SQLite and, with ``OCTOP_TEST_DATABASE_URL``, on PostgreSQL (``repos`` fixture).
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from langchain_core.messages import ToolMessage
from langgraph.types import Command

from octop.infra.agents.middleware.team_secret_redact import redact_result
from octop.infra.db.services import RepoBundle
from octop.infra.enterprise import team_secrets
from octop.infra.errors import OctopError

VALUE = "sk-team-9f8e7d6c5b4a"
ACTOR = SimpleNamespace(username="ops")


@pytest.fixture(autouse=True)
def _clean_environment() -> Iterator[None]:
    yield
    with team_secrets._lock:
        for name in list(team_secrets._applied):
            os.environ.pop(name, None)
        team_secrets._applied.clear()


def _services(repos: RepoBundle) -> SimpleNamespace:
    return SimpleNamespace(secret_repo=repos.secret_repo, audit_repo=repos.audit_repo)


def test_values_are_sealed_listed_by_name_and_reach_the_environment(repos: RepoBundle) -> None:
    services = _services(repos)
    team_secrets.set_secret(services, ACTOR, "CRM_API_KEY", VALUE)

    assert [s.name for s in team_secrets.list_secrets(repos.secret_repo)] == ["CRM_API_KEY"]
    stored = repos.secret_repo.get("team_secret:CRM_API_KEY")
    assert stored is not None and VALUE.encode() not in stored
    assert os.environ["CRM_API_KEY"] == VALUE

    with repos.db.connect() as conn:
        audit = [dict(r) for r in conn.execute("SELECT action, target, payload FROM audit_log")]
    assert {"action": "security.team_secret.set", "target": "CRM_API_KEY"}.items() <= audit[
        0
    ].items()
    assert all(VALUE not in str(row) for row in audit)

    team_secrets.set_secret(services, ACTOR, "CRM_API_KEY", VALUE + "-2")
    assert os.environ["CRM_API_KEY"] == VALUE + "-2"

    team_secrets.delete_secret(services, ACTOR, "CRM_API_KEY")
    assert "CRM_API_KEY" not in os.environ
    assert team_secrets.list_secrets(repos.secret_repo) == []
    with pytest.raises(OctopError):
        team_secrets.delete_secret(services, ACTOR, "CRM_API_KEY")


def test_listing_matches_the_prefix_exactly(repos: RepoBundle) -> None:
    # The Fernet key row and look-alike keys are never listed; "_" is not a wildcard.
    team_secrets.set_secret(_services(repos), ACTOR, "ERP_TOKEN", VALUE)
    repos.secret_repo.put("team_secretXOTHER", b"x")
    repos.secret_repo.put("TEAM_SECRET:UPPER", b"x")
    assert [s.name for s in team_secrets.list_secrets(repos.secret_repo)] == ["ERP_TOKEN"]


@pytest.mark.parametrize(
    "name",
    ["lower_case", "A", "1ABC", "OCTOP_HOME", "PATH", "LD_PRELOAD", "HTTPS_PROXY", "PYTHONPATH"],
)
def test_bad_and_reserved_names_are_refused(repos: RepoBundle, name: str) -> None:
    with pytest.raises(OctopError):
        team_secrets.set_secret(_services(repos), ACTOR, name, VALUE)
    assert team_secrets.list_secrets(repos.secret_repo) == []


def test_a_name_the_instance_already_sets_is_refused(
    repos: RepoBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("VENDOR_KEY", "from-the-instance")
    with pytest.raises(OctopError):
        team_secrets.set_secret(_services(repos), ACTOR, "VENDOR_KEY", VALUE)
    assert os.environ["VENDOR_KEY"] == "from-the-instance"


def test_a_value_that_cannot_be_opened_is_skipped(repos: RepoBundle) -> None:
    team_secrets.set_secret(_services(repos), ACTOR, "GOOD_KEY", VALUE)
    repos.secret_repo.put("team_secret:BROKEN_KEY", b"not-a-fernet-token")
    team_secrets.apply(repos.secret_repo)
    assert os.environ["GOOD_KEY"] == VALUE
    assert "BROKEN_KEY" not in os.environ


def test_tool_output_is_masked(repos: RepoBundle) -> None:
    services = _services(repos)
    msg = ToolMessage(content=f"token={VALUE}\n", tool_call_id="t1", name="execute")
    assert redact_result(msg) is msg  # nothing set: untouched

    team_secrets.set_secret(services, ACTOR, "CRM_API_KEY", VALUE)
    team_secrets.set_secret(services, ACTOR, "PIN_CODE", "1234")  # too short to mask
    masked = redact_result(msg)
    assert isinstance(masked, ToolMessage)
    assert VALUE not in str(masked.content)
    assert "[team secret CRM_API_KEY]" in str(masked.content)
    assert team_secrets.mask("pin 1234") == "pin 1234"

    blocks = ToolMessage(content=[{"type": "text", "text": VALUE}], tool_call_id="t2")
    out = redact_result(blocks)
    assert isinstance(out, ToolMessage) and VALUE not in str(out.content)

    command = Command(update={"messages": [msg], "files": {}})
    out_cmd = redact_result(command)
    assert isinstance(out_cmd, Command)
    assert VALUE not in str(out_cmd.update["messages"][0].content)
    assert out_cmd.update["files"] == {}


def test_boot_loads_only_on_an_enterprise_instance(
    repos: RepoBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    team_secrets.set_secret(_services(repos), ACTOR, "CRM_API_KEY", VALUE)
    os.environ.pop("CRM_API_KEY")
    team_secrets._applied.clear()

    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE", raising=False)
    team_secrets.apply_at_boot(repos.secret_repo)
    assert "CRM_API_KEY" not in os.environ

    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    team_secrets.apply_at_boot(repos.secret_repo)
    assert os.environ["CRM_API_KEY"] == VALUE
