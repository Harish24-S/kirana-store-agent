"""MCP client side: start the 4 servers over stdio and talk to them. Used by the agent host, the UI and the scripts.

    async with connect("billing_server.py") as (name, session): ...      # one server
    servers = McpServers(); sessions = await servers.start(); ...; await servers.close()      # all four
    result = await call_once("billing_server.py", "get_bill", {"bill_id": 1})      # one call, then disconnect
"""
import json
import os
import sys
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import get_default_environment, stdio_client

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common.db import ROOT, db_path  # noqa: E402

SERVER_FILES = ["inventory_server.py", "billing_server.py", "customer_server.py", "supplier_server.py"]


def server_params(server_file: str) -> StdioServerParameters:
    """How to start one server. Server processes inherit only a few safe variables (HOME, PATH...), so the DB they
    must use and the shop's timezone are passed explicitly. API keys are deliberately not passed."""
    env = {**get_default_environment(), "DB_PATH": str(db_path()), "TZ": os.getenv("TZ") or "Asia/Kolkata"}
    return StdioServerParameters(command=sys.executable, args=[str(ROOT / "servers" / server_file)], cwd=str(ROOT), env=env)


@asynccontextmanager
async def connect(server_file: str):
    """Yields (server name, initialised session): names are inventory, billing, customer_memory, supplier."""
    with open(os.devnull, "w") as errlog:
        async with stdio_client(server_params(server_file), errlog=errlog) as (read, write):
            async with ClientSession(read, write) as session:
                yield (await session.initialize()).serverInfo.name, session


class McpServers:
    """All four servers, open until close()."""

    def __init__(self):
        self.stack: AsyncExitStack | None = None

    async def start(self) -> dict[str, ClientSession]:
        self.stack = AsyncExitStack()
        return dict([await self.stack.enter_async_context(connect(f)) for f in SERVER_FILES])

    async def close(self):
        if self.stack:
            await self.stack.aclose()
            self.stack = None


def result_text(res) -> str:
    return "\n".join(c.text for c in res.content if getattr(c, "type", "") == "text")


async def call_once(server_file: str, tool: str, args: dict) -> dict:
    """One tool call on a short-lived connection. Returns the tool's dict, or {"error": ...}."""
    async with connect(server_file) as (_, session):
        res = await session.call_tool(tool, args)
    text = result_text(res)
    try:
        return {"error": text[:300]} if res.isError else json.loads(text)
    except json.JSONDecodeError:
        return {"error": text[:300]}
