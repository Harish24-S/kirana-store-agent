"""Smoke test: connect to each MCP server over stdio as a real client, list tools, call one read-only tool.

Usage: uv run python scripts/smoke_mcp.py
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.mcp_client import connect, result_text  # noqa: E402

CHECKS = [  # server file, tool, args (all read-only)
    ("inventory_server.py", "search_products", {"query": "doodh", "limit": 2}),
    ("billing_server.py", "get_bill", {"bill_id": 1}),
    ("customer_server.py", "find_customer", {"query": "Rohan"}),
    ("supplier_server.py", "get_supplier_for_products", {"product_ids": [1, 4]}),
]


async def check(server: str, tool: str, args: dict) -> bool:
    async with connect(server) as (name, session):
        tools = [t.name for t in (await session.list_tools()).tools]
        print(f"== {name} ({server}) tools: {', '.join(tools)}")
        res = await session.call_tool(tool, args)
        text = result_text(res)
        out = json.dumps(json.loads(text), ensure_ascii=False) if text.startswith("{") else text
        print(f"   {tool}({json.dumps(args)}) -> {out[:300]}{'...' if len(out) > 300 else ''}")
        return not res.isError


async def main() -> int:
    ok = [await check(*c) for c in CHECKS]
    print(f"\n{sum(ok)}/{len(ok)} servers OK")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
