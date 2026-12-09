"""octop enterprise: the seat license of a private deployment, and the cloud's enterprise codes."""

from __future__ import annotations

import json as _json
import sys
from datetime import UTC, datetime
from pathlib import Path

import click

from octop.cli.support.errors import fail_octop
from octop.infra.errors import OctopError


@click.group()
def enterprise() -> None:
    """Enterprise edition (local DB)."""


@enterprise.group("license")
def license_group() -> None:
    """Seat license of a private deployment (OCTOP_BOT_ENTERPRISE=1)."""


def _day(ts: int | None) -> str | None:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d") if ts else None


def _status_json(status: object) -> dict[str, object]:
    from octop.infra.enterprise.license import LicenseStatus

    assert isinstance(status, LicenseStatus)
    found = status.license
    return {
        "state": status.state,
        "seat_limit": status.seat_limit,
        "seats_used": status.seats_used,
        "customer": found.customer if found else None,
        "license_id": found.license_id if found else None,
        "kind": found.kind if found else None,
        "expires": _day(found.expires_at) if found else None,
        "grace_ends": _day(status.grace_ends_at),
    }


@license_group.command("status")
def license_status_cmd() -> None:
    """Show the installed license and seat use."""
    from octop.cli.support.db import open_cli_services
    from octop.infra.enterprise.license import license_status

    with open_cli_services() as services:
        click.echo(
            _json.dumps(_status_json(license_status(services)), ensure_ascii=False, indent=2)
        )


@license_group.command("install")
@click.argument("source", type=click.Path(dir_okay=False, allow_dash=True))
def license_install_cmd(source: str) -> None:
    """Install a license from a file (``-`` reads standard input)."""
    from octop.cli.support.db import open_cli_services
    from octop.infra.enterprise.license import install_license

    text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    with open_cli_services() as services:
        try:
            status = install_license(services, text, actor="cli")
        except OctopError as exc:
            fail_octop(exc)
        click.echo(_json.dumps(_status_json(status), ensure_ascii=False, indent=2))


@enterprise.group("code")
def code_group() -> None:
    """Enterprise codes kept by Octop Bot cloud (operators only).

    These run inside a cloud slot, whose database role cannot change the schema, so they
    open the database without migrating it.
    """


@code_group.command("list")
def code_list_cmd() -> None:
    from octop.cli.support.db import open_cli_services
    from octop.infra.enterprise.codes import format_code, list_codes

    with open_cli_services(migrate=False) as services:
        rows = [
            {"code": format_code(c.code), "origin": c.origin, "name": c.name}
            for c in list_codes(services.settings_repo)
        ]
    click.echo(_json.dumps(rows, ensure_ascii=False, indent=2))


@code_group.command("add")
@click.option(
    "--origin", required=True, help="The company's server, e.g. https://octop.corp.example"
)
@click.option("--name", required=True, help="Company name shown to employees.")
@click.option("--code", default=None, help="Use this code instead of a generated one.")
def code_add_cmd(origin: str, name: str, code: str | None) -> None:
    """Register (or update) a company's code."""
    from octop.cli.support.db import open_cli_services
    from octop.infra.enterprise.codes import add_code, format_code

    with open_cli_services(migrate=False) as services:
        try:
            entry = add_code(services.settings_repo, origin=origin, name=name, code=code)
        except OctopError as exc:
            fail_octop(exc)
    click.echo(
        _json.dumps(
            {"code": format_code(entry.code), "origin": entry.origin, "name": entry.name},
            ensure_ascii=False,
            indent=2,
        )
    )


@code_group.command("remove")
@click.argument("code")
def code_remove_cmd(code: str) -> None:
    from octop.cli.support.db import open_cli_services
    from octop.infra.enterprise.codes import remove_code

    with open_cli_services(migrate=False) as services:
        if not remove_code(services.settings_repo, code):
            click.echo("error: unknown code", err=True)
            raise SystemExit(1)
    click.echo("removed")
