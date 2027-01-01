"""Bug e: the MCP server processes must get DB_PATH and TZ from us (the SDK only passes HOME, PATH, SHELL, TERM...)."""
import asyncio
import json
import sqlite3

import pytest

from agent.host import KiranaAgent


def test_tool_call_writes_to_our_db_path(db):
    async def go():
        async with KiranaAgent() as agent:
            res = await agent.sessions["customer_memory"].call_tool("create_customer", {"name": "Env Test", "phone": "90000 12345"})
            return json.loads(res.content[0].text)

    created = asyncio.run(go())
    row = sqlite3.connect(db).execute("SELECT name FROM customers WHERE id = ?", (created["customer_id"],)).fetchone()
    assert row == ("Env Test",)


@pytest.mark.parametrize("tz,expected", [(None, "Asia/Kolkata"), ("UTC", "UTC")])
def test_server_env(tmp_path, monkeypatch, tz, expected):
    from mcp.client.stdio import get_default_environment

    from agent.mcp_client import server_params

    monkeypatch.setenv("DB_PATH", str(tmp_path / "x.db"))
    monkeypatch.setenv("SOME_API_KEY", "secret")
    monkeypatch.delenv("TZ", raising=False)
    if tz:
        monkeypatch.setenv("TZ", tz)
    env = server_params("billing_server.py").env
    assert env == {**get_default_environment(), "DB_PATH": str(tmp_path / "x.db"), "TZ": expected}  # and no keys


def test_timezone_reaches_the_server(db, monkeypatch):
    """A bill made by the server is stamped in TZ, 14 hours ahead of UTC here."""
    from datetime import datetime, timedelta, timezone

    from agent.mcp_client import call_once

    monkeypatch.setenv("TZ", "Pacific/Kiritimati")
    b = asyncio.run(call_once("billing_server.py", "create_draft_bill", {"customer_id": 1, "items": [{"product_id": 1, "qty": 1}]}))
    made = sqlite3.connect(db).execute("SELECT created_at FROM bills WHERE id = ?", (b["bill_id"],)).fetchone()[0]
    want = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=14)
    assert abs(datetime.fromisoformat(made) - want) < timedelta(minutes=2)
