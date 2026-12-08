"""``/auth/me`` tells the dashboard when the account is an Octop Bot cloud tenant."""

from types import SimpleNamespace

import pytest

from octop.api.routers import auth


def _user() -> SimpleNamespace:
    return SimpleNamespace(id=7, username="tenant", role="user", display_name="T")


@pytest.fixture(autouse=True)
def _permissions(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "effective_permissions", lambda user: ["bridge", "experts"])


def test_cloud_tenant_gets_the_flag_and_no_bridge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "is_cloud_tenant", lambda user: True)
    body = auth._user_json(_user())
    assert body["cloud_tenant"] is True
    assert body["permissions"] == ["experts"]


def test_other_accounts_keep_bridge(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth, "is_cloud_tenant", lambda user: False)
    body = auth._user_json(_user())
    assert body["cloud_tenant"] is False
    assert body["permissions"] == ["bridge", "experts"]
