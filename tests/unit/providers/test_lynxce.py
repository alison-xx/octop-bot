"""Lynxce only exposes the billing identity's accessible chat models to Octop."""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock

import pytest

from octop.config import OctopConfig
from octop.infra.agents.providers import lynxce
from octop.infra.agents.providers.lynxce import lynxce_chat_models
from octop.infra.auth import lynxce as oauth
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.services import build_shared_services
from octop.infra.errors import ErrorCode, OctopError
from octop.infra.utils.paths import PathLayout


def test_account_catalog_keeps_text_and_excludes_other_api_endpoints() -> None:
    data = [
        {"id": "shared-name", "modality": "image"},
        {"id": "shared-name", "object": "model", "owned_by": "team"},
        {"id": "new-chat", "modality": "text", "name": "New chat"},
        {"id": "shared-name"},
        *(
            {"id": f"aux-{kind}", "modality": kind}
            for kind in ("speech", "embedding", "audio", "video")
        ),
        {"id": "", "modality": "text"},
    ]
    assert lynxce_chat_models({"object": "list", "data": data}) == [
        {"id": "shared-name", "name": "shared-name"},
        {"id": "new-chat", "name": "New chat"},
    ]
    assert lynxce_chat_models({"data": [{"id": "second-account-only"}]}) == [
        {"id": "second-account-only", "name": "second-account-only"},
    ]
    assert lynxce_chat_models({"data": []}) == []
    with pytest.raises(ValueError):
        lynxce_chat_models({"error": {"code": "unauthorized"}})


@pytest.fixture
def accounts(tmp_path, monkeypatch):
    monkeypatch.setenv("OCTOP_DESKTOP_SHELL", "1")
    monkeypatch.setenv("OCTOP_DESKTOP_PRODUCT", "bot")
    pool = SqlitePool(tmp_path / "octop.db")
    run_migrations(pool)
    services = build_shared_services(db=pool, paths=PathLayout(tmp_path), config=OctopConfig())
    grants = {1: "first-login", 2: "other-account"}
    monkeypatch.setattr(oauth, "connection_id", lambda _, uid: grants.get(uid))
    monkeypatch.setattr(
        lynxce, "_models", AsyncMock(return_value=[{"id": "tencent/chat", "name": "Chat"}])
    )
    yield services, grants
    pool.close()


async def test_private_clients_follow_token_refresh_and_refuse_a_different_account(
    accounts, monkeypatch
):
    services, grants = accounts
    await lynxce.select_account_model(services, 1, "tencent/chat")
    selected = lynxce.account_selection(services, 1)
    assert lynxce.account_selection(services, 2) is None
    await lynxce.select_account_model(services, 2, "tencent/chat")
    other = lynxce.account_selection(services, 2)
    tokens = {1: "first-access", 2: "other-access"}

    async def get_token(_, uid, *, expected_connection_id):
        assert grants[uid] == expected_connection_id
        return tokens[uid]

    monkeypatch.setattr(oauth, "get_access_token", get_token)
    alice, bob = selected.provider(services).api_key, other.provider(services).api_key
    assert await asyncio.gather(alice(), bob()) == ["first-access", "other-access"]
    tokens[1] = "refreshed"
    assert await alice() == "refreshed"
    grants[1] = "new-personal-login"
    assert lynxce.selected_account_model(services, 1) is None
    with pytest.raises(OctopError, match="Lynxce") as exc:
        await alice()
    assert exc.value.code == ErrorCode.CONNECTOR_AUTH_REQUIRED
    with pytest.raises(OctopError):
        await selected.provider(None).api_key()
    assert await bob() == "other-access"
    assert services.provider_repo.list_all() == []


