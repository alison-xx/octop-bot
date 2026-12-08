"""One rule decides who is a cloud tenant."""

import pytest

from octop.infra.enterprise.edition import is_cloud_tenant_role


@pytest.mark.parametrize(
    ("cloud", "role", "tenant"),
    [
        ("1", "user", True),
        ("1", "custom-role", True),
        ("1", None, True),
        ("1", "admin", False),
        ("", "user", False),
        ("", "admin", False),
    ],
)
def test_cloud_tenant_is_a_non_admin_on_a_cloud_server(
    monkeypatch: pytest.MonkeyPatch, cloud: str, role: str | None, tenant: bool
) -> None:
    monkeypatch.setenv("OCTOP_BOT_CLOUD", cloud)
    assert is_cloud_tenant_role(role) is tenant


def test_enterprise_flag_alone_does_not_make_tenants(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OCTOP_BOT_CLOUD", raising=False)
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    assert is_cloud_tenant_role("user") is False
