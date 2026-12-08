"""Enterprise audit: browse by category, export as CSV or JSON, and who may see it."""

from __future__ import annotations

import csv
import io

import pytest

from octop.infra.enterprise.roles import ORG_ADMIN_PERMISSIONS, seed_enterprise_roles
from tests.support.auth import create_user


@pytest.fixture
async def company(env, monkeypatch):
    c, srv, auth = env
    monkeypatch.setenv("OCTOP_BOT_ENTERPRISE", "1")
    seed_enterprise_roles(srv.services.db)
    ops = await create_user(
        c, auth, username="ops", role="org_admin", permissions=sorted(ORG_ADMIN_PERMISSIONS)
    )
    sales = await create_user(c, auth, username="sales")
    audit = srv.services.audit_repo
    audit.write(actor="sales", action="bot.tool", target="read_file", payload='{"status":"ok"}')
    audit.write(actor="sales", action="agent.create", target="b1")
    return c, srv, ops, sales


async def test_audit_routes_are_hidden_elsewhere(env):
    c, _srv, auth = env
    assert (await c.get("/api/enterprise/audit", headers=auth)).status_code == 404


async def test_members_cannot_read_the_audit_log(company):
    c, _srv, _ops, sales = company
    assert (await c.get("/api/enterprise/audit", headers=sales)).status_code == 403
    r = await c.get("/api/enterprise/audit/export", headers=sales)
    assert r.status_code == 403


async def test_filter_page_and_export(company):
    c, _srv, ops, _sales = company
    r = await c.get(
        "/api/enterprise/audit",
        headers=ops,
        params=[("category", "bot_action"), ("category", "bots"), ("actor", "sales")],
    )
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [i["action"] for i in items] == ["agent.create", "bot.tool"]
    assert items[1]["category"] == "bot_action"

    page = (await c.get("/api/enterprise/audit", headers=ops, params={"limit": 1})).json()
    assert len(page["items"]) == 1 and page["next_before_id"] is not None

    bad = await c.get("/api/enterprise/audit", headers=ops, params={"category": "nope"})
    assert bad.status_code == 422
    missing = await c.get("/api/enterprise/audit", headers=ops, params={"department_id": "x"})
    assert missing.status_code == 404

    r = await c.get(
        "/api/enterprise/audit/export",
        headers=ops,
        params={"format": "csv", "category": "bot_action"},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text.lstrip("﻿"))))
    assert rows[0][:3] == ["id", "time", "category"]
    assert [row[5] for row in rows[1:]] == ["bot.tool"]

    r = await c.get("/api/enterprise/audit/export", headers=ops, params={"format": "json"})
    assert r.status_code == 200
    assert {item["action"] for item in r.json()} >= {"bot.tool", "agent.create"}
    assert all(item["category"] for item in r.json())

    # The export is itself on the record.
    sec = await c.get("/api/enterprise/audit", headers=ops, params={"category": "security"})
    exports = [i for i in sec.json()["items"] if i["action"] == "audit.export"]
    assert len(exports) == 2 and exports[0]["actor"] == "ops"


async def test_action_recording_switch(company):
    c, srv, ops, sales = company
    r = await c.get("/api/enterprise/settings", headers=ops)
    assert r.status_code == 200
    assert r.json() == {"action_recording": False, "watermark": False}
    assert (await c.get("/api/enterprise/settings", headers=sales)).status_code == 403
    r = await c.patch("/api/enterprise/settings", headers=sales, json={"action_recording": True})
    assert r.status_code == 403

    r = await c.patch("/api/enterprise/settings", headers=ops, json={"action_recording": True})
    assert r.status_code == 200
    assert r.json() == {"action_recording": True, "watermark": False}
    from octop.infra.enterprise.action_recording import action_recording_enabled

    assert action_recording_enabled(srv.services.repos)
    sec = await c.get("/api/enterprise/audit", headers=ops, params={"category": "security"})
    assert [i["action"] for i in sec.json()["items"]] == ["enterprise.settings.update"]


async def test_watermark_reaches_members(company):
    c, _srv, ops, sales = company
    me = (await c.get("/api/enterprise/me", headers=sales)).json()
    assert me["watermark"] is False and me["watermark_label"] == "sales"

    r = await c.patch("/api/enterprise/settings", headers=ops, json={"watermark": True})
    assert r.status_code == 200 and r.json()["watermark"] is True
    me = (await c.get("/api/enterprise/me", headers=sales)).json()
    assert me["watermark"] is True and me["watermark_label"] == "sales"
