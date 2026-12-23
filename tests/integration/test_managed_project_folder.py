"""The folder an external agent's Bot works in: desktop only, owner only, never too broad."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from octop.infra.agents.acp.turn import acp_permission_mode
from octop.infra.agents.managed_project import project_folder_key
from octop.infra.agents.teams.file_target import DIR_KEY
from octop.infra.errors import ErrorCode, OctopError

BOT = "M1"
URL = f"/api/managed-agents/{BOT}/project-folder"


@pytest.fixture
def desktop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOP_DESKTOP_SHELL", "1")
    monkeypatch.setenv("OCTOP_DESKTOP_PRODUCT", "bot")


@pytest.fixture
def project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("work") / "app"


@pytest.fixture
def env(env_alice_bob_agent: Any, project: Path) -> Any:
    client, srv, alice, bob, aid = env_alice_bob_agent
    project.mkdir()
    repo = srv.services.agent_repo
    repo.create(
        agent_id=BOT,
        user_id=repo.get(aid).user_id,
        name="Codex",
        kind="managed",
        config_json=json.dumps({"managed_runner": "codex", "managed_permission_mode": "ask"}),
    )
    return client, srv, alice, bob, aid


async def _chosen(client: Any, headers: Any) -> str | None:
    r = await client.get(URL, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["path"]


async def test_owner_chooses_and_clears_a_folder(env: Any, desktop: None, project: Path) -> None:
    client, srv, alice, bob, aid = env
    real = str(project.resolve())
    before = srv.services.agent_repo.get(BOT).config_json
    r = await client.put(URL, headers=alice, json={"path": str(project)})
    assert (r.status_code, r.json()) == (200, {"path": real}), r.text
    assert await _chosen(client, alice) == real
    # Neither the permission nor the Bot's own workspace moves with it.
    assert srv.services.agent_repo.get(BOT).config_json == before

    assert (await client.get(URL, headers=bob)).status_code == 404
    assert (await client.put(URL, headers=bob, json={"path": None})).status_code == 404
    other = URL.replace(BOT, aid)
    assert (await client.put(other, headers=alice, json={"path": real})).status_code == 404

    r = await client.put(URL, headers=alice, json={"path": None})
    assert r.json() == {"path": None}
    assert await _chosen(client, alice) is None


async def test_deleting_the_bot_leaves_the_project(env: Any, desktop: None, project: Path) -> None:
    _client, srv, _alice, _bob, _aid = env
    (project / "main.py").write_text("print()", encoding="utf-8")
    registry = srv.app_runtime.agent_registry
    await registry.set_managed_project_dir(BOT, str(project))
    await registry.delete(BOT)
    assert (project / "main.py").is_file()
    assert srv.services.settings_repo.get(project_folder_key(BOT)) is None


async def test_refuses_broad_private_and_missing_folders(
    env: Any, desktop: None, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, srv, alice, _bob, _aid = env
    home = project.parent / "home"
    (home / ".ssh").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    (project / "file.txt").write_text("x", encoding="utf-8")
    for bad in (
        project.anchor,
        home,
        home.parent,
        home / ".ssh",
        project / "missing",
        project / "file.txt",
        srv.paths.root,
        srv.paths.root / "agents",
        "relative/app",
    ):
        r = await client.put(URL, headers=alice, json={"path": str(bad)})
        assert r.status_code == 409, (bad, r.text)
        assert r.json()["error"]["code"] == ErrorCode.ACP_PROJECT_FOLDER_UNAVAILABLE
    assert await _chosen(client, alice) is None


async def test_closed_outside_the_desktop_app(
    env: Any, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _srv, alice, _bob, _aid = env
    body = {"path": str(project)}
    assert (await client.put(URL, headers=alice, json=body)).status_code == 403
    monkeypatch.setenv("OCTOP_DESKTOP_SHELL", "1")
    monkeypatch.setenv("OCTOP_DESKTOP_PRODUCT", "bot")
    monkeypatch.setenv("OCTOP_BOT_CLOUD", "1")
    assert (await client.put(URL, headers=alice, json=body)).status_code == 403


async def test_only_the_owners_direct_chat_runs_there(
    env: Any, desktop: None, project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, srv, alice, _bob, _aid = env
    registry = srv.app_runtime.agent_registry
    repos = srv.services
    owner = repos.agent_repo.get(BOT).user_id
    other = next(u.id for u in repos.user_repo.list() if u.id != owner)
    await registry.set_managed_project_dir(BOT, str(project))
    for thread, user, channel in (
        ("mine", owner, "dashboard"),
        ("theirs", other, "dashboard"),
        ("room", owner, "octop_bot_group"),
        ("im", owner, "telegram"),
    ):
        repos.thread_repo.insert(
            thread_id=thread,
            agent_id=BOT,
            user_id=user,
            channel_type=channel,
            session_key=thread,
        )

    def folder(thread: str, configurable: dict[str, Any] | None = None) -> str | None:
        request = {"configurable": configurable or {}}
        return registry._managed_turn(BOT, thread, request).project_dir

    request: dict[str, Any] = {"configurable": {"locale": "en", "acp_prompt_note": "First."}}
    real = str(project.resolve())
    assert registry._managed_turn(BOT, "mine", request).project_dir == real
    assert request["configurable"]["acp_prompt_note"].startswith("First.\n")
    assert real in request["configurable"]["acp_prompt_note"]
    assert [folder(name) for name in ("theirs", "room", "im", "unknown")] == [None] * 4
    assert folder("mine", {DIR_KEY: "/team"}) is None

    # Moved since: say so instead of quietly working somewhere else.
    project.rmdir()
    with pytest.raises(OctopError) as raised:
        folder("mine")
    assert raised.value.code is ErrorCode.ACP_PROJECT_FOLDER_UNAVAILABLE

    monkeypatch.delenv("OCTOP_DESKTOP_SHELL")
    assert folder("mine") is None


async def test_a_new_folder_asks_again_in_existing_chats(
    env: Any, desktop: None, project: Path
) -> None:
    _client, srv, _alice, _bob, _aid = env
    registry = srv.app_runtime.agent_registry
    threads = srv.services.thread_repo
    threads.insert(
        thread_id="mine",
        agent_id=BOT,
        user_id=srv.services.agent_repo.get(BOT).user_id,
        channel_type="dashboard",
        session_key="mine",
    )

    def allow_everything() -> None:
        registry._hitl_session_store.set("mine", {"mode": "allow_all"})
        threads.update_composer("mine", conversation_mode="bypassPermissions")

    def permission() -> str:
        return acp_permission_mode(registry, {"thread_id": "mine"}, BOT)

    allow_everything()
    assert permission() == "yolo"
    await registry.set_managed_project_dir(BOT, str(project))
    assert permission() == "ask"
    assert threads.get("mine").conversation_mode is None

    # Choosing the same folder again keeps what was allowed in it.
    allow_everything()
    await registry.set_managed_project_dir(BOT, str(project))
    assert permission() == "yolo"