@pytest.mark.parametrize("action", ["logout", "switch-account", "switch-provider"])
async def test_inflight_model_discovery_cannot_restore_a_cleared_or_replaced_selection(
    accounts, monkeypatch, action
):
    services, grants = accounts
    started, released = asyncio.Event(), asyncio.Event()

    async def catalog(*_):
        started.set()
        await released.wait()
        return [{"id": "tencent/chat", "name": "Chat"}]

    monkeypatch.setattr(lynxce, "_models", catalog)
    select = asyncio.create_task(lynxce.select_account_model(services, 1, "tencent/chat"))
    await started.wait()
    if action == "logout":
        del grants[1]
    elif action == "switch-account":
        grants[1] = "replacement"
    else:
        lynxce.clear_account_model(services, 1)
    released.set()
    with pytest.raises(OctopError):
        await select
    assert lynxce.selected_account_model(services, 1) is None


async def test_full_dashboard_and_cli_ignore_an_existing_bot_billing_choice(accounts, monkeypatch):
    services, _ = accounts
    await lynxce.select_account_model(services, 1, "tencent/chat")
    assert lynxce.selected_account_model(services, 1) == "tencent/chat"
    monkeypatch.setenv("OCTOP_DESKTOP_PRODUCT", "octop")
    assert lynxce.account_selection(services, 1) is None
    monkeypatch.setenv("OCTOP_DESKTOP_PRODUCT", "bot")
    monkeypatch.delenv("OCTOP_DESKTOP_SHELL")
    assert lynxce.account_selection(services, 1) is None


def test_lynxce_api_key_preset_is_listed_first_and_openai_compatible():
    from octop.infra.agents.providers.presets import load_provider_presets

    presets = load_provider_presets()
    lynxce = presets[0]
    assert lynxce["id"] == "lynxce"
    assert [p["id"] for p in presets].count("lynxce") == 1
    assert lynxce["base_url"] == "https://api.lynxce.cn/api/v1"
    assert lynxce["protocol"] == "openai"
    assert lynxce["api_key_prefix"] == "sk-"
    assert lynxce["logo_id"] == "lynxce"
    ids = [m["id"] for m in lynxce["models"]]
    assert "deepseek-flash" in ids and len(ids) == len(set(ids))
    # Callers mutate presets (reasoning flags); the module constant stays untouched.
    lynxce["models"].clear()
    assert load_provider_presets()[0]["models"]


async def test_desktop_sign_in_chats_through_the_account_key_without_a_browser_grant(
    accounts, monkeypatch
):
    """One Lynxce sign-in on the desktop brings the account's models; sign-out takes them away."""
    from octop.infra.cloud.bot_cloud import accounts as cloud_accounts

    services, grants = accounts
    grants.clear()  # no browser (OAuth) grant at all
    minted: list[str] = []

    async def mint(_services, user_id, _body):
        minted.append(f"sk-key-{len(minted)}")
        return {"id": f"key-{user_id}-{len(minted)}", "secret": minted[-1]}

    monkeypatch.setattr(cloud_accounts.lynxce_cloud, "create_model_key", mint)
    monkeypatch.setattr(
        lynxce, "_cloud_models", AsyncMock(return_value=[{"id": "deepseek-flash", "name": "D"}])
    )

    assert await lynxce.adopt_cloud_account(services, 1, "acct-a") is True
    selected = lynxce.account_selection(services, 1)
    assert isinstance(selected, lynxce.CloudAccountModel)
    assert selected.model_id == cloud_accounts.cloud_model_id()
    assert lynxce.has_cloud_key(services, 1)
    assert lynxce.pays_with_account_credits(services.settings_repo, services.user_repo, 1)

    # Signing in again with the same account keeps the key and the chosen model.
    assert await lynxce.select_account_model(services, 1, "deepseek-flash") == "deepseek-flash"
    assert await lynxce.adopt_cloud_account(services, 1, "acct-a") is False
    assert minted == ["sk-key-0"]

    # A different Lynxce account never reuses the previous account's key.
    await lynxce.adopt_cloud_account(services, 1, "acct-b")
    assert minted == ["sk-key-0", "sk-key-1"]
    assert cloud_accounts.load_model_key(services, 1).secret == "sk-key-1"

    lynxce.release_cloud_account(services, 1)
    assert not lynxce.has_cloud_key(services, 1)
    assert lynxce.account_selection(services, 1) is None
    assert not lynxce.pays_with_account_credits(services.settings_repo, services.user_repo, 1)


