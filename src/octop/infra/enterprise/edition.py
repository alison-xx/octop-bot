"""Which accounts are cloud tenants.

A cloud tenant is a non-admin account on a cloud-mode server (``OCTOP_BOT_CLOUD``). The
server's own files, shells, browser and processes are closed to tenants. Enterprise members
on a Lynxce-hosted instance are tenants too; company policies take over in a later phase.
"""

from __future__ import annotations

from octop.infra.desktop import bot_cloud_enabled


def is_cloud_tenant_role(role: str | None) -> bool:
    """Whether an account with this ``users.role`` is a cloud tenant on this server."""
    return bot_cloud_enabled() and role != "admin"
