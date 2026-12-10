"""End-to-end demo scripts against the real LLMs (Groq models, Gemini fallback) and the real MCP servers.

Asserts on the DB and the trace, never on exact wording. Uses data/kirana.db (reset before each script)
and real API quota, so it is skipped unless E2E=1:

    E2E=1 uv run pytest tests/test_e2e_demo.py -v          # each script E2E_RUNS times (default 3)
"""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from agent.host import KiranaAgent  # noqa: E402
from common.db import get_conn, walk_in_customer_id  # noqa: E402
from seed import seed  # noqa: E402

pytestmark = pytest.mark.skipif(os.getenv("E2E") != "1", reason="real LLM calls: set E2E=1")
RUNS = range(int(os.getenv("E2E_RUNS", "3")))
PAUSE = float(os.getenv("E2E_PAUSE", "20"))  # between LLM turns: each Groq model has an 8k tokens/min bucket

ROHAN = {"id": 1, "name": "Rohan Sharma"}
PRIYA = {"id": 2, "name": "Priya Iyer"}
ABDUL = {"id": 3, "name": "Abdul Khan"}
AGENT = KiranaAgent()  # one instance for every script, like the UI: model rotation state carries over
_last_llm_turn = [0.0]


def q(sql: str, args=()) -> list[dict]:
    with get_conn() as conn:
        return conn.execute(sql, args).fetchall()


def product(pid: int) -> dict:
    return q("SELECT * FROM products WHERE id = ?", (pid,))[0]


def bill_items(bill_id: int) -> dict[str, int]:
    """{product name: qty} of a bill, from the DB."""
    b = q("SELECT items_json FROM bills WHERE id = ?", (bill_id,))[0]
    return {i["name"]: i["qty"] for i in json.loads(b["items_json"])}


def play(customer: dict, turns: list[str], reset: bool = True) -> list[dict]:
    """Reset the DB and play the turns in one conversation, like the Streamlit app does."""
    if reset:
        seed(reset=True)

    async def go():
        out, messages, pending = [], [], None
        await AGENT.start()
        try:
            for text in turns:
                wait = PAUSE - (time.monotonic() - _last_llm_turn[0])
                if wait > 0:
                    await asyncio.sleep(wait)
                messages.append({"role": "user", "content": text})
                ctx = {"customer": customer, "weekday": "Sunday", "pending_bill_id": pending}
                reply, trace, pending = await AGENT.run_turn(messages, ctx)
                stats = dict(AGENT.last_stats)
                if stats["llm_calls"]:
                    _last_llm_turn[0] = time.monotonic()
                messages.append({"role": "assistant", "content": reply})
                out.append({"reply": reply, "trace": trace, "pending": pending, "stats": stats,
                            "tools": [t["tool"] for t in trace]})
                print(f"\n> {text}\n{reply}\n  tools={out[-1]['tools']} models={stats['models_used']} "
                      f"errors={stats['errors']}")
        finally:
            await AGENT.close()
        return out

    return asyncio.run(go())


@pytest.mark.parametrize("run", RUNS)
def test_judge_script_rohan(run):
    order, confirm = play(ROHAN, ["Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha", "haan"])

    for tool in ("get_purchase_history", "get_last_purchased", "suggest_alternatives", "create_draft_bill"):
        assert tool in order["tools"], f"{tool} not called: {order['tools']}"
    bill_id = order["pending"]
    assert bill_id, order["reply"]
    assert bill_items(bill_id) == {"Maggi 2-Minute Noodles 70g": 2, "Mother Dairy Toned Milk 500ml": 1,
                                   "Britannia Good Day Cashew 75g": 1}

    assert confirm["stats"]["mode"] == "workflow" and confirm["pending"] is None
    assert q("SELECT status FROM bills WHERE id = ?", (bill_id,))[0]["status"] == "confirmed"
    assert product(1)["stock"] == 3  # Maggi: 5 - 2
    assert q("SELECT COUNT(*) AS n FROM purchases WHERE bill_id = ? AND customer_id = 1", (bill_id,))[0]["n"] == 3
    assert q("SELECT 1 FROM reorder_drafts WHERE message LIKE '%Maggi%'"), "no reorder draft for Maggi"

    trace = order["trace"] + confirm["trace"]
    assert len(trace) >= 3 and len({t["server"] for t in trace}) >= 3


@pytest.mark.parametrize("run", RUNS)
def test_cheeni_ande_priya(run):
    (turn,) = play(PRIYA, ["ek kilo cheeni aur do ande"])
    assert "create_draft_bill" in turn["tools"] and turn["pending"], turn["reply"]
    b = json.loads(q("SELECT items_json FROM bills WHERE id = ?", (turn["pending"],))[0]["items_json"])
    by_cat = {product(i["product_id"])["category"]: i["qty"] for i in b}
    assert by_cat == {"sugar": 1, "eggs": 2}, b


@pytest.mark.parametrize("run", RUNS)
def test_remove_biscuit(run):
    order, change = play(ABDUL, ["2 Maggi aur ek Parle-G dena", "biscuit hata do"])
    bill_id = order["pending"]
    created = next(t for t in order["trace"] if t["tool"] == "create_draft_bill")  # the DB bill has changed since
    assert bill_id and {product(i["product_id"])["name"]: i["qty"] for i in created["args"]["items"]} == {
        "Maggi 2-Minute Noodles 70g": 2, "Parle-G Biscuits 80g": 1}
    assert "update_draft_bill" in change["tools"], change["tools"]
    assert change["pending"] == bill_id
    assert bill_items(bill_id) == {"Maggi 2-Minute Noodles 70g": 2}


@pytest.mark.parametrize("run", RUNS)
def test_walk_in(run):
    seed(reset=True)
    assert not q("SELECT 1 FROM customers WHERE name = 'Walk-in'")
    cid = walk_in_customer_id()  # what the app does when "Walk-in (new)" is selected
    (turn,) = play({"id": cid, "name": "Walk-in", "walk_in": True}, ["Bhaiya 1 Parle-G"], reset=False)
    assert q("SELECT 1 FROM customers WHERE id = ? AND name = 'Walk-in'", (cid,))
    assert "get_purchase_history" not in turn["tools"]
    assert turn["pending"] and bill_items(turn["pending"]) == {"Parle-G Biscuits 80g": 1}
    assert "usual" not in turn["reply"].lower() and "pichli" not in turn["reply"].lower()
