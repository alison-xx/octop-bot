"""octop enterprise code: runs against a hosted database it may not migrate."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from octop.cli.main import cli
from octop.cli.support import db as cli_db
from octop.cli.support.db import open_cli_services


def test_code_commands_leave_the_schema_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with open_cli_services(tmp_path):
        pass  # the schema exists, as in a cloud slot

    def refuse(_db: object) -> None:
        # A cloud slot's database role cannot run DDL; any migration attempt fails there.
        raise AssertionError("enterprise code commands must not migrate")

    monkeypatch.setattr(cli_db, "run_migrations", refuse)
    monkeypatch.setenv("OCTOP_HOME", str(tmp_path))
    runner = CliRunner()

    added = runner.invoke(
        cli,
        ["enterprise", "code", "add", "--origin", "https://octop.corp.test", "--name", "示例公司"],
    )
    assert added.exit_code == 0, added.output
    code = json.loads(added.output)["code"]

    listed = runner.invoke(cli, ["enterprise", "code", "list"])
    assert listed.exit_code == 0, listed.output
    assert json.loads(listed.output) == [
        {"code": code, "origin": "https://octop.corp.test", "name": "示例公司"}
    ]

    removed = runner.invoke(cli, ["enterprise", "code", "remove", code])
    assert removed.exit_code == 0, removed.output
    assert json.loads(runner.invoke(cli, ["enterprise", "code", "list"]).output) == []
