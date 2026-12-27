"""A Bot's cloud computer: started on first use, paused when idle, billed by the minute."""

from __future__ import annotations

import base64
import io
import shlex
import subprocess
import sys
import threading
import zipfile
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from octop.infra.cloud.computers import driver as ags
from octop.infra.cloud.computers import driver as driver_module
from octop.infra.cloud.computers import manager as computers
from octop.infra.cloud.computers.backend import CloudComputer
from octop.infra.cloud.computers.driver import WORKSPACE, AgsConfig, State, state_of
from octop.infra.errors import ErrorCode, OctopError


class Settings:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def get(self, key: str) -> str | None:
        return self.data.get(key)

    def set(self, key: str, value: str) -> None:
        self.data[key] = value

    def with_prefix(self, prefix: str) -> dict[str, str]:
        return {k: v for k, v in self.data.items() if k.startswith(prefix)}

    def delete(self, key: str) -> None:
        self.data.pop(key, None)


class Agents:
    def __init__(self) -> None:
        self.deleted: set[str] = set()
        self.shadows: list[Any] = []

    def get(self, agent_id: str) -> object | None:
        return None if agent_id in self.deleted else object()

    def list_shadows(self, user_id: int | None = None) -> list[Any]:
        return [s for s in self.shadows if s.agent_id not in self.deleted]

    def delete(self, agent_id: str) -> None:
        self.deleted.add(agent_id)


class Services:
    def __init__(self) -> None:
        self.settings_repo = Settings()
        self.agent_repo = Agents()


class Driver:
    def __init__(self) -> None:
        self.states: dict[str, State] = {}
        self.calls: list[tuple[str, str]] = []
        self.files: dict[str, bytes] = {}
        self.fail_start = False
        # AGS account quota: at most this many running at once (None: unlimited).
        self.capacity: int | None = None
        self.broken: set[str] = set()
        self.readied: list[str] = []
        self.clipboard = ""
        self.stopped: dict[str, float] = {}

        self.listed: list[driver_module.Instance] = []
        self.commands: list[str] = []
        self.mtimes: dict[str, float] = {}
        self.clock = 0.0

        # A billed disk that outlives a pause (CVM); 0 like AGS unless a test sets it.
        self.disk_size = 0

    def start(self, *, spec: str, labels: Mapping[str, str]) -> str:
        if self.fail_start:
            raise RuntimeError("no capacity")
        self._check_capacity()
        instance = f"ins-{len(self.states) + 1}"
        self.states[instance] = "running"
        self.calls.append(("start", labels["octop-bot"]))
        return instance

    def _check_capacity(self) -> None:
        from tencentcloud.common.exception.tencent_cloud_sdk_exception import (
            TencentCloudSDKException,
        )

        running = sum(1 for state in self.states.values() if state == "running")
        if self.capacity is not None and running >= self.capacity:
            raise TencentCloudSDKException("LimitExceeded.SandboxInstance", "quota", "req")

    def resume(self, instance_id: str) -> None:
        self._check_capacity()
        self.states[instance_id] = "running"
        self.calls.append(("resume", instance_id))

    def pause(self, instance_id: str) -> None:
        self.states[instance_id] = "paused"
        self.calls.append(("pause", instance_id))

    def stop(self, instance_id: str) -> None:
        self.states[instance_id] = "gone"
        self.calls.append(("stop", instance_id))

    def wait_ready(self, instance_id: str, timeout: float = 90.0) -> None:
        self.readied.append(instance_id)

    def state(self, instance_id: str) -> State:
        if instance_id in self.broken:
            raise RuntimeError("provider error")
        return self.states.get(instance_id, "gone")

    def stopped_at(self, instance_id: str) -> float | None:
        return self.stopped.get(instance_id)

    def instances(self) -> list[driver_module.Instance]:
        return self.listed

    def run(self, instance_id: str, command: str, timeout: int) -> tuple[int, str]:
        assert self.states[instance_id] == "running"
        self.commands.append(command)
        if "find generated outbound" in command:  # the deliverables listing
            lines = [
                f"{len(data)} {self.mtimes.get(path, 1.0)} {path[len(WORKSPACE) + 1 :]}"
                for path, data in self.files.items()
                if path.startswith((f"{WORKSPACE}/generated/", f"{WORKSPACE}/outbound/"))
            ]
            return 0, "\n".join(lines)
        if command.startswith("make "):  # a command that leaves a deliverable behind
            target = f"{WORKSPACE}/generated/{command.split()[1]}"
            self.write(instance_id, target, b"made on the computer")
        return 0, f"ran {command}"

    def write(self, instance_id: str, path: str, data: bytes) -> None:
        self.files[path] = data
        self.clock += 1
        self.mtimes[path] = self.clock

    def read(self, instance_id: str, path: str) -> bytes | None:
        return self.files.get(path)

    def screen(self, instance_id: str) -> tuple[str, dict[str, str]]:
        return f"wss://6080-{instance_id}.test/websockify", {"X-Access-Token": "t"}

    def paste_text(self, instance_id: str, text: str) -> None:
        self.clipboard = text

    def read_clipboard(self, instance_id: str) -> str:
        return self.clipboard

    def disk_gb(self, instance_id: str) -> int:
        return self.disk_size