async def test_desktop_sign_out_revokes_its_key_and_sign_in_cleans_up_a_lost_one(
    accounts, monkeypatch
):
    """Each sign-in no longer leaves a key behind in the Lynxce account."""
    from octop.infra.cloud.bot_cloud import accounts as cloud_accounts

    services, _grants = accounts
    name = cloud_accounts.key_name(services, 1)
    live: dict[str, str] = {"phone": "Octop Bot 云端 · 0a0a0a"}  # another device's key
    revoked: list[str] = []

    async def mint(_services, _user_id, body):
        key_id = f"key-{len(live)}"
        live[key_id] = body["name"]
        return {"id": key_id, "secret": f"sk-{key_id}"}

    async def listing(_services, _user_id):
        return {"items": [{"id": i, "name": n, "lastUsedAt": "x"} for i, n in live.items()]}

    async def revoke(_services, _user_id, key_id):
        revoked.append(key_id)
        del live[key_id]

    monkeypatch.setattr(cloud_accounts.lynxce_cloud, "create_model_key", mint)
    monkeypatch.setattr(cloud_accounts.lynxce_cloud, "list_model_keys", listing)
    monkeypatch.setattr(cloud_accounts.lynxce_cloud, "revoke_model_key", revoke)

    await lynxce.adopt_cloud_account(services, 1, "acct-a")
    assert live == {"phone": "Octop Bot 云端 · 0a0a0a", "key-1": name}

    # Signing out for another account is refused later; the key stays.
    await lynxce.revoke_cloud_key(services, 1, "acct-b")
    assert revoked == []
    # Signing out revokes the key, so signing in again leaves one key, not two.
    await lynxce.revoke_cloud_key(services, 1, "acct-a")
    lynxce.release_cloud_account(services, 1)
    assert revoked == ["key-1"]
    await lynxce.revoke_cloud_key(services, 1)  # nothing left to revoke
    await lynxce.adopt_cloud_account(services, 1, "acct-a")
    assert live == {"phone": "Octop Bot 云端 · 0a0a0a", "key-1": name}

    # A key this desktop lost (sign-out while Lynxce was down) is revoked at the next sign-in.
    lynxce.release_cloud_account(services, 1)
    await lynxce.adopt_cloud_account(services, 1, "acct-a")
    assert revoked == ["key-1", "key-1"]
    assert sorted(live) == ["key-1", "phone"]


async def test_desktop_sign_in_keeps_a_model_the_user_already_chose(accounts, monkeypatch):
    from octop.infra.cloud.bot_cloud import accounts as cloud_accounts

    services, _grants = accounts
    monkeypatch.setattr(
        cloud_accounts.lynxce_cloud,
        "create_model_key",
        AsyncMock(return_value={"id": "k", "secret": "sk-x"}),
    )
    assert await lynxce.select_account_model(services, 1, "tencent/chat") == "tencent/chat"
    assert await lynxce.adopt_cloud_account(services, 1, "acct-a") is False
    assert lynxce.account_selection(services, 1).model_id == "tencent/chat"


def test_octop_bot_chats_only_on_the_tencent_line(monkeypatch):
    from octop.infra.cloud.bot_cloud import accounts as cloud_accounts

    monkeypatch.delenv("OCTOP_BOT_CLOUD_MODEL", raising=False)
    default = "tencent/deepseek-v4.1-flash-1017"
    assert cloud_accounts.cloud_model_id() == default
    # A choice saved before Lynxce moved Octop Bot to its Tencent line falls back to the default.
    assert cloud_accounts.lynxce_chat_model("deepseek-flash") == default
    assert cloud_accounts.lynxce_chat_model(None) == default
    # So does Token Plan Auto, retired on 2026-12-04.
    assert cloud_accounts.lynxce_chat_model("tencent/auto") == default
    assert cloud_accounts.lynxce_chat_model("tencent/kimi-k3") == "tencent/kimi-k3"


