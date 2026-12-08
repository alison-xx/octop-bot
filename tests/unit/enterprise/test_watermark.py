"""The watermark label and switch."""

from __future__ import annotations

import pytest

from octop.infra.db.services import RepoBundle
from octop.infra.enterprise.watermark import set_watermark, watermark_enabled, watermark_label


def test_label() -> None:
    assert watermark_label("u123", "王小明") == "王小明 · u123"
    assert watermark_label("u123", None) == "u123"
    assert watermark_label("u123", "u123") == "u123"
    assert len(watermark_label("u", "名" * 100)) == 60


def test_switch_only_on_an_enterprise_instance(
    repos: RepoBundle, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_watermark(repos, True)
    monkeypatch.delenv("OCTOP_BOT_ENTERPRISE", raising=False)
    assert watermark_enabled(repos) is False
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    assert watermark_enabled(repos) is True
    set_watermark(repos, False)
    assert watermark_enabled(repos) is False