class Billing:
    def __init__(self) -> None:
        self.reserved: list[int] = []
        self.settled: list[tuple[str, int]] = []
        self.broke = False
        self.settle_down = False
        self.settle_refused = False
        self.disks: list[tuple[str, str, int]] = []
        self.disk_down = False

    def charge_disk(self, record: Any, day: str, size_gb: int) -> None:
        if self.disk_down:
            raise computers.DiskBalanceInsufficient.localized(ErrorCode.BOT_CLOUD_CREDITS_REQUIRED)
        self.disks.append((record.agent_id, day, size_gb))

    def reserve(self, record: Any, minutes: int) -> computers.Reservation:
        if self.broke:
            raise OctopError.localized(ErrorCode.BOT_CLOUD_CREDITS_REQUIRED)
        self.reserved.append(minutes)
        return computers.Reservation(f"r{len(self.reserved)}", minutes)

    def settle(self, record: Any, reservation: computers.Reservation, used: int) -> None:
        if self.settle_down:
            raise RuntimeError("Lynxce unavailable")
        if self.settle_refused:
            raise OctopError.localized(ErrorCode.NOT_FOUND)
        self.settled.append((reservation.id, used))


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def setup(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[computers.ComputerManager, Driver, Billing, Clock]:
    monkeypatch.setattr(computers.ComputerManager, "_start_reaper", lambda self: None)
    driver, billing, clock = Driver(), Billing(), Clock()
    manager = computers.ComputerManager(Services(), driver, billing=billing, clock=clock)  # type: ignore[arg-type]
    return manager, driver, billing, clock


def test_first_use_starts_and_pays_for_a_chunk(setup: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1")
    assert computer.execute("ls").output == "ran ls"
    assert driver.calls == [("start", "bot1")]
    assert billing.reserved == [computers.CHUNK_MINUTES]
    # Still running: no second start, no second charge.
    computer.execute("pwd")
    assert driver.calls == [("start", "bot1")] and billing.reserved == [5]


def test_idle_computers_pause_and_settle_by_the_second(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    clock.now += 3 * 60
    manager.tick()  # the first chunk still covers it
    assert driver.calls == [("start", "bot1")] and billing.reserved == [5]
    clock.now += 60
    manager.tick()  # a minute before it runs out, the next chunk is bought
    assert billing.reserved == [5, 5]
    clock.now += computers.IDLE_PAUSE_SECONDS - 4 * 60
    manager.tick()
    assert driver.calls[-1] == ("pause", "ins-1")
    # Ten minutes of running, settled chunk by chunk.
    assert billing.settled == [("r1", 300), ("r2", 300)]


def test_a_paused_computer_resumes_with_its_files(setup: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1")
    computer.upload_files([("/root/notes.md", b"hi")])
    manager.pause("bot1", 7)
    clock.now += 60
    assert computer.download_files(["/root/notes.md"])[0].content == b"hi"
    assert driver.calls == [("start", "bot1"), ("pause", "ins-1"), ("resume", "ins-1")]
    # Both the start and the resume waited for the desktop to come up.
    assert driver.readied == ["ins-1", "ins-1"]
    assert computer.download_files(["/missing"])[0].error == "file_not_found"
    assert driver.files == {f"{WORKSPACE}/root/notes.md": b"hi"}


def test_the_agents_root_is_the_workspace_folder(setup: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1")
    assert computer._map_path("/") == WORKSPACE
    assert computer._map_path("SOUL.md") == f"{WORKSPACE}/SOUL.md"
    assert computer._map_path(f"{WORKSPACE}/a/b") == f"{WORKSPACE}/a/b"
    assert computer._map_path("/../../etc/passwd") == WORKSPACE
    assert computer._to_virtual_path(f"{WORKSPACE}/a/b.md") == "/a/b.md"
    assert computer._to_virtual_path(WORKSPACE) == "/"
    with pytest.raises(OSError):
        computer.delete_path("/")


def test_a_cloud_bot_is_rooted_at_its_workspace_so_the_model_never_sees_host_paths(
    setup: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from octop.infra.backend.resolver import resolve_agent_backend_spec

    manager, *_ = setup
    monkeypatch.setattr(computers, "_manager", manager)
    monkeypatch.delenv("OCTOP_FILE_STORE_BUCKET", raising=False)
    spec = {"type": "bot_cloud", "user_id": 7, "agent_id": "bot1"}
    computer = resolve_agent_backend_spec(spec, repo=None, workspace_dir=tmp_path)
    assert isinstance(computer, CloudComputer)
    # The harness shows a virtual backend's workspace relative to root_dir: "/" here.
    assert computer.virtual_mode and computer.root_dir == tmp_path


def test_commands_outlive_the_desktop_servers_request_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = AgsConfig.from_env(
        {"OCTOP_AGS_SECRET_ID": "id", "OCTOP_AGS_SECRET_KEY": "key", "OCTOP_AGS_TOOL": "t"}
    )
    assert config is not None
    scripts: list[str] = []
    replies = [ags._PENDING + "\n", "3\nout\nerr\n"]

    def execute(instance_id: str, script: str) -> str:
        scripts.append(script)
        return replies.pop(0)

    driver = ags.AgsDriver(config)
    monkeypatch.setattr(driver, "_execute", execute)
    assert driver.run("ins", "make build", 600) == (3, "out\nerr\n")
    # The first request launches it detached in the workspace; the second only waits.
    assert "setsid bash -c" in scripts[0] and f"cd {WORKSPACE}" in scripts[0]
    assert "make build" in scripts[0] and "setsid" not in scripts[1]

    replies[:] = [ags._PENDING, "partial"]
    clock = iter([0.0, 0.0, 10.0])
    monkeypatch.setattr(ags.time, "monotonic", lambda: next(clock))
    code, output = driver.run("ins", "sleep 999", 5)
    assert code == 124 and output.startswith("partial") and "timed out" in output
    assert "kill -KILL" in scripts[-1]


def test_busy_computers_buy_the_next_chunk_or_pause_without_credits(setup: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1")
    computer.execute("ls")
    clock.now += 4 * 60 + 30
    manager.touch("bot1", 7)
    manager.tick()
    assert billing.reserved == [5, 5]
    clock.now += 5 * 60
    manager.touch("bot1", 7)
    billing.broke = True
    manager.tick()
    assert driver.calls[-1] == ("pause", "ins-1")
    assert [used for _, used in billing.settled] == [300, 270]
    with pytest.raises(OctopError):
        computer.execute("ls")


def test_a_failed_start_refunds_the_chunk(setup: Any) -> None:
    manager, driver, billing, clock = setup
    driver.fail_start = True
    with pytest.raises(RuntimeError):
        CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    assert billing.settled == [("r1", 0)]


def test_out_of_capacity_pauses_the_longest_idle_computer_and_retries(setup: Any) -> None:
    manager, driver, billing, clock = setup
    driver.capacity = 2
    CloudComputer(manager, user_id=7, agent_id="old").execute("ls")
    clock.now += 60
    CloudComputer(manager, user_id=8, agent_id="recent").execute("ls")
    clock.now += computers.MAKE_ROOM_IDLE_SECONDS
    assert CloudComputer(manager, user_id=7, agent_id="new").execute("ls").output == "ran ls"
    # The longest-idle computer made room; the other keeps running.
    assert ("pause", "ins-1") in driver.calls
    assert manager.is_running("recent", 8) and manager.is_running("new", 7)
    assert not manager.is_running("old", 7)


def test_out_of_capacity_never_pauses_a_computer_in_use(setup: Any) -> None:
    manager, driver, billing, clock = setup
    driver.capacity = 1
    CloudComputer(manager, user_id=7, agent_id="busy").execute("ls")
    clock.now += 30  # acted on just now
    computer = CloudComputer(manager, user_id=9, agent_id="new")
    reply = computer.execute("ls")
    # The Bot is told plainly, and the reserved chunk is refunded.
    assert reply.exit_code == 1 and "no cloud computer is free" in reply.output
    assert billing.settled == [("r2", 0)]
    assert manager.is_running("busy", 7)
    with pytest.raises(OctopError) as refused:
        manager.ensure_running("new", 9)
    assert refused.value.code == ErrorCode.BOT_COMPUTER_BUSY


def test_capacity_errors_are_told_apart() -> None:
    from tencentcloud.common.exception.tencent_cloud_sdk_exception import (
        TencentCloudSDKException,
    )

    assert computers.capacity_full(TencentCloudSDKException("LimitExceeded.SandboxInstance"))
    assert computers.capacity_full(TencentCloudSDKException("LimitExceeded"))
    assert not computers.capacity_full(TencentCloudSDKException("RequestLimitExceeded"))
    assert not computers.capacity_full(TencentCloudSDKException("LimitExceeded.APIKeyQuota"))
    assert not computers.capacity_full(RuntimeError("no capacity"))
    # CVM: a type sold out in every zone, wrapped by the driver after the last zone.
    sold_out = TencentCloudSDKException("ResourcesSoldOut.SpecifiedInstanceType")
    try:
        raise RuntimeError("no zone has a SA9.LARGE8 available") from sold_out
    except RuntimeError as wrapped:
        assert computers.capacity_full(wrapped)
        assert computers.error_codes(wrapped) == ["ResourcesSoldOut.SpecifiedInstanceType"]
    assert computers.capacity_full(TencentCloudSDKException("LimitExceeded.InstanceQuota"))


def test_ags_config_and_states() -> None:
    assert AgsConfig.from_env({}) is None
    config = AgsConfig.from_env(
        {
            "OCTOP_AGS_SECRET_ID": "id",
            "OCTOP_AGS_SECRET_KEY": "key",
            "OCTOP_AGS_TOOL": "octop-bot-desktop",
        }
    )
    assert config is not None
    assert config.domain == "ap-guangzhou.tencentags.com"
    assert config.tools == {"standard": "octop-bot-desktop", "pro": "octop-bot-desktop"}
    assert config.timeout is None  # persistent tools take none
    assert state_of("RUNNING") == "running" and state_of("PAUSED") == "paused"
    assert state_of("STOPPED") == "gone" and state_of(None) == "gone"


def test_finished_chunks_are_settled_while_the_computer_keeps_running(setup: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1")
    computer.execute("ls")
    for _ in range(3):  # three busy minutes at a time
        clock.now += 3 * 60
        manager.touch("bot1", 7)
        manager.tick()
    # Nine minutes in: chunk one is used up and settled, chunk two is still running.
    assert billing.reserved == [5, 5, 5]
    assert billing.settled == [("r1", 300)]
    manager.pause("bot1", 7)
    assert billing.settled == [("r1", 300), ("r2", 240), ("r3", 0)]


def test_a_deleted_bots_computer_is_stopped_settled_and_forgotten(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    manager._services.agent_repo.deleted.add("bot1")
    clock.now += 60
    manager.tick()
    assert driver.calls[-1] == ("stop", "ins-1")
    assert billing.settled == [("r1", 60)]
    assert manager._services.settings_repo.with_prefix("octop_bot:computer:") == {}


def test_a_vanished_instance_closes_billing_and_starts_fresh(setup: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1")
    computer.execute("ls")
    driver.states["ins-1"] = "gone"  # stopped by its own timeout
    clock.now += 120
    manager.tick()
    assert billing.settled == [("r1", 120)]
    computer.execute("ls")
    assert driver.calls[-1] == ("start", "bot1")


def test_a_long_command_is_not_idle(setup: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    manager, driver, billing, clock = setup

    def slow(instance_id: str, command: str, timeout: int) -> tuple[int, str]:
        clock.now += computers.IDLE_PAUSE_SECONDS + 60
        manager.tick()  # the reaper runs while the command is still going
        return 0, "built"

    monkeypatch.setattr(driver, "run", slow)
    assert CloudComputer(manager, user_id=7, agent_id="bot1").execute("make").output == "built"
    assert ("pause", "ins-1") not in driver.calls


def test_a_stale_snapshot_never_renews_a_paused_computer(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    stale = manager.record("bot1", 7)
    manager.pause("bot1", 7)
    clock.now += 5 * 60
    manager._tick_one(stale, clock.now)
    assert billing.reserved == [5]


def test_one_broken_computer_does_not_hold_up_the_others(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    CloudComputer(manager, user_id=8, agent_id="bot2").execute("ls")
    driver.broken.add("ins-1")
    clock.now += 4 * 60 + 30
    manager.touch("bot2", 8)
    manager.tick()
    assert billing.reserved == [5, 5, 5]  # bot2 still bought its next chunk


def test_a_taken_over_computer_turns_the_bot_away_and_stays_awake(setup: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1")
    computer.execute("ls")
    manager.set_takeover("bot1", 7, True)
    blocked = computer.execute("rm -rf /tmp/x")
    assert blocked.exit_code == 1 and "taken over" in blocked.output
    # Files the Bot writes onto the computer wait too.
    assert computer.upload_files([("/notes.md", b"x")])[0].error == blocked.output
    for _ in range(int(computers.IDLE_PAUSE_SECONDS * 2 / 30)):
        clock.now += 30
        manager.viewing("bot1", 7)  # the open screen's heartbeat
        manager.tick()
    assert ("pause", "ins-1") not in driver.calls
    manager.set_takeover("bot1", 7, False)
    assert computer.execute("ls").exit_code == 0


def test_a_takeover_no_one_watches_goes_back_to_the_bot(setup: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1")
    computer.execute("ls")
    manager.set_takeover("bot1", 7, True)  # e.g. a phone took over, then left the page
    clock.now += computers.VIEWER_GRACE_SECONDS + 1
    assert not manager.taken_over("bot1", 7)
    assert computer.execute("ls").exit_code == 0
    manager.tick()
    assert manager.record("bot1", 7).takeover is False


def test_a_watched_screen_keeps_the_computer_running(setup: Any) -> None:
    manager, driver, billing, clock = setup
    manager.ensure_running("bot1", 7)
    url, headers = manager.screen("bot1", 7)
    assert url == "wss://6080-ins-1.test/websockify" and headers == {"X-Access-Token": "t"}
    clock.now += computers.IDLE_PAUSE_SECONDS + 10
    manager.viewing("bot1", 7)
    manager.tick()
    assert ("pause", "ins-1") not in driver.calls
    clock.now += computers.VIEWER_GRACE_SECONDS + computers.IDLE_PAUSE_SECONDS
    manager.tick()
    assert driver.calls[-1] == ("pause", "ins-1")


def test_opening_the_screen_never_sets_up_a_new_computer(setup: Any) -> None:
    """A new account's Bot gets no computer (and no bill) until something needs one."""
    manager, driver, billing, clock = setup
    for open_screen in (
        lambda: manager.ensure_running("bot1", 7, create=False),
        lambda: manager.screen("bot1", 7),
    ):
        with pytest.raises(OctopError) as exc:
            open_screen()
        assert exc.value.code == ErrorCode.BOT_COMPUTER_NOT_CREATED
    assert driver.calls == [] and billing.reserved == []
    assert manager._services.settings_repo.with_prefix("octop_bot:computer:") == {}
    # The user asks for one, or the Bot's work needs one: it is set up then.
    manager.ensure_running("bot1", 7, create=True)
    assert driver.calls == [("start", "bot1")] and billing.reserved == [5]
    # Once it exists, opening the screen resumes it as before.
    manager.pause("bot1", 7)
    manager.screen("bot1", 7)
    assert ("resume", "ins-1") in driver.calls and billing.reserved == [5, 5]


def test_the_bots_first_command_still_sets_up_its_computer(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    assert driver.calls[0] == ("start", "bot1") and billing.reserved == [5]


def test_the_screen_starts_the_vnc_bridge_once(monkeypatch: pytest.MonkeyPatch) -> None:
    config = AgsConfig.from_env(
        {"OCTOP_AGS_SECRET_ID": "id", "OCTOP_AGS_SECRET_KEY": "key", "OCTOP_AGS_TOOL": "t"}
    )
    assert config is not None
    driver = ags.AgsDriver(config)
    scripts: list[str] = []
    uploads: list[str] = []
    listening = ["down"]
    monkeypatch.setattr(driver, "_execute", lambda i, s: scripts.append(s) or listening[0])
    monkeypatch.setattr(driver, "write", lambda i, path, data: uploads.append(path))
    monkeypatch.setattr(driver, "token", lambda i, fresh=False: "tok")
    url, headers = driver.screen("ins")
    assert url == "wss://8080-ins.ap-guangzhou.tencentags.com/websockify"
    assert headers == {"X-Access-Token": "tok"}
    assert uploads == [ags._BRIDGE] and "nohup python3" in scripts[-1]
    listening[0] = "up"
    driver.screen("ins")
    assert uploads == [ags._BRIDGE]  # already running: nothing uploaded or started


def test_typing_and_the_clipboard_need_takeover(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    with pytest.raises(OctopError) as refused:
        manager.paste_text("bot1", 7, "你好")
    assert refused.value.code == ErrorCode.BOT_COMPUTER_NOT_TAKEN_OVER
    manager.set_takeover("bot1", 7, True)
    manager.paste_text("bot1", 7, "你好，云电脑")
    assert manager.read_clipboard("bot1", 7) == "你好，云电脑"


def test_pasting_sends_text_as_base64_and_presses_the_paste_shortcut(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = AgsConfig.from_env(
        {"OCTOP_AGS_SECRET_ID": "id", "OCTOP_AGS_SECRET_KEY": "key", "OCTOP_AGS_TOOL": "t"}
    )
    assert config is not None
    driver = ags.AgsDriver(config)
    scripts: list[str] = []
    monkeypatch.setattr(driver, "_execute", lambda i, s: scripts.append(s) or "pasted\n")
    driver.paste_text("ins", "你好'; rm -rf ~")
    encoded = base64.b64encode("你好'; rm -rf ~".encode()).decode()
    assert f"printf %s {encoded} | base64 -d | xclip -selection clipboard -i" in scripts[0]
    assert "rm -rf" not in scripts[0] and "xtest.fake_input" in scripts[0]
    # The clipboard is read back before the paste key is pressed; a miss is an error.
    monkeypatch.setattr(driver, "_execute", lambda i, s: "")
    with pytest.raises(RuntimeError):
        driver.paste_text("ins", "你好")


# -- review fixes (PR #22) -------------------------------------------------------------------


@pytest.fixture
def store(tmp_path: Any) -> Any:
    from deepagents.backends.filesystem import FilesystemBackend

    backend = FilesystemBackend(root_dir=str(tmp_path), virtual_mode=True)
    backend.upload_files(
        [
            ("/SOUL.md", b"# Soul"),
            ("/.octop/.bootstrapped", b"1"),
            ("/notes/plan.md", b"old plan"),
            ("/inbound/photo.png", b"png"),
        ]
    )
    return backend


def test_reading_the_bots_context_never_starts_its_computer(setup: Any, store: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    assert "Soul" in str(computer.read("/SOUL.md").file_data)
    assert computer.download_files(["/.octop/.bootstrapped"])[0].content == b"1"
    assert {e["path"] for e in computer.ls("/").entries} >= {"/SOUL.md", "/notes/"}
    computer.write("/MEMORY.md", "remember this")
    computer.upload_files([("/inbound/doc.pdf", b"pdf")])
    assert driver.calls == [] and billing.reserved == []
    assert store.download_files(["/MEMORY.md"])[0].content == b"remember this"


def test_the_harness_reads_the_bots_context_without_its_computer(
    setup: Any, store: Any, tmp_path: Path
) -> None:
    """Sub-agents and skills load through BackendWorkspace whenever a Bot starts."""
    from octop_harness.backends.workspace import BackendWorkspace

    manager, driver, billing, clock = setup
    store.upload_files([("/agents/helper.md", "# 助手".encode()), ("/skills/raw.bin", b"\xff")])
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    workspace = BackendWorkspace(computer, tmp_path / "host")
    assert workspace.read_text("agents/helper.md") == "# 助手"
    assert workspace.read_text("agents/helper.md", limit=3) == "# 助"
    assert workspace.read_text("agents/missing.md") is None
    assert workspace.read_text("skills/raw.bin") is None
    found = workspace.stat("agents/helper.md")
    assert found is not None and not found.is_dir and found.size == len("# 助手".encode())
    assert workspace.stat("agents/missing.md") is None
    folder = workspace.stat("agents")
    assert folder is not None and folder.is_dir
    assert computer.read_bytes_range("/SOUL.md", offset=2, max_bytes=3) == b"Sou"
    assert driver.calls == [] and billing.reserved == []
    # The computer's own files still come from the computer.
    workspace.read_text("notes/plan.md")
    assert driver.calls == [("start", "bot1")]


async def test_long_commands_leave_the_default_threads_free(setup: Any, store: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    names: list[str] = []
    driver.run = lambda *args: names.append(threading.current_thread().name) or (0, "")
    await computer.aexecute("sleep 600")
    assert names and all(name.startswith("cloud-computer") for name in names)


def test_a_bots_first_computer_gets_its_existing_files_once(setup: Any, store: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    computer.execute("ls")
    assert driver.files == {
        f"{WORKSPACE}/notes/plan.md": b"old plan",
        f"{WORKSPACE}/inbound/photo.png": b"png",
    }
    assert manager.record("bot1", 7).seeded
    # A later fresh computer (the old one was reclaimed) is not filled with stale copies.
    driver.states["ins-1"] = "gone"
    driver.files.clear()
    manager.tick()
    computer.execute("ls")
    assert driver.calls[-1] == ("start", "bot1")
    assert driver.files == {f"{WORKSPACE}/inbound/photo.png": b"png"}


def test_deleting_follows_the_path_mapping(setup: Any, store: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    computer.delete("/SOUL.md")
    assert store.download_files(["/SOUL.md"])[0].content is None
    assert driver.calls == []
    ran: list[str] = []
    driver.run = lambda instance, command, timeout: ran.append(command) or (0, "")  # type: ignore[method-assign]
    computer.delete("/notes/plan.md")
    assert any(f"{WORKSPACE}/notes/plan.md" in c for c in ran)
    assert not any("rm -rf /notes" in c or "'/notes/plan.md'" in c for c in ran)
    assert computer.delete("/").error


def test_a_start_that_fails_is_refunded_and_orphans_are_stopped(setup: Any) -> None:
    manager, driver, billing, clock = setup
    driver.fail_start = True
    with pytest.raises(RuntimeError):
        CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    mine = manager.server_id()
    old = clock.now - computers.ORPHAN_AGE_SECONDS - 1
    driver.listed = [
        driver_module.Instance("lost", "running", {"octop-server": mine}, old),
        driver_module.Instance("young", "running", {"octop-server": mine}, clock.now),
        driver_module.Instance("other-server", "running", {"octop-server": "x"}, old),
    ]
    clock.now += computers.ORPHAN_SCAN_SECONDS
    manager.tick()
    assert ("stop", "lost") in driver.calls
    assert ("stop", "young") not in driver.calls
    assert ("stop", "other-server") not in driver.calls


def test_failed_settles_are_kept_and_retried(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    clock.now += 120
    billing.settle_down = True
    manager.pause("bot1", 7)
    assert billing.settled == []
    assert [u.used_seconds for u in manager.record("bot1", 7).unsettled] == [120]
    billing.settle_down = False
    manager.tick()
    assert billing.settled == [("r1", 120)]
    assert manager.record("bot1", 7).unsettled == []


def test_running_past_the_reservations_is_billed(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    clock.now += 8 * 60  # the reaper never ran: 3 minutes past the paid chunk
    manager.pause("bot1", 7)
    assert billing.reserved == [5, 3]
    assert billing.settled == [("r1", 300), ("r2", 180)]


def test_releasing_an_instance_aws_already_reclaimed_does_not_retry_forever(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    driver.states["ins-1"] = "gone"
    manager._services.agent_repo.deleted.add("bot1")
    manager.tick()
    assert ("stop", "ins-1") not in driver.calls
    assert manager._services.settings_repo.with_prefix("octop_bot:computer:") == {}


def test_the_shown_start_time_survives_settling_chunks(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    started = manager.record("bot1", 7).started_at
    for _ in range(3):
        clock.now += 4 * 60 + 30
        manager.touch("bot1", 7)
        manager.tick()
    record = manager.record("bot1", 7)
    assert record.started_at == started and record.running_since != started


def test_close_stops_the_reaper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(computers, "REAP_INTERVAL_SECONDS", 0.01)
    manager = computers.ComputerManager(Services(), Driver(), billing=Billing())  # type: ignore[arg-type]
    manager._start_reaper()
    assert manager._reaper is not None and manager._reaper.is_alive()
    manager.close()
    assert not manager._reaper.is_alive()


def test_compute_billing_carries_the_cloud_server_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from octop.infra.auth import lynxce_cloud

    settle = "/api/billing/octop-bot/compute/settle"
    monkeypatch.delenv("OCTOP_BOT_COMPUTE_SERVICE_KEY", raising=False)
    assert lynxce_cloud._service_headers(settle) == {}
    monkeypatch.setenv("OCTOP_BOT_COMPUTE_SERVICE_KEY", "k" * 32)
    assert lynxce_cloud._service_headers(settle) == {"X-Octop-Service-Key": "k" * 32}
    # Only compute billing: other tenant calls never carry the server's key.
    assert lynxce_cloud._service_headers("/api/user/personal-api-keys") == {}


def test_billing_is_lynxce_credits_in_the_cloud_unless_turned_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OCTOP_BOT_CLOUD", "1")
    monkeypatch.delenv("OCTOP_BOT_COMPUTE_BILLING", raising=False)
    assert isinstance(computers.billing_for(Services()), computers.Billing)  # type: ignore[arg-type]
    monkeypatch.setenv("OCTOP_BOT_COMPUTE_BILLING", "off")
    free = computers.billing_for(Services())  # type: ignore[arg-type]
    assert isinstance(free, computers.FreeBilling)
    record = computers.ComputerRecord(agent_id="bot1", user_id=7)
    free.settle(record, free.reserve(record, 5), 300)
    # A self-hosted server (not the cloud) never bills Lynxce for its own AGS account.
    monkeypatch.delenv("OCTOP_BOT_CLOUD")
    monkeypatch.delenv("OCTOP_BOT_COMPUTE_BILLING")
    assert isinstance(computers.billing_for(Services()), computers.FreeBilling)  # type: ignore[arg-type]


def test_the_floating_screen_knows_what_the_bot_is_doing(setup: Any) -> None:
    manager, driver, billing, clock = setup
    assert manager.glance("bot1", 7) is None  # off: a glance never starts the computer
    assert driver.calls == []
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    assert manager.activity("bot1") == ("command", clock.now)
    assert manager.busy("bot1")
    clock.now += computers.BUSY_AFTER_ACTION_SECONDS + 1
    assert not manager.busy("bot1")
    scripts: list[str] = []

    def glance_script(instance: str, code: str) -> str:
        scripts.append(code)
        return "WINDOW:Sign in to GitHub - Google Chrome\nTHUMB:abc"

    driver.run_python = glance_script  # type: ignore[attr-defined]
    glance = manager.glance("bot1", 7)
    assert glance == computers.Glance(window="Sign in to GitHub - Google Chrome", thumbnail="abc")
    manager.glance("bot1", 7)
    assert len(scripts) == 1  # cached for a few seconds, shared by every viewer


def test_legacy_root_system_files_stay_in_the_store() -> None:
    from octop.infra.cloud.computers.backend import on_store

    for path in ("/.bootstrapped", "/manifest.json", "/.octop-auth/token", "/.octop/x"):
        assert on_store(path), path
    assert not on_store("/notes/manifest.json")


def test_creating_a_bot_does_not_start_its_computer() -> None:
    from octop.infra.cloud.computers.backend import on_store

    # The harness checks the built-in sub-agents here whenever a Bot is created.
    assert on_store("/agents/general-purpose.md")
    assert not on_store("/agents-notes.md")


def test_a_computer_stopped_while_the_server_was_down_is_billed_until_it_stopped(
    setup: Any,
) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    started = clock.now
    driver.states["ins-1"] = "gone"
    driver.stopped["ins-1"] = started + 90  # AGS stopped it 90 s in
    clock.now += 3 * 3600  # and this server was down for hours
    manager.tick()
    assert billing.settled == [("r1", 90)]
    assert billing.reserved == [5]  # nothing billed past the stop


def test_without_a_stop_time_only_paid_time_is_billed(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    driver.states["ins-1"] = "gone"
    clock.now += 3 * 3600
    manager.tick()
    assert billing.settled == [("r1", 300)] and billing.reserved == [5]


def test_settles_lynxce_refuses_or_that_keep_failing_are_dropped(setup: Any) -> None:
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    billing.settle_refused = True  # e.g. Lynxce no longer knows the reservation
    manager.pause("bot1", 7)
    assert manager.record("bot1", 7).unsettled == []
    billing.settle_refused = False

    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    billing.settle_down = True
    manager.pause("bot1", 7)
    for _ in range(computers.MAX_SETTLE_ATTEMPTS):
        manager.tick()
    assert manager.record("bot1", 7).unsettled == []
    # A deleted Bot's record is not held forever by a settle that never lands.
    manager._services.agent_repo.deleted.add("bot1")
    manager.tick()
    assert manager._services.settings_repo.with_prefix("octop_bot:computer:") == {}


def test_a_failed_start_keeps_a_failed_refund(setup: Any) -> None:
    manager, driver, billing, clock = setup
    driver.fail_start = True
    billing.settle_down = True
    with pytest.raises(RuntimeError):
        CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    # The refund did not land; it is saved for the reaper rather than lost.
    assert [u.used_seconds for u in manager.record("bot1", 7).unsettled] == [0]


def test_ags_times_without_a_zone_are_utc() -> None:
    assert driver_module._timestamp("2026-11-24T01:44:02") == driver_module._timestamp(
        "2026-11-24T01:44:02+00:00"
    )
    assert driver_module._timestamp("2026-11-24T09:44:02+08:00") == driver_module._timestamp(
        "2026-11-24T01:44:02Z"
    )


def test_one_conversation_at_a_time_drives_the_screen(setup: Any) -> None:
    manager, driver, billing, clock = setup
    assert manager.claim_screen("bot1", "private")
    # A group turn of the same Bot waits while the private chat is still using the screen.
    assert not manager.claim_screen("bot1", "room~bot1")
    assert manager.claim_screen("bot2", "room~bot2")
    clock.now += computers.SCREEN_HOLD_SECONDS - 1
    assert manager.claim_screen("bot1", "private")  # still the holder; its clock restarts
    clock.now += computers.SCREEN_HOLD_SECONDS
    assert manager.claim_screen("bot1", "room~bot1")


def test_deliverables_are_written_and_read_without_the_computer(setup: Any, store: Any) -> None:
    """A document the Bot writes in a chat, an image it generates, a file it sends."""
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    computer.write("/generated/report.md", "# Report")
    computer.upload_files([("/generated/cat.png", b"png"), ("/outbound/send.pdf", b"pdf")])
    assert computer.download_files(["/generated/cat.png"])[0].content == b"png"
    assert "Report" in str(computer.read("/generated/report.md").file_data)
    assert driver.calls == [] and billing.reserved == []
    assert store.download_files(["/outbound/send.pdf"])[0].content == b"pdf"


async def test_chat_attachment_zip_tool_round_trip_without_a_computer(
    setup: Any, store: Any, tmp_path: Path
) -> None:
    from octop_harness.backends.workspace import BackendWorkspace

    from octop.infra.cloud.attachment_zip import cloud_attachment_zip_tool

    manager, driver, billing, _ = setup
    backend = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    workspace = BackendWorkspace(backend, str(tmp_path))
    tool = cloud_attachment_zip_tool(workspace)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as source:
        source.writestr("素材/说明.txt", "Octop 云端 ZIP 验收 42")
        source.writestr("素材/data.bin", b"\x00\xff\x01")
    workspace.upload_bytes("inbound/验收.zip", buf.getvalue())
    extracted = await tool.ainvoke({"action": "extract", "source": "/inbound/验收.zip"})
    packed = await tool.ainvoke(
        {
            "action": "pack",
            "source": extracted["directory"],
            "members": extracted["members"],
            "filename": "zip-result.zip",
        }
    )
    result = workspace.download_bytes(packed["path"])
    assert result is not None
    with zipfile.ZipFile(io.BytesIO(result)) as z:
        assert z.testzip() is None and len(z.namelist()) == 2
        assert z.read("素材/说明.txt").decode() == "Octop 云端 ZIP 验收 42"
        assert z.read("素材/data.bin") == b"\x00\xff\x01"
    with zipfile.ZipFile(buf := io.BytesIO(), "w") as bad:
        bad.writestr("../outside", "bad")
    workspace.upload_bytes("inbound/bad.zip", buf.getvalue())
    assert "relative" in await tool.ainvoke({"action": "extract", "source": "inbound/bad.zip"})
    assert driver.calls == [] and billing.reserved == []


async def test_cloud_skill_discovery_and_files_stay_in_octop(setup: Any, store: Any) -> None:
    manager, driver, billing, _ = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    path = "/skills/report/SKILL.md"
    store.upload_files([(path, b"Use the connected API")])
    for pattern in ("skills/**/SKILL.md", "/skills/**/SKILL.md"):
        result = await computer.aglob(pattern)
        assert path in {item["path"] for item in result.matches}
    assert (await computer.aread(path)).file_data is not None
    assert driver.calls == [] and billing.reserved == []


def test_commands_stage_archives_without_reading_unchanged_objects(
    setup: Any, store: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager, driver, billing, _clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    reads: list[str] = []
    download = store.download_files

    def count_reads(paths: list[str]) -> Any:
        reads.extend(paths)
        return download(paths)

    monkeypatch.setattr(store, "download_files", count_reads)
    monkeypatch.setattr(store, "glob", lambda *_: pytest.fail("glob downloads every S3 object"))
    computer.upload_files([("/inbound/材料.zip", b"zip"), ("/generated/images/a.png", b"abc")])
    assert not billing.reserved
    computer.execute("first")
    assert driver.files[f"{WORKSPACE}/inbound/材料.zip"] == b"zip"
    reads.clear()
    computer.execute("second")
    assert reads == []
    manager.pause("bot1", 7)
    computer.execute("after resume")
    assert reads == []
    computer.upload_files([("/inbound/新.zip", b"new"), ("/generated/images/a.png", b"xyz")])
    computer.execute("third")
    assert sorted(reads) == ["/generated/images/a.png", "/inbound/新.zip"]
    assert driver.files[f"{WORKSPACE}/generated/images/a.png"] == b"xyz"


async def test_chat_zip_extract_and_repack_on_computer(
    setup: Any,
    store: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    from octop_harness.backends.workspace import BackendWorkspace

    from octop.infra.gateway.media.inbound_store import (
        resolve_inbound_attachment_path,
        write_inbound,
    )

    manager, driver, _billing, _clock = setup
    guest = tmp_path_factory.mktemp("guest")
    host = tmp_path_factory.mktemp("control-plane")
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store, root_dir=host)
    workspace = BackendWorkspace(computer, host)
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("第一版/说明.txt", "中文内容")
    uploaded = await write_inbound(
        workspace, raw.getvalue(), filename="项目 100%.ZIP", media_type="application/zip"
    )
    hint = resolve_inbound_attachment_path(workspace, uploaded.path)
    assert hint == uploaded.path

    def guest_path(path: str) -> Path:
        return guest / path.removeprefix(WORKSPACE + "/")

    def write(_instance: str, path: str, data: bytes) -> None:
        local = guest_path(path)
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(data)

    def run(_instance: str, command: str, _timeout: int) -> tuple[int, str]:
        if "find generated outbound" in command:
            return 0, "\n".join(
                f"{p.stat().st_size} {p.stat().st_mtime} {p.relative_to(guest).as_posix()}"
                for p in (guest / "generated").rglob("*")
                if p.is_file()
            )
        proc = subprocess.run(
            shlex.split(command), cwd=guest, capture_output=True, text=True, check=False
        )
        return proc.returncode, proc.stdout + proc.stderr

    monkeypatch.setattr(driver, "write", write)
    monkeypatch.setattr(driver, "read", lambda instance, path: guest_path(path).read_bytes())
    monkeypatch.setattr(driver, "run", run)
    cli = [sys.executable, "-m", "zipfile"]
    extracted = computer.execute(shlex.join([*cli, "-e", hint, "展开"]))
    assert extracted.exit_code == 0, extracted.output
    assert (guest / "展开" / "第一版" / "说明.txt").read_text(encoding="utf-8") == "中文内容"
    (guest / "generated").mkdir()
    packed = computer.execute(shlex.join([*cli, "-c", "generated/交付.zip", "展开"]))
    assert packed.exit_code == 0, packed.output
    result = await workspace.adownload_bytes("generated/交付.zip")
    assert result
    with zipfile.ZipFile(io.BytesIO(result)) as saved:
        assert saved.testzip() is None
        assert saved.read("展开/第一版/说明.txt").decode() == "中文内容"


def test_deliverables_follow_the_computer_both_ways(setup: Any, store: Any) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    computer.write("/generated/report.md", "# Report")
    # Waking it (any way) copies the store's deliverables onto it.
    computer.execute("ls")
    assert driver.files[f"{WORKSPACE}/generated/report.md"] == b"# Report"
    # A deliverable written while it runs reaches it before the next command ...
    computer.upload_files([("/generated/chart.png", b"chart")])
    computer.execute("python plot.py")
    assert driver.files[f"{WORKSPACE}/generated/chart.png"] == b"chart"
    # ... and what a command leaves on the computer comes back to the store.
    computer.execute("make table.csv")
    got = store.download_files(["/generated/table.csv"])[0]
    assert got.content == b"made on the computer"


def test_a_computer_from_before_mirroring_hands_its_deliverables_to_the_store(
    setup: Any, store: Any
) -> None:
    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    computer.execute("ls")
    manager.pause("bot1", 7)
    driver.files[f"{WORKSPACE}/generated/old.md"] = b"written before"
    # Opening its screen resumes it: its deliverables become readable without it.
    manager.screen("bot1", 7)
    assert store.download_files(["/generated/old.md"])[0].content == b"written before"


def test_reads_that_would_wake_a_paused_computer_are_refused(setup: Any, store: Any) -> None:
    from types import SimpleNamespace

    from octop.infra.cloud.computers.backend import computer_off

    manager, driver, billing, clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1", store=store)
    workspace = SimpleNamespace(backend=computer)
    assert computer_off(workspace, "notes/plan.md")
    assert not computer_off(workspace, "generated/report.md")
    assert not computer_off(workspace, ".")  # the store's listing
    assert computer_off(workspace, ".", search=True)
    assert not computer_off(SimpleNamespace(backend=store), "notes/plan.md")
    computer.execute("ls")
    assert not computer_off(workspace, "notes/plan.md")


def test_on_cvm_beside_old_ags_computers_nothing_but_work_starts_one(
    monkeypatch: pytest.MonkeyPatch, store: Any
) -> None:
    """Production runs new computers on CVM and keeps older ones on AGS (MixedDriver)."""
    from types import SimpleNamespace

    from octop.infra.cloud.computers.backend import computer_off
    from octop.infra.cloud.computers.mixed import MixedDriver

    monkeypatch.setattr(computers.ComputerManager, "_start_reaper", lambda self: None)
    cvm, ags = Driver(), Driver()
    billing, clock = Billing(), Clock()
    manager = computers.ComputerManager(
        Services(),  # type: ignore[arg-type]
        MixedDriver(cvm, ags),  # type: ignore[arg-type]
        billing=billing,  # type: ignore[arg-type]
        clock=clock,
    )
    computer = CloudComputer(manager, user_id=7, agent_id="new", store=store)
    computer.write("/generated/report.md", "# Report")
    computer.upload_files([("/generated/cat.png", b"png")])
    assert computer_off(SimpleNamespace(backend=computer), "notes/plan.md")
    assert cvm.calls == [] and ags.calls == [] and billing.reserved == []
    # Work starts a CVM, with the deliverables on it.
    computer.execute("ls")
    assert cvm.calls == [("start", "new")] and ags.calls == []
    assert cvm.files[f"{WORKSPACE}/generated/report.md"] == b"# Report"
    # A Bot whose computer was made on AGS before the switch resumes there, files and all.
    ags.states["ags-old"] = "paused"
    ags.files[f"{WORKSPACE}/generated/old.md"] = b"from AGS"
    manager._save(computers.ComputerRecord(agent_id="old", user_id=8, instance_id="ags-old"))
    older = CloudComputer(manager, user_id=8, agent_id="old", store=store)
    older.execute("ls")
    assert ("resume", "ags-old") in ags.calls and len(cvm.calls) == 1
    assert store.download_files(["/generated/old.md"])[0].content == b"from AGS"


def test_a_gone_ags_computer_is_reserved_on_the_cvm_that_replaces_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first block names the cloud that will run: a stale AGS id must not bill as AGS."""
    from octop.infra.cloud.computers.mixed import MixedDriver, billing_provider

    monkeypatch.setattr(computers.ComputerManager, "_start_reaper", lambda self: None)
    cvm, ags = Driver(), Driver()
    driver = MixedDriver(cvm, ags)
    providers: list[str | None] = []

    class ProviderBilling(Billing):
        def reserve(self, record: Any, minutes: int) -> computers.Reservation:
            providers.append(billing_provider(driver, record.instance_id))
            return super().reserve(record, minutes)

    manager = computers.ComputerManager(
        Services(),  # type: ignore[arg-type]
        driver,  # type: ignore[arg-type]
        billing=ProviderBilling(),  # type: ignore[arg-type]
        clock=Clock(),
    )
    # Reclaimed on AGS while the record still names it.
    manager._save(computers.ComputerRecord(agent_id="old", user_id=8, instance_id="ags-gone"))
    CloudComputer(manager, user_id=8, agent_id="old").execute("ls")
    assert cvm.calls == [("start", "old")]
    assert providers == ["tencent_cvm"]
    # A paused AGS computer still resumes, and is billed, on AGS.
    ags.states["ags-old"] = "paused"
    manager._save(computers.ComputerRecord(agent_id="older", user_id=9, instance_id="ags-old"))
    CloudComputer(manager, user_id=9, agent_id="older").execute("ls")
    assert ("resume", "ags-old") in ags.calls
    assert providers == ["tencent_cvm", "tencent_ags"]


def test_shadow_bots_nobody_used_for_30_days_are_deleted_with_their_computers(setup: Any) -> None:
    from types import SimpleNamespace

    manager, driver, billing, clock = setup
    agents = manager._services.agent_repo
    day = 86400.0
    clock.now = 100 * day
    agents.shadows = [
        # Updated by its desktop long ago, and its computer not used since.
        SimpleNamespace(agent_id="gone", user_id=7, updated_at=60 * day, kind="shadow"),
        # Its desktop still updates it.
        SimpleNamespace(agent_id="synced", user_id=7, updated_at=95 * day, kind="shadow"),
        # Old, but its computer was used last week.
        SimpleNamespace(agent_id="used", user_id=7, updated_at=10 * day, kind="shadow"),
    ]
    clock.now = 93 * day
    CloudComputer(manager, user_id=7, agent_id="used").execute("ls")
    manager.pause("used", 7)
    CloudComputer(manager, user_id=7, agent_id="gone")  # no computer yet
    clock.now = 100 * day
    manager.tick()
    assert agents.deleted == {"gone"}
    # Not again within the hour.
    agents.shadows.append(
        SimpleNamespace(agent_id="later", user_id=7, updated_at=1 * day, kind="shadow")
    )
    clock.now += 60
    manager.tick()
    assert "later" not in agents.deleted
    clock.now += computers.SHADOW_SCAN_SECONDS
    manager.tick()
    assert "later" in agents.deleted


def test_running_limit_and_other_users_are_not_paused(setup: Any) -> None:
    manager, driver, _, clock = setup
    manager.ensure_running("a", 7)
    manager.ensure_running("b", 7)
    with pytest.raises(OctopError) as exc:
        manager.ensure_running("c", 7)
    assert exc.value.code == ErrorCode.BOT_COMPUTER_LIMIT
    clock.now += computers.MAKE_ROOM_IDLE_SECONDS + 1
    assert not manager._make_room("other", 8)
    assert driver.states["ins-1"] == "running"
    assert driver.states["ins-2"] == "running"


def test_start_does_not_block_another_users_running_computer(setup: Any, monkeypatch: Any) -> None:
    manager, driver, _, _ = setup
    manager.ensure_running("ready", 8)
    entered, release = threading.Event(), threading.Event()
    original = driver.start

    def blocked_start(*, spec: str, labels: Mapping[str, str]) -> str:
        entered.set()
        assert release.wait(5)
        return original(spec=spec, labels=labels)

    monkeypatch.setattr(driver, "start", blocked_start)
    with ThreadPoolExecutor(max_workers=2) as pool:
        start = pool.submit(manager.ensure_running, "slow", 7)
        try:
            assert entered.wait(2)
            run = pool.submit(manager.run, "ready", 8, "pwd", 30)
            assert run.result(timeout=2) == (0, "ran pwd")
        finally:
            release.set()
        start.result(timeout=2)


def test_concurrent_starts_reserve_user_slots(setup: Any, monkeypatch: Any) -> None:
    manager, driver, _, _ = setup
    manager.ensure_running("existing", 7)
    entered, release = threading.Event(), threading.Event()
    original = driver.start

    def blocked_start(*, spec: str, labels: Mapping[str, str]) -> str:
        entered.set()
        assert release.wait(5)
        return original(spec=spec, labels=labels)

    monkeypatch.setattr(driver, "start", blocked_start)
    with ThreadPoolExecutor(max_workers=2) as pool:
        start = pool.submit(manager.ensure_running, "first", 7)
        try:
            assert entered.wait(2)
            assert manager.record("first", 7).starting
            competing = pool.submit(manager.ensure_running, "second", 7)
            with pytest.raises(OctopError) as exc:
                competing.result(timeout=2)
            assert exc.value.code == ErrorCode.BOT_COMPUTER_LIMIT
        finally:
            release.set()
        start.result(timeout=2)
    assert not manager.record("first", 7).starting


def test_stale_start_does_not_consume_slot_and_failure_clears_it(setup: Any) -> None:
    manager, driver, billing, clock = setup
    manager.ensure_running("existing", 7)
    manager._save(
        computers.ComputerRecord(
            agent_id="stale",
            user_id=7,
            starting=True,
            starting_at=clock.now - computers.STARTING_STALE_SECONDS,
        )
    )
    billing.broke = True
    with pytest.raises(OctopError):
        manager.ensure_running("new", 7)
    assert not manager.record("new", 7).starting
    billing.broke = False
    driver.fail_start = True
    with pytest.raises(RuntimeError):
        manager.ensure_running("new", 7)
    assert not manager.record("new", 7).starting
    driver.fail_start = False
    manager.ensure_running("new", 7)


def test_driver_stops_streaming_at_read_limit() -> None:
    import httpx

    class Stream(httpx.SyncByteStream):
        def __init__(self) -> None:
            self.chunks_read = 0
            self.closed = False

        def __iter__(self) -> Any:
            for chunk in (b"abc", b"def", b"must not be read"):
                self.chunks_read += 1
                yield chunk

        def close(self) -> None:
            self.closed = True

    stream = Stream()
    config = AgsConfig.from_env(
        {"OCTOP_AGS_SECRET_ID": "id", "OCTOP_AGS_SECRET_KEY": "key", "OCTOP_AGS_TOOL": "t"}
    )
    assert config is not None
    driver = ags.AgsDriver(config)
    driver._http = httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
    )
    driver.token = lambda instance_id, fresh=False: "token"  # type: ignore[method-assign]
    assert driver.read("instance", "/tmp/file", max_bytes=5) == b"abcde"
    assert stream.chunks_read == 2
    assert stream.closed


# 1970-01-02 00:00 Beijing is 1970-01-01 16:00 UTC.
BEIJING_MIDNIGHT = 16 * 3600.0


def test_beijing_day_turns_at_beijing_midnight() -> None:
    assert computers.beijing_day(BEIJING_MIDNIGHT - 1) == "1970-01-01"
    assert computers.beijing_day(BEIJING_MIDNIGHT) == "1970-01-02"


def test_a_cvm_disk_is_prepaid_once_per_beijing_day_even_while_stopped(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_DISK_BILLING", "on")
    manager, driver, billing, clock = setup
    driver.disk_size = 40
    clock.now = BEIJING_MIDNIGHT - 3600
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    manager.tick()
    manager.tick()
    assert billing.disks == [("bot1", "1970-01-01", 40)]
    manager.pause("bot1", 7)
    clock.now = BEIJING_MIDNIGHT + 60
    manager.tick()  # stopped, but the disk is still there and billed by the provider
    manager.tick()
    assert billing.disks == [("bot1", "1970-01-01", 40), ("bot1", "1970-01-02", 40)]


def test_an_unpaid_disk_is_retried_later_and_never_deleted(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_DISK_BILLING", "on")
    manager, driver, billing, clock = setup
    driver.disk_size = 40
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    manager.pause("bot1", 7)
    billing.disk_down = True
    manager.tick()
    assert manager.record("bot1", 7).disk_failed_day == "1970-01-01"
    assert manager.disk_status(manager.record("bot1", 7)) == (40, 1)
    clock.now += computers.REAP_INTERVAL_SECONDS
    manager.tick()  # not retried on every pass
    assert billing.disks == []
    billing.disk_down = False
    clock.now += computers.DISK_RETRY_SECONDS
    manager.tick()
    assert billing.disks == [("bot1", "1970-01-01", 40)]
    assert manager.record("bot1", 7).disk_failed_day == ""
    # The computer was only paused, never stopped for the missed charge.
    assert ("stop", "ins-1") not in driver.calls


@pytest.mark.parametrize(
    "failure",
    [
        OctopError.localized(ErrorCode.BOT_CLOUD_ACCOUNT_REQUIRED),
        RuntimeError("billing unavailable"),
    ],
)
def test_inconclusive_disk_charge_cancels_unpaid_reclaim(
    setup: Any, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    monkeypatch.setenv("OCTOP_DISK_BILLING", "on")
    monkeypatch.setenv("OCTOP_COMPUTER_RECLAIM", "on")
    manager, driver, billing, clock = setup
    manager.remind = lambda record, deadline: True
    driver.disk_size = 40
    billing.disk_down = True
    manager.ensure_running("bot", 1)
    manager.pause("bot", 1)
    manager.tick()
    clock.now += 22 * 86400
    manager.tick()
    assert manager.record("bot", 1).reclaim_reason == "unpaid"
    clock.now += 7 * 86400
    # A deadline alone is insufficient; today's charge must confirm the balance.
    manager._reclaim_tick("bot", 1, clock.now)
    assert manager.record("bot", 1).instance_id is not None

    def unavailable(*args: object) -> None:
        raise failure

    monkeypatch.setattr(billing, "charge_disk", unavailable)
    # Recently used, so the idle reclaim (23 days without use) stays out of this.
    recent = manager.record("bot", 1)
    recent.active_at = clock.now - 86400
    manager._save(recent)
    manager.tick()
    record = manager.record("bot", 1)
    assert manager.disk_status(record) == (40, 0)
    assert record.reclaim_reason is None
    assert record.reclaim_at is None
    assert record.disk_paid_day == ""
    assert record.disk_retry_at > clock.now
    assert ("stop", "ins-1") not in driver.calls


def test_legacy_unclassified_disk_failures_do_not_authorize_reclaim() -> None:
    old = computers.ComputerRecord.load(
        '{"agent_id":"old","user_id":7,"disk_failed_day":"2026-01-01",'
        '"reclaim_reason":"unpaid","reminded_at":10,"reclaim_at":20}'
    )
    assert old.disk_failed_day == ""
    assert old.reclaim_reason is None and old.reclaim_at is None


def test_ags_computers_and_deleted_bots_pay_no_disk(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OCTOP_DISK_BILLING", "on")
    manager, driver, billing, clock = setup
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    manager.tick()
    assert billing.disks == []  # AGS: a paused sandbox keeps no billed disk
    driver.disk_size = 40
    manager._services.agent_repo.deleted.add("bot1")
    manager.tick()
    assert billing.disks == []
    assert ("stop", "ins-1") in driver.calls


def test_disk_billing_defaults_off_and_skips_charges(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OCTOP_DISK_BILLING", raising=False)
    manager, driver, billing, _ = setup
    driver.disk_size = 40
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    manager.tick()
    assert billing.disks == []
    assert manager.record("bot1", 7).disk_paid_day == ""
    assert not computers.disk_billing_enabled()


def test_a_driver_without_disks_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OCTOP_DISK_BILLING", "on")
    monkeypatch.setattr(computers.ComputerManager, "_start_reaper", lambda self: None)

    class NoDisk(Driver):
        disk_gb = None  # type: ignore[assignment]

    billing = Billing()
    manager = computers.ComputerManager(Services(), NoDisk(), billing=billing, clock=Clock())  # type: ignore[arg-type]
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    manager.tick()
    assert billing.disks == []


def test_disk_status_reports_paid_and_overdue_beijing_days(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from octop.api.routers.bot_computers import _status

    monkeypatch.setenv("OCTOP_DISK_BILLING", "on")
    manager, driver, billing, clock = setup
    driver.disk_size = 40
    clock.now = BEIJING_MIDNIGHT - 1
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    manager.pause("bot1", 7)
    manager.tick()
    billing.disk_down = True
    clock.now = BEIJING_MIDNIGHT
    manager.tick()
    clock.now += 86400
    status = _status(manager, "bot1", 7)
    assert (status.disk_gb, status.disk_daily_credits, status.disk_billing) == (40, 192, True)
    assert status.disk_paid_through == "1970-01-01"
    assert status.disk_overdue_days == 2
    assert computers.ComputerRecord.load('{"agent_id":"old","user_id":7}').disk_failed_day == ""


def test_disk_charges_carry_the_cloud_server_key(monkeypatch: pytest.MonkeyPatch) -> None:
    from octop.infra.auth import lynxce_cloud

    disk = "/api/billing/octop-bot/compute/disk/charge"
    assert ("POST", disk) in lynxce_cloud._TENANT_CALLS
    monkeypatch.setenv("OCTOP_BOT_COMPUTE_SERVICE_KEY", "k" * 32)
    assert lynxce_cloud._service_headers(disk) == {"X-Octop-Service-Key": "k" * 32}


def test_billing_charges_the_disk_as_the_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    from octop.infra.auth import lynxce_cloud

    sent: list[tuple[Any, ...]] = []

    async def tenant_call(
        services: Any, user_id: int, method: str, path: str, json: Any = None
    ) -> Any:
        sent.append((user_id, method, path, json))
        return {"credits": 4.8}

    monkeypatch.setattr(lynxce_cloud, "tenant_call", tenant_call)
    record = computers.ComputerRecord(agent_id="bot1", user_id=7, instance_id="ins-1")
    computers.Billing(Services()).charge_disk(record, "2026-11-24", 40)  # type: ignore[arg-type]
    assert sent == [
        (
            7,
            "POST",
            "/api/billing/octop-bot/compute/disk/charge",
            {"computerId": "bot1", "day": "2026-11-24", "sizeGb": 40, "provider": "tencent_cvm"},
        )
    ]
    computers.FreeBilling().charge_disk(record, "2026-11-24", 40)  # self-hosted: nothing to pay


def test_billing_tells_lynxce_which_cloud_the_computer_runs_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from octop.infra.auth import lynxce_cloud
    from octop.infra.cloud.computers.cvm import CvmDriver
    from octop.infra.cloud.computers.driver import AgsDriver
    from octop.infra.cloud.computers.mixed import MixedDriver, billing_provider

    sent: list[Any] = []

    async def tenant_call(
        services: Any, user_id: int, method: str, path: str, json: Any = None
    ) -> Any:
        sent.append(json)
        return {"reservationId": "r1"}

    monkeypatch.setattr(lynxce_cloud, "tenant_call", tenant_call)
    mixed = MixedDriver(object.__new__(CvmDriver), object.__new__(AgsDriver))
    billing = computers.Billing(Services(), driver=mixed)  # type: ignore[arg-type]
    billing.reserve(computers.ComputerRecord(agent_id="bot1", user_id=7, instance_id="ins-9"), 5)
    billing.reserve(computers.ComputerRecord(agent_id="bot2", user_id=7, instance_id="ags-old"), 5)
    billing.reserve(
        computers.ComputerRecord(agent_id="bot3", user_id=7), 5
    )  # starts on the primary (CVM here)
    assert [body["provider"] for body in sent] == ["tencent_cvm", "tencent_ags", "tencent_cvm"]
    # A driver Lynxce does not know (tests, self-hosted): nothing is sent, the field stays optional.
    sent.clear()
    computers.Billing(Services()).reserve(computers.ComputerRecord(agent_id="b", user_id=7), 5)  # type: ignore[arg-type]
    assert "provider" not in sent[0]
    assert billing_provider(object.__new__(AgsDriver), None) == "tencent_ags"
    assert billing_provider(object.__new__(CvmDriver), None) == "tencent_cvm"


def test_a_disk_the_provider_already_deleted_is_not_billed(setup: Any) -> None:
    manager, driver, billing, clock = setup
    driver.disk_size = 40
    CloudComputer(manager, user_id=7, agent_id="bot1").execute("ls")
    manager.pause("bot1", 7)
    driver.states["ins-1"] = "gone"  # terminated outside Octop while stopped
    manager.tick()
    assert billing.disks == []
    driver.broken.add("ins-1")  # provider error: skipped, tried on the next pass
    manager.tick()
    assert billing.disks == []


def test_idle_reclaim_switch_and_use_cancel(setup: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    manager, driver, billing, clock = setup
    sent: list[tuple[str, float]] = []
    manager.remind = lambda record, deadline: sent.append((record.agent_id, deadline)) or True
    manager.ensure_running("idle", 1)
    manager.pause("idle", 1)
    manager.ensure_running("other", 2)
    manager.pause("other", 2)
    clock.now += 22 * 86400
    manager.touch("other", 2)
    manager.tick()
    assert manager.reclaim_status(manager.record("idle", 1))[1] is None
    clock.now += 1 * 86400  # 23 days idle: the owner is told 7 days ahead
    manager.touch("other", 2)
    monkeypatch.delenv("OCTOP_COMPUTER_RECLAIM", raising=False)
    manager.tick()
    assert manager.reclaim_status(manager.record("idle", 1))[1] == "reminded"
    assert not sent
    assert manager.record("idle", 1).instance_id
    clock.now += 7 * 86400
    manager.touch("other", 2)
    manager.tick()
    assert manager.reclaim_status(manager.record("idle", 1))[1] == "pending_reclaim"
    assert not sent and manager.record("idle", 1).instance_id
    monkeypatch.setenv("OCTOP_COMPUTER_RECLAIM", "on")
    manager.tick()
    manager.tick()
    assert len(sent) == 1
    manager.touch("idle", 1)
    assert manager.record("idle", 1).reminded_at is None
    last_use = clock.now
    clock.now += 23 * 86400
    manager.touch("other", 2)
    manager.tick()
    assert len(sent) == 2
    assert sent[-1][1] == last_use + 30 * 86400  # reclaimed 30 days after the last use
    clock.now += 7 * 86400
    manager.tick()
    assert manager.record("idle", 1).instance_id is None
    assert ("stop", "ins-1") in driver.calls
    assert billing.settled
    assert manager.record("other", 2).instance_id is not None


def test_unpaid_reclaim_and_payment_cancel(setup: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    manager, driver, billing, clock = setup
    monkeypatch.setenv("OCTOP_COMPUTER_RECLAIM", "on")
    monkeypatch.setenv("OCTOP_DISK_BILLING", "on")
    sent: list[str] = []
    manager.remind = lambda record, deadline: sent.append(record.agent_id) or True
    driver.disk_size = 40
    billing.disk_down = True
    manager.ensure_running("unpaid", 1)
    manager.pause("unpaid", 1)
    manager.tick()
    clock.now += 22 * 86400
    manager.tick()
    assert sent == ["unpaid"]
    billing.disk_down = False
    clock.now += computers.DISK_RETRY_SECONDS
    manager.tick()
    assert manager.record("unpaid", 1).reminded_at is None
    assert manager.record("unpaid", 1).disk_failed_day == ""
    billing.disk_down = True
    clock.now += 86400
    manager.tick()
    clock.now += 22 * 86400
    manager.tick()
    assert sent == ["unpaid", "unpaid"]
    clock.now += 7 * 86400
    manager.tick()
    assert manager.record("unpaid", 1).instance_id is None
    assert ("stop", "ins-1") in driver.calls


def test_old_computer_without_times_starts_idle_clock_on_first_scan(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager, driver, _, clock = setup
    monkeypatch.setenv("OCTOP_COMPUTER_RECLAIM", "on")
    driver.states["old"] = "paused"
    manager._save(computers.ComputerRecord(agent_id="old", user_id=1, instance_id="old"))
    clock.now += 100 * 86400
    manager.tick()
    record = manager.record("old", 1)
    assert record.reclaim_seen_at == clock.now
    assert manager.reclaim_status(record) == (0, None, None)
    assert driver.states["old"] == "paused"


def test_unpaid_use_cancels_and_starts_a_new_warning_cycle(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager, driver, billing, clock = setup
    monkeypatch.setenv("OCTOP_COMPUTER_RECLAIM", "on")
    monkeypatch.setenv("OCTOP_DISK_BILLING", "on")
    driver.disk_size = 40
    billing.disk_down = True
    sent: list[str] = []
    manager.remind = lambda record, deadline: sent.append(record.agent_id) or True
    manager.ensure_running("bot", 1)
    manager.pause("bot", 1)
    manager.tick()
    clock.now += 22 * 86400
    manager.tick()
    assert sent == ["bot"]
    manager.touch("bot", 1)
    assert manager.record("bot", 1).reminded_at is None
    clock.now += 7 * 86400
    manager.tick()
    assert sent == ["bot"]
    assert manager.record("bot", 1).instance_id is not None
    clock.now += 15 * 86400
    manager.tick()
    assert sent == ["bot", "bot"]


@pytest.fixture
def sole_computer(tmp_path, monkeypatch):
    import os

    if os.name != "posix":
        pytest.skip("Single-controller proof uses POSIX flock on the shared SQLite volume")
    from octop.config import OctopConfig
    from octop.infra.cloud.computers.handoff import SingleComputerController
    from octop.infra.db.migrate import run_migrations
    from octop.infra.db.pool import SqlitePool
    from octop.infra.db.services import build_shared_services
    from octop.infra.utils.paths import PathLayout

    db = SqlitePool(tmp_path / "db.sqlite")
    run_migrations(db)
    services = build_shared_services(db=db, paths=PathLayout(tmp_path), config=OctopConfig())
    owner = services.user_repo.create(username="a", role="user")
    services.agent_repo.create(agent_id="bot", user_id=owner, name="Bot")
    driver, billing, clock = Driver(), Billing(), Clock()
    monkeypatch.setattr(computers.ComputerManager, "_start_reaper", lambda _: None)
    manager = computers.ComputerManager(
        services, driver, billing=billing, clock=clock, controller=SingleComputerController(db.path)
    )
    try:
        yield manager, driver, billing, clock, owner, db
    finally:
        manager.close()
        db.close()


@pytest.mark.parametrize("resume", [True, False])
async def test_background_handoff_pauses_only_its_wake_once(sole_computer, resume):
    import asyncio

    from octop.infra.cloud.computers.handoff import (
        background_computer_turn,
        pause_background_computer,
    )

    manager, driver, billing, clock, owner, _ = sole_computer
    if resume:
        manager.ensure_running("bot", owner)
        manager.pause("bot", owner)
    with background_computer_turn(owner, "bot", "private") as turn:
        assert not pause_background_computer() and turn.manager is None
        await asyncio.to_thread(manager.run, "bot", owner, "work", 5)
        clock.now += 17
        assert await asyncio.to_thread(pause_background_computer)
        assert not pause_background_computer(turn)
    assert not pause_background_computer(turn)
    assert not manager.record("bot", owner).running
    assert billing.settled[-1][1] == 17
    assert [cmd for cmd, _ in driver.calls].count("pause") == 1 + int(resume)


@pytest.mark.parametrize(
    "foreign", ["same_thread", "file", "model_screen", "takeover", "viewer", "glance", "screen"]
)
def test_other_activity_permanently_relinquishes_handoff(sole_computer, foreign, monkeypatch):
    from contextvars import Context

    from octop.infra.cloud.computers.handoff import (
        background_computer_turn,
        pause_background_computer,
    )

    m, _, _, clock, u, _ = sole_computer
    with background_computer_turn(u, "bot", "thread") as original:
        m.ensure_running("bot", u)
        if foreign == "same_thread":
            with background_computer_turn(u, "bot", "thread"):
                m.run("bot", u, "another turn", 5)
        elif foreign == "model_screen":
            assert (
                Context().run(
                    m.model_screen,
                    "bot",
                    u,
                    "taken",
                    lambda *_: "frame",
                    lambda *_: ("review", True),
                )
                == "frame"
            )
        elif foreign == "file":
            Context().run(m.write, "bot", u, "other.txt", b"other")
        elif foreign == "takeover":
            m.set_takeover("bot", u, True)
            m.set_takeover("bot", u, False)
        elif foreign == "viewer":
            m.viewing("bot", u)
        elif foreign == "glance":
            monkeypatch.setattr(m._driver, "run_python", lambda *_: "WINDOW:Desktop", raising=False)
            m.glance("bot", u)
        else:
            assert m.claim_screen("bot", "elsewhere")
        clock.now += computers.VIEWER_GRACE_SECONDS + computers.SCREEN_HOLD_SECONDS
        m.ensure_running("bot", u)
        assert not pause_background_computer(original) and m.record("bot", u).running


def test_background_handoff_existing_instance_and_superseded_generation(sole_computer):
    from octop.infra.cloud.computers.handoff import (
        background_computer_turn,
        pause_background_computer,
    )

    m, driver, _, _, u, _ = sole_computer
    with background_computer_turn(u + 1, "bot", "elsewhere"):
        instance = m.ensure_running("bot", u)
        assert not pause_background_computer()
    with background_computer_turn(u, "bot", "a"):
        m.ensure_running("bot", u)
        assert not pause_background_computer()
    record = m.record("bot", u)
    record.running = False
    m._save(record)
    with background_computer_turn(u, "bot", "b"):
        assert m.ensure_running("bot", u) == instance  # The provider never actually stopped.
        assert not pause_background_computer()
    m.pause("bot", u)
    with background_computer_turn(u, "bot", "c") as stale:
        assert m.ensure_running("bot", u) == instance
        m.pause("bot", u)
        assert m.ensure_running("bot", u) == instance  # Same provider ID, new generation.
        assert not pause_background_computer(stale) and driver.state(instance) == "running"


def test_background_handoff_rechecks_owner_and_never_stops_on_pause_failure(
    sole_computer, monkeypatch
):
    from octop.infra.cloud.computers.handoff import (
        background_computer_turn,
        pause_background_computer,
    )

    m, driver, billing, _, u, db = sole_computer
    with background_computer_turn(u, "bot", "a"):
        instance = m.ensure_running("bot", u)

        def unavailable(_):
            raise RuntimeError("provider busy")

        with monkeypatch.context() as temporary:
            temporary.setattr(driver, "pause", unavailable)
            assert not pause_background_computer()
            assert ("stop", instance) not in driver.calls and not billing.settled
    m.pause("bot", u)
    second = m._services.user_repo.create(username="b", role="user")
    with background_computer_turn(u, "bot", "b"):
        m.ensure_running("bot", u)
        with db.transaction() as cx:
            cx.execute("UPDATE agents SET user_id = ? WHERE agent_id = ?", (second, "bot"))
        assert not pause_background_computer() and driver.state(instance) == "running"


def test_background_handoff_inflight_and_racing_foreground(sole_computer, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from octop.infra.cloud.computers.handoff import (
        background_computer_turn,
        pause_background_computer,
    )

    m, driver, _, _, u, _ = sole_computer
    with background_computer_turn(u, "bot", "a"):
        # Even this turn's own pending callback cannot cut a still-running I/O operation.
        assert not m.use("bot", u, lambda _driver, _instance: pause_background_computer())
        assert m.record("bot", u).running
    m.pause("bot", u)
    pause_entered, allow_pause, foreground_entered = Event(), Event(), Event()
    original_pause = driver.pause

    def hold(instance):
        pause_entered.set()
        assert allow_pause.wait(5)
        original_pause(instance)

    def foreground():
        foreground_entered.set()
        return m.run("bot", u, "foreground", 5)

    monkeypatch.setattr(driver, "pause", hold)
    with background_computer_turn(u, "bot", "b") as turn, ThreadPoolExecutor(2) as pool:
        instance = m.ensure_running("bot", u)
        release = pool.submit(pause_background_computer, turn)
        assert pause_entered.wait(5)
        other = pool.submit(foreground)
        try:
            assert foreground_entered.wait(5) and not other.done()
        finally:
            allow_pause.set()
        assert release.result(timeout=5)
        assert other.result(timeout=5) == (0, "ran foreground")
        assert driver.state(instance) == "running"


def test_other_process_invalidates_the_entire_controller_generation(sole_computer):
    import subprocess
    import sys

    from octop.infra.cloud.computers.handoff import (
        background_computer_turn,
        pause_background_computer,
    )

    m, _, _, _, u, db = sole_computer
    with background_computer_turn(u, "bot", "a") as turn:
        m.ensure_running("bot", u)
        assert turn.manager is m
        command = (
            "from pathlib import Path; import sys; "
            "from octop.infra.cloud.computers.handoff import SingleComputerController; "
            "other = SingleComputerController(Path(sys.argv[1])); "
            "cm = other.exclusive(); assert not cm.__enter__(); cm.__exit__(None,None,None); "
            "other.close()"
        )
        subprocess.run([sys.executable, "-c", command, str(db.path)], check=True, timeout=8)
        assert not pause_background_computer(turn) and m.record("bot", u).running
    m.pause("bot", u)
    with background_computer_turn(u, "bot", "b") as second_turn:
        m.ensure_running("bot", u)
        assert second_turn.manager is None and not pause_background_computer()


def test_foreground_command_already_in_progress_owns_its_whole_operation(sole_computer):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from octop.infra.cloud.computers.handoff import (
        background_computer_turn,
        pause_background_computer,
    )

    manager, driver, _, _, owner, _ = sole_computer
    entered, finish = Event(), Event()

    def action(_driver, _instance):
        entered.set()
        assert finish.wait(5)

    with background_computer_turn(owner, "bot", "cron") as turn, ThreadPoolExecutor(1) as pool:
        instance = manager.ensure_running("bot", owner)
        action_future = pool.submit(manager.use, "bot", owner, action)
        try:
            assert entered.wait(5)
            assert not pause_background_computer(turn)
            assert driver.state(instance) == "running"
        finally:
            finish.set()
        action_future.result(timeout=5)
        assert not pause_background_computer(turn)


def test_handoff_after_restart_or_unknown_controller_cannot_pause(sole_computer, setup):
    from octop.infra.cloud.computers.handoff import (
        SingleComputerController,
        background_computer_turn,
        pause_background_computer,
    )

    manager, driver, billing, clock, owner, db = sole_computer
    with background_computer_turn(owner, "bot", "initial") as stale:
        manager.ensure_running("bot", owner)
        manager.close()
        replacement = computers.ComputerManager(
            manager._services,
            driver,
            billing=billing,
            clock=clock,
            controller=SingleComputerController(db.path),
        )
        try:
            assert not pause_background_computer(stale)
            with background_computer_turn(owner, "bot", "replacement"):
                replacement.ensure_running("bot", owner)
                assert not pause_background_computer()
        finally:
            replacement.close()
    unfenced = setup[0]
    with background_computer_turn(7, "bot1", "unknown") as unknown:
        unfenced.ensure_running("bot1", 7)
        assert unknown.manager is None and not pause_background_computer()


def test_provider_state_must_still_be_running_at_handoff(sole_computer):
    from octop.infra.cloud.computers.handoff import (
        background_computer_turn,
        pause_background_computer,
    )

    m, driver, _, _, u, _ = sole_computer
    with background_computer_turn(u, "bot", "a"):
        instance = m.ensure_running("bot", u)
        driver.states[instance] = "paused"
        assert not pause_background_computer() and ("pause", instance) not in driver.calls


@pytest.mark.parametrize("confirmed_today", [False, True])
def test_stale_unpaid_notice_gives_idle_its_own_delivered_grace(
    setup: Any, monkeypatch: pytest.MonkeyPatch, confirmed_today: bool
) -> None:
    manager, driver, _, clock = setup
    monkeypatch.setenv("OCTOP_COMPUTER_RECLAIM", "on")
    monkeypatch.setenv("OCTOP_DISK_BILLING", "off")
    day = 86400
    active = clock.now
    clock.now += 41 * day
    # A previously delivered insufficient-balance warning reached its own deadline yesterday.
    # A disabled billing switch must invalidate even a same-day balance result.
    confirmed = computers.beijing_day(clock.now if confirmed_today else clock.now - day)
    record = computers.ComputerRecord(
        agent_id="bot",
        user_id=1,
        instance_id="synthetic",
        active_at=active,
        reminded_at=clock.now - 8 * day,
        reclaim_at=clock.now - day,
        reclaim_reason="unpaid",
        disk_insufficient_day=confirmed,
        disk_failed_day=computers.beijing_day(active),
    )
    driver.states["synthetic"] = "paused"
    manager._save(record)
    assert manager.reclaim_status(record) == (41, "reminded", clock.now + 7 * day)
    sent = []

    def notify(record: Any, deadline: float) -> bool:
        sent.append((record.reclaim_reason, deadline))
        return len(sent) > 1

    manager.remind = notify
    manager._reclaim_tick("bot", 1, clock.now)
    assert manager.record("bot", 1).reminded_at is None
    clock.now += day
    manager._reclaim_tick("bot", 1, clock.now)
    fresh = manager.record("bot", 1)
    assert fresh.reclaim_reason == "idle" and fresh.reminded_at == clock.now
    assert sent == [("idle", clock.now + 6 * day), ("idle", clock.now + 7 * day)]
    assert fresh.reclaim_at == clock.now + 7 * day
    clock.now = fresh.reclaim_at - 1
    manager._reclaim_tick("bot", 1, clock.now)
    assert driver.state("synthetic") == "paused"
    clock.now += 1
    manager._reclaim_tick("bot", 1, clock.now)
    assert driver.state("synthetic") == "gone" and len(sent) == 2


def test_waiting_for_first_balance_result_after_midnight_preserves_prior_notice(
    setup: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime

    manager, driver, billing, clock = setup
    monkeypatch.setenv("OCTOP_COMPUTER_RECLAIM", "on")
    monkeypatch.setenv("OCTOP_DISK_BILLING", "on")
    last = datetime(2026, 11, 20, 15, 59, tzinfo=UTC).timestamp()
    end = last + 2 * 60
    billing.disk_down = True
    driver.disk_size = 40
    driver.states["disk"] = "paused"
    record = computers.ComputerRecord(
        agent_id="bot",
        user_id=1,
        instance_id="disk",
        active_at=last - 45 * 86400,
        disk_failed_day=computers.beijing_day(last - 30 * 86400),
        disk_insufficient_day=computers.beijing_day(last),
        disk_retry_at=last + computers.DISK_RETRY_SECONDS,
        reclaim_reason="unpaid",
        reminded_at=end - 7 * 86400,
        reclaim_at=end,
    )
    manager._save(record)
    calls = []
    manager.remind = lambda *_: calls.append("duplicate") or True
    clock.now = end
    manager.tick()
    transient = manager.record("bot", 1)
    assert transient.reclaim_at == end and transient.reminded_at == record.reminded_at
    assert driver.state("disk") == "paused" and not calls
    clock.now = last + computers.DISK_RETRY_SECONDS
    manager.tick()
    assert driver.state("disk") == "gone" and not calls


def test_model_checks_handback_before_another_action(setup: Any) -> None:
    manager, _, _, _ = setup
    manager.ensure_running("bot1", 7)
    manager.set_takeover("bot1", 7, True)

    def work(*args: Any) -> str:
        return "action"

    def review(*args: Any) -> tuple[str, bool]:
        return "still private", False

    assert manager.model_screen("bot1", 7, "taken", work, review) == "taken"
    manager.release_takeover_if_held("bot1", 7)
    assert manager.model_screen("bot1", 7, "taken", work, review) == "still private"
    assert manager.record("bot1", 7).check_handoff_frame
    assert manager.model_screen("bot1", 7, "taken", work, lambda *_: ("checked", True)) == "checked"
    assert manager.model_screen("bot1", 7, "taken", work, review) == "action"


@pytest.mark.parametrize("expiry_observer", ["viewing", "model_screen", "tick"])
def test_expired_control_and_reclaimed_control_each_require_review(
    setup: Any, expiry_observer: str
) -> None:
    manager, _, _, clock = setup
    manager.ensure_running("bot1", 7)
    manager.set_takeover("bot1", 7, True)
    clock.now += computers.VIEWER_GRACE_SECONDS + 1

    def observe() -> str:
        return manager.model_screen(
            "bot1", 7, "human control", lambda *_: "ordinary frame", lambda *_: ("review", True)
        )

    if expiry_observer == "viewing":
        manager.viewing("bot1", 7)
    elif expiry_observer == "tick":
        manager.tick()
    assert observe() == "review"
    assert not manager.record("bot1", 7).takeover
    manager.viewing("bot1", 7)
    assert observe() == "ordinary frame"

    manager.set_takeover("bot1", 7, True)
    assert observe() == "human control"
    manager.release_takeover_if_held("bot1", 7)
    assert manager.record("bot1", 7).check_handoff_frame
    assert observe() == "review"
    assert observe() == "ordinary frame"


def test_office_inspection_only_borrows_the_current_unattended_instance(setup: Any) -> None:
    from octop.infra.cloud.computers.office import OfficePreviewError

    manager, driver, billing, _clock = setup
    computer = CloudComputer(manager, user_id=7, agent_id="bot1")
    with pytest.raises(OfficePreviewError, match="handed back"):
        computer.office_preview("generated/report.docx", "abc")
    assert driver.calls == [] and billing.reserved == []
    instance = manager.ensure_running("bot1", 7)
    manager.set_takeover("bot1", 7, True)
    with pytest.raises(OfficePreviewError, match="handed back"):
        computer.office_preview("generated/report.docx", "abc")
    manager.set_takeover("bot1", 7, False)
    assert manager.use("bot1", 7, lambda _, current: current, start=False) == instance
    manager.pause("bot1", 7)
    before = list(driver.calls)
    with pytest.raises(OfficePreviewError, match="handed back"):
        computer.office_preview("generated/report.docx", "abc")
    assert driver.calls == before and len(billing.reserved) == 1