def test_lynxce_requests_say_they_come_from_octop_bot():
    for model in (
        lynxce.AccountModel(1, "grant", "tencent/auto"),
        lynxce.CloudAccountModel(1, "cloud", "tencent/auto"),
    ):
        assert model.provider(None).headers == {"X-Lynxce-App": "octopbot"}


def _stub_gateway(seen: list[str]) -> ThreadingHTTPServer:
    """An OpenAI-compatible chat endpoint on loopback that records the bearer it got."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - http.server naming
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            seen.append(self.headers.get("Authorization") or "")
            body = json.dumps(
                {
                    "id": "c1",
                    "object": "chat.completion",
                    "created": 0,
                    "model": "tencent/chat",
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": "distilled"},
                            "finish_reason": "stop",
                        }
                    ],
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_memory_distillation_answers_without_thinking_first():
    from octop_harness.config import HarnessAgentConfig

    model = lynxce.CloudAccountModel(7, "cloud", "tencent/chat")
    config = model.harness_config(HarnessAgentConfig(), None)
    assert config.memory_aux_extra_body == {"thinking": {"type": "disabled"}}
    chosen = model.harness_config(HarnessAgentConfig(memory_aux_thinking="on"), None)
    assert chosen.memory_aux_extra_body is None
    other = lynxce.CloudAccountModel(7, "cloud", "gpt-5").harness_config(HarnessAgentConfig(), None)
    assert other.memory_aux_extra_body is None


async def test_memory_distillation_calls_the_tenant_model_synchronously(monkeypatch):
    """Distillation invokes its model from a worker thread; the key still comes from the loop."""
    from octop_harness.config import HarnessAgentConfig
    from octop_harness.llm.factory import ChatModelFactory
    from octop_harness.memory.llm_client import HarnessAgentLLMClient

    fetched_on: list[str] = []

    async def key(_services, user_id):
        fetched_on.append(threading.current_thread().name)
        return f"sk-tenant-{user_id}"

    monkeypatch.setattr(lynxce, "cloud_model_key", key)
    seen: list[str] = []
    server = _stub_gateway(seen)
    monkeypatch.setattr(lynxce, "GATEWAY_URL", f"http://127.0.0.1:{server.server_port}/v1")
    model = lynxce.CloudAccountModel(7, "cloud", "tencent/chat")
    config = model.harness_config(HarnessAgentConfig(), object(), "A1")
    factory = ChatModelFactory(config.providers)
    try:
        assert [p.id for p in config.providers] == ["lynxce", lynxce.MEMORY_PROVIDER_ID]
        assert config.default_model == "lynxce/tencent/chat"
        assert config.memory_aux_light_model == config.memory_aux_heavy_model == model.memory_ref
        client = HarnessAgentLLMClient(factory, light_model=config.memory_aux_light_model)
        out = await asyncio.to_thread(client.call_llm, "summarise", tier="light")
    finally:
        await factory.aclose()
        server.shutdown()
        server.server_close()
    assert out == "distilled"
    assert seen == ["Bearer sk-tenant-7"]
    assert fetched_on == [threading.main_thread().name]


async def test_blocking_key_refuses_to_wait_on_its_own_loop():
    async def fetch() -> str:
        return "token"

    key = lynxce.blocking_key(fetch)
    assert await asyncio.to_thread(key) == "token"
    with pytest.raises(RuntimeError, match="block the event loop"):
        key()


def test_blocking_key_built_off_a_loop_fetches_on_its_own():
    async def fetch() -> str:
        await asyncio.sleep(0)
        return "token"

    assert lynxce.blocking_key(fetch)() == "token"


async def test_blocking_key_keeps_the_sign_in_error():
    from octop_harness.config import HarnessAgentConfig

    config = lynxce.CloudAccountModel(1, "cloud", "tencent/chat").harness_config(
        HarnessAgentConfig(), None
    )
    key = config.providers[1].api_key
    with pytest.raises(OctopError) as exc:
        await asyncio.to_thread(key)
    assert exc.value.code == ErrorCode.CONNECTOR_AUTH_REQUIRED
