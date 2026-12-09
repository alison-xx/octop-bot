import json
import os
from pathlib import Path

import pytest

from octop.infra.enterprise import instances
from octop.infra.enterprise.instances import Instance, instance_for, parse_index


def test_parse_index_keeps_only_well_formed_https_entries() -> None:
    index = parse_index(
        {
            "version": 1,
            "instances": [
                {"org_id": "org-a", "url": "https://acme.bot.lynxce.cn/", "status": "active"},
                {"org_id": "org-b", "url": "http://b.example", "status": "active"},
                {"org_id": "org-c", "url": "https://c.example", "status": "deleted"},
                {"org_id": "", "url": "https://d.example", "status": "active"},
                {"org_id": "org-e", "url": "https://u:p@e.example", "status": "active"},
                {"org_id": "org-f", "url": "https://f.example/path?x=1", "status": "sleeping"},
                {"org_id": "org-g", "url": "https://g.example", "status": []},
                {"org_id": "org-h", "url": "https://h.example", "status": {"a": 1}},
                "junk",
            ],
        }
    )
    assert index == {
        "org-a": Instance(url="https://acme.bot.lynxce.cn", status="active"),
        "org-f": Instance(url="https://f.example", status="sleeping"),
    }
    assert parse_index([]) == {}
    assert parse_index({"instances": "x"}) == {}


def test_instance_for_reads_the_index_again_after_it_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instances, "_cached", None)
    path = tmp_path / "index.json"
    monkeypatch.delenv(instances.ENV, raising=False)
    assert instance_for("org-a") is None  # not configured

    monkeypatch.setenv(instances.ENV, str(path))
    assert instance_for("org-a") is None  # no file yet

    def write(status: str, mtime: int) -> None:
        row = {"org_id": "org-a", "url": "https://acme.example", "status": status}
        path.write_text(json.dumps({"version": 1, "instances": [row]}), encoding="utf-8")
        os.utime(path, (mtime, mtime))

    write("preparing", 1_000)
    assert instance_for("org-a") == Instance(url="https://acme.example", status="preparing")
    write("active", 2_000)
    assert instance_for("org-a") == Instance(url="https://acme.example", status="active")
    assert instance_for("org-b") is None
    assert instance_for(None) is None

    path.write_text("{not json", encoding="utf-8")
    os.utime(path, (3_000, 3_000))
    assert instance_for("org-a") is None
