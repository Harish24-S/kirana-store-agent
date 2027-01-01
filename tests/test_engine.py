"""The turn engine against the real MCP servers and a temp DB, with a parser that never uses a model."""
import asyncio
import os
import re
import signal
import subprocess
from types import SimpleNamespace

import pytest

from agent.engine import CounterSession, Say, Show, StoreEngine
from agent.parser import Item, Parser, ParseResult, Turn, rule_parse
from common.db import get_conn, walk_in_customer_id

pytestmark = pytest.mark.usefixtures("db")
ROHAN = {"id": 1, "name": "Rohan Sharma"}
PRIYA = {"id": 2, "name": "Priya Iyer"}
DEMO = "Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha"
MAGGI, AMUL, MOTHER, GOOD_DAY = (
    "Maggi 2-Minute Noodles 70g", "Amul Taaza Milk 500ml", "Mother Dairy Toned Milk 500ml", "Britannia Good Day Cashew 75g")


class FakeParser:
    """Answers from a dict, otherwise with the rules. `gate` holds a parse until the test lets it go."""

    def __init__(self, answers={}):
        self.answers, self.gate, self.seen = answers, None, []

    async def parse(self, text, bill_items=()):
        self.seen.append((text, list(bill_items)))
        if self.gate:
            await self.gate.wait()
        answer = self.answers.get(text)
        if isinstance(answer, Exception):
            raise answer
        return ParseResult(answer or rule_parse(text, list(bill_items)), "fake")


def run(story, parser=None):
    async def go():
        async with StoreEngine(parser or FakeParser()) as engine:
            return await story(engine)

    return asyncio.run(go())


async def turn(engine, session, text):
    """One whole turn: .say (the last Say), .shows [(action, payload)] without tool_called, .events"""
    events = [e async for e in engine.handle(session, text)]
    says = [e for e in events if isinstance(e, Say)]
    assert len(says) == 1 and events[-1] is says[0], events
    shows = [(e.action, e.payload) for e in events if isinstance(e, Show) and e.action != "tool_called"]
    return SimpleNamespace(say=says[0], shows=shows, events=events, actions=[a for a, _ in shows])


def one(sql, *args):
    with get_conn() as conn:
        return next(iter(conn.execute(sql, args).fetchone().values()))


def execute(sql, *args):
    with get_conn() as conn:
        conn.execute(sql, args)


def stock(name):
    return one("SELECT stock FROM products WHERE name = ?", name)


def drafts():
    return one("SELECT COUNT(*) FROM bills WHERE status = 'draft'")


def lines(session):
    return {l["name"]: l["qty"] for l in session.bill["lines"]} if session.bill else None


def purchases(bill_id):
    return one("SELECT COUNT(*) FROM purchases WHERE bill_id = ?", bill_id)


# ---------- the demo ----------

def test_demo_order_and_confirm(pid):
    async def story(engine):
        s = CounterSession(ROHAN)
        t = await turn(engine, s, DEMO)
        assert t.actions == ["item_focus", "item_swapped", "item_focus", "bill_updated"]
        assert t.shows[0][1] == {"product_id": pid(MAGGI), "state": "found"}
        assert t.shows[1][1] == {"from_id": pid(AMUL), "from_name": AMUL, "to_id": pid(MOTHER), "to_name": MOTHER}
        bill = t.shows[-1][1]["bill"]
        assert set(bill) == {"bill_id", "status", "customer_name", "total", "lines"}
        assert (bill["status"], bill["customer_name"], bill["total"]) == ("draft", "Rohan Sharma", 85)
        assert [(l["name"], l["qty"], l["tag"]) for l in bill["lines"]] == [
            (MAGGI, 2, "usual"), (MOTHER, 1, "substitute"), (GOOD_DAY, 1, "last_time")]
        assert set(bill["lines"][0]) == {"product_id", "name", "qty", "unit_price", "line_total", "tag", "note"}
        assert t.say.voice == "अमूल दूध खत्म है, मदर डेयरी दूध डाल दिया। कुल पचासी रुपये, पक्का कर दूँ?"
        assert "₹85" in t.say.screen

        t = await turn(engine, s, "haan, kar do")
        assert t.actions == ["order_confirmed"]
        done = t.shows[0][1]
        assert done["bill"]["status"] == "confirmed" and done["bill"]["total"] == 85
        assert {x["name"]: x["stock"] for x in done["stock"]}[MAGGI] == 3
        assert {x["name"] for x in done["low"]} == {MAGGI, AMUL}
        assert {r["supplier"] for r in done["reorders"]} == {"Gupta Distributors", "Sharma Dairy"}
        assert "पचासी रुपये" in t.say.voice and s.bill is None
        tools = [c["tool"] for c in s.trace]
        assert [x for x in tools if x in ("confirm_bill", "deduct_stock", "record_purchase", "get_low_stock", "draft_reorder_message")] == [
            "confirm_bill", "deduct_stock", "record_purchase", "get_low_stock", "draft_reorder_message"]
        assert all(c["ok"] and c["ms"] >= 0 for c in s.trace)
        return bill["bill_id"]

    bill_id = run(story)
    assert stock(MAGGI) == 3 and stock(MOTHER) == 19 and purchases(bill_id) == 3
    assert one("SELECT COUNT(*) FROM reorder_drafts") == 2


def test_demo_with_the_real_parser_class_in_rules_mode():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "भैया, दो मैगी, एक दूध, और वो वाला बिस्किट जो पिछली बार लिया था")
        assert lines(s) == {MAGGI: 2, MOTHER: 1, GOOD_DAY: 1} and s.last_parse.source == "rules"

    run(story, Parser())


# ---------- choosing products ----------

def test_named_brand_usual_brand_and_best_in_stock():
    async def story(engine):
        rohan, priya, new = CounterSession(ROHAN), CounterSession(PRIYA), CounterSession({"id": 6, "name": "Anjali Mehta"})
        await turn(engine, rohan, "ek nandini doodh")
        await turn(engine, priya, "ek doodh")
        await turn(engine, new, "ek doodh")
        assert lines(rohan) == {"Nandini Toned Milk 500ml": 1}  # named
        assert lines(priya) == {"Nandini Toned Milk 500ml": 1}  # her usual
        assert lines(new) == {MOTHER: 1}  # most stock

    run(story)


def test_new_customer_saying_last_times_biscuit():
    with get_conn() as conn:
        cid = conn.execute("INSERT INTO customers (name) VALUES ('Naya Grahak')").lastrowid

    async def story(engine):
        for customer in ({"id": cid, "name": "Naya Grahak"}, {"id": walk_in_customer_id(), "name": "Walk-in"}):
            s = CounterSession(customer)
            t = await turn(engine, s, "pichli baar wala biscuit")
            (line,) = s.bill["lines"]
            assert "रिकॉर्ड नहीं मिला" in t.say.voice and "record nahi mila" in t.say.screen
            assert engine.products[line["product_id"]]["category"] == "biscuit"
            assert t.shows[-1][1]["bill"]["lines"][0]["tag"] is None

    run(story)


def test_unknown_item_next_to_a_known_one():
    async def story(engine):
        s = CounterSession(ROHAN)
        t = await turn(engine, s, "ek paneer aur do maggi")
        assert lines(s) == {MAGGI: 2}
        assert "पनीर हमारे यहाँ नहीं मिलता" in t.say.voice and "Paneer" in t.say.screen and "₹28" in t.say.screen
        s2 = CounterSession(ROHAN)
        t = await turn(engine, s2, "ek paneer dena")
        assert s2.bill is None and "पनीर" in t.say.voice and t.actions == []

    run(story)


def test_out_of_stock_without_an_alternative():
    execute("UPDATE products SET stock = 0 WHERE category = 'bread'")

    async def story(engine):
        s = CounterSession(ROHAN)
        t = await turn(engine, s, "ek bread aur ek maggi")
        assert lines(s) == {MAGGI: 1} and "ब्रेड खत्म है" in t.say.voice
        assert ("out_of_stock" in [p.get("state") for _, p in t.shows])

    run(story)


def test_ten_maggi_with_five_in_stock():
    async def story(engine):
        s = CounterSession(ROHAN)
        t = await turn(engine, s, "das maggi dena")
        assert lines(s) == {MAGGI: 5}
        assert t.say.voice == "मैगी सिर्फ पाँच बचे हैं। कुल सत्तर रुपये, पक्का कर दूँ?"

    run(story)


def test_measures_become_packs_on_the_bill():
    async def story(engine):
        s = CounterSession({"id": 6, "name": "Anjali Mehta"})
        t = await turn(engine, s, "aadha kilo cheeni, paanch kilo chawal aur ek darjan ande")
        assert lines(s) == {"Sugar Loose 1kg": 1, "Sona Masoori Rice 5kg": 1, "Farm Eggs (6 pcs)": 2}
        assert "चीनी का पैकेट एक किलो का है" in t.say.voice

    run(story)


def test_usual_without_naming_an_item():
    async def story(engine):
        s = CounterSession(PRIYA)
        await turn(engine, s, "usual de do")
        assert lines(s)["Nandini Toned Milk 500ml"] == 2 and len(lines(s)) == 3
        new = CounterSession({"id": walk_in_customer_id(), "name": "Walk-in"})
        t = await turn(engine, new, "usual de do")
        assert new.bill is None and "रिकॉर्ड नहीं मिला" in t.say.voice

    run(story)


# ---------- changing an open bill ----------

def test_adding_to_an_open_bill_keeps_one_draft():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        bill_id = s.bill["bill_id"]
        t = await turn(engine, s, "haan, ek aur doodh")
        assert lines(s) == {MAGGI: 2, MOTHER: 2, GOOD_DAY: 1} and s.bill["bill_id"] == bill_id
        assert t.shows[0][1]["state"] == "added" and "खत्म" not in t.say.voice
        assert {l["name"]: l["tag"] for l in t.shows[-1][1]["bill"]["lines"]} == {
            MAGGI: "usual", MOTHER: "substitute", GOOD_DAY: "last_time"}
        await turn(engine, s, "do bread bhi dena")
        assert len(s.bill["lines"]) == 4 and s.bill["bill_id"] == bill_id

    run(story)
    assert drafts() == 1


def test_set_remove_and_take_one_off():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        t = await turn(engine, s, "doodh do kar do")
        assert lines(s)[MOTHER] == 2 and "अब दो हैं" in t.say.voice
        await turn(engine, s, "haan teen kar do")  # no item: the one just changed
        assert lines(s)[MOTHER] == 3
        t = await turn(engine, s, "ek maggi hata do")
        assert lines(s)[MAGGI] == 1
        t = await turn(engine, s, "amul hata do")  # asked for Amul, got Mother Dairy
        assert MOTHER not in lines(s) and t.shows[0][1]["state"] == "removed"
        t = await turn(engine, s, "sabun hata do")
        assert lines(s) == {MAGGI: 1, GOOD_DAY: 1} and "बिल में नहीं है" in t.say.voice
        t = await turn(engine, s, "maggi bees kar do")
        assert lines(s)[MAGGI] == 5 and "सिर्फ पाँच" in t.say.voice and "अब" not in t.say.voice

    run(story)


def test_removing_the_last_item_cancels_the_bill():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "ek maggi dena")
        bill_id = s.bill["bill_id"]
        t = await turn(engine, s, "maggi hata do")
        assert s.bill is None and ("bill_updated", {"bill": None}) in t.shows and "खाली" in t.say.voice
        assert "error" in await engine.call("billing", "confirm_bill", {"bill_id": bill_id})
        await turn(engine, s, "ek bread dena")
        assert s.bill["bill_id"] != bill_id  # the number of a cancelled bill is never used again

    run(story)
    assert stock(MAGGI) == 5


def test_cancel():
    async def story(engine):
        s = CounterSession(ROHAN)
        t = await turn(engine, s, "cancel")
        assert "कोई बिल खुला नहीं" in t.say.voice
        await turn(engine, s, DEMO)
        t = await turn(engine, s, "rehne do")
        assert s.bill is None and "रद्द" in t.say.voice

    run(story)


def test_buttons_on_the_page(pid):
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        b = s.bill["bill_id"]
        for _ in range(2):  # safe to repeat
            await engine.set_qty(s, b, pid(MAGGI), 3)
            assert lines(s)[MAGGI] == 3
        events = await engine.set_qty(s, b, pid(MAGGI), 9)
        assert lines(s)[MAGGI] == 5 and "सिर्फ पाँच" in events[-1].voice
        await engine.set_qty(s, b + 1, pid(MAGGI), 1)  # another bill's button does nothing
        assert lines(s)[MAGGI] == 5
        await engine.remove_item(s, b, pid(MAGGI))
        await engine.remove_item(s, b, pid(MAGGI))
        assert lines(s) == {MOTHER: 1, GOOD_DAY: 1}
        events = await engine.cancel_bill(s, b)
        assert s.bill is None and [e for e in events if isinstance(e, Show) and e.action == "bill_updated"][-1].payload == {"bill": None}
        assert len(engine.parser.seen) == 1  # only the order was parsed

    run(story)


# ---------- turns without an order ----------

SMALL_TURNS = [
    ("haan", "कोई बिल खुला नहीं"), ("namaste", "नमस्ते"), ("kal mausam bahut accha tha yaar", "समझ नहीं आया"), ("", "समझ नहीं आया"),
    ("aaj ki bikri kitni hui", "जल्दी आ रही है"), ("biscuit hata do", "कोई बिल खुला नहीं"), ("do kar do", "कौन सा सामान"),
]


def test_every_turn_says_something():
    async def story(engine):  # one engine for all: nothing here changes the DB
        for text, words in SMALL_TURNS:
            t = await turn(engine, CounterSession(ROHAN), text)
            assert words in t.say.voice and t.say.screen, text
        assert drafts() == 0

    run(story)


def test_a_bare_no_keeps_the_bill_open():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        t = await turn(engine, s, "nahi")
        assert lines(s) and "बदलना है" in t.say.voice

    run(story)


def test_english_customer_gets_english():
    async def story(engine):
        s = CounterSession(ROHAN)
        t = await turn(engine, s, "I want two Maggi and a milk")
        assert t.say.voice == "Amul Taaza Milk is out of stock, so I added Mother Dairy Toned Milk. That's fifty-five rupees, shall I confirm?"
        assert "confirmed" in (await turn(engine, s, "ok")).say.voice  # "ok" does not switch back to Hindi

    run(story)


def test_a_broken_parser_still_answers():
    async def story(engine):
        t = await turn(engine, CounterSession(ROHAN), "x")
        assert "दिक्कत" in t.say.voice

    run(story, FakeParser({"x": RuntimeError("boom")}))


# ---------- stopping halfway ----------

async def drop_after(engine, session, text, action):
    """Start a turn and walk away as soon as this screen action (or "say") arrives."""
    gen = engine.handle(session, text)
    async for e in gen:
        if (e.action if isinstance(e, Show) else "say") == action:
            break
    await gen.aclose()


@pytest.mark.parametrize("stop_at", ["tool_called", "item_swapped", "bill_updated", "say"])
def test_an_order_cut_off_and_said_again_is_not_doubled(stop_at):
    async def story(engine):
        s = CounterSession(ROHAN)
        await drop_after(engine, s, DEMO, stop_at)
        t = await turn(engine, s, DEMO + ", ek bread")  # the same words, and more
        assert lines(s) == {MAGGI: 2, MOTHER: 1, GOOD_DAY: 1, "Modern White Bread 400g": 1} and "खत्म है" in t.say.voice
        await turn(engine, s, "ek bread")  # heard to the end: now it is one more
        await turn(engine, s, "ek bread")
        assert lines(s)["Modern White Bread 400g"] == 3

    run(story)
    assert drafts() == 1


def test_another_sentence_after_a_cut_off_reply_builds_on_the_bill():
    async def story(engine):
        s = CounterSession(ROHAN)
        await drop_after(engine, s, "do maggi dena", "say")
        await turn(engine, s, "ek bread dena")
        assert lines(s) == {MAGGI: 2, "Modern White Bread 400g": 1}

    run(story)


def test_stopping_while_parsing_changes_nothing():
    async def story(engine):
        s, engine.parser.gate = CounterSession(ROHAN), asyncio.Event()
        listener = asyncio.create_task(turn(engine, s, DEMO))
        await asyncio.sleep(0.05)
        listener.cancel()
        await asyncio.gather(listener, return_exceptions=True)
        engine.parser.gate = None
        await turn(engine, s, "ek maggi dena")
        assert lines(s) == {MAGGI: 1}

    run(story)
    assert drafts() == 1


@pytest.mark.parametrize("tool", ["confirm_bill", "deduct_stock", "record_purchase", "draft_reorder_message"])
def test_confirm_cancelled_halfway_then_repeated(tool):
    """The listener is cancelled while one step is running; "haan" again ends with every effect done exactly once."""
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        bill_id, real, reached, go = s.bill["bill_id"], engine.call, asyncio.Event(), asyncio.Event()

        async def slow(server, name, args):
            if name == tool:
                reached.set()
                await go.wait()
            return await real(server, name, args)

        engine.call = slow
        first = asyncio.create_task(turn(engine, s, "haan"))
        await reached.wait()
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        second = asyncio.create_task(turn(engine, s, "haan"))
        await asyncio.sleep(0.05)
        go.set()
        t = await second
        assert t.actions == ["order_confirmed"] and "पचासी" in t.say.voice
        assert [c["tool"] for c in s.trace].count("confirm_bill") == 1  # it awaited the same task
        t = await turn(engine, s, "haan")  # heard this time: nothing left to confirm
        assert t.actions == [] and "पक्का हो चुका" in t.say.voice
        return bill_id

    bill_id = run(story)
    assert stock(MAGGI) == 3 and stock(MOTHER) == 19 and purchases(bill_id) == 3
    assert one("SELECT COUNT(*) FROM reorder_drafts") == 2


def test_two_confirms_at_once_share_one_task():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        a, b = await asyncio.gather(engine._confirm(s.bill["bill_id"]), engine._confirm(s.bill["bill_id"]))
        assert a is b and a["ok"]

    run(story)
    assert stock(MAGGI) == 3


def test_an_order_after_a_cut_off_confirm_starts_a_new_bill():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        await drop_after(engine, s, "haan", "say")
        await turn(engine, s, "haan, ek bread bhi")
        assert lines(s) == {"Modern White Bread 400g": 1}  # not the confirmed order again

    run(story)


@pytest.mark.parametrize("effects_done", [0, 1, 2])
def test_a_confirmed_bill_with_missing_effects_is_finished(effects_done):
    """The app crashed after confirm_bill. A new engine picks the bill up and does only what is missing."""
    async def before_crash(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        b = s.bill["bill_id"]
        items = (await engine.call("billing", "confirm_bill", {"bill_id": b}))["items"]
        if effects_done > 0:
            await engine.call("inventory", "deduct_stock", {"bill_id": b, "items": items})
        if effects_done > 1:
            await engine.call("customer_memory", "record_purchase", {"bill_id": b, "customer_id": 1, "items": items})
        return b

    bill_id = run(before_crash)

    async def after_restart(engine):
        s = CounterSession(ROHAN)
        assert not await engine.resume(CounterSession(PRIYA), bill_id)  # not her bill
        assert await engine.resume(s, bill_id)
        t = await turn(engine, s, "haan")
        assert t.actions == ["order_confirmed"]

    run(after_restart)
    assert stock(MAGGI) == 3 and purchases(bill_id) == 3 and one("SELECT COUNT(*) FROM reorder_drafts") == 2


def test_a_failed_confirm_can_be_tried_again():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        bill_id, real = s.bill["bill_id"], engine.call

        async def broken(server, name, args):
            return {"error": "no"} if name == "record_purchase" else await real(server, name, args)

        engine.call = broken
        t = await turn(engine, s, "haan")
        assert t.actions == [] and "पूरा नहीं हुआ" in t.say.voice and s.bill["status"] == "confirmed"
        engine.call = real
        assert (await turn(engine, s, "haan")).actions == ["order_confirmed"]
        return bill_id

    assert purchases(run(story)) == 3
    assert stock(MAGGI) == 3


# ---------- several customers, dead servers ----------

def test_two_sessions_ordering_at_once():
    async def story(engine):
        a, b = CounterSession(ROHAN), CounterSession(PRIYA)
        await asyncio.gather(turn(engine, a, "char maggi dena"), turn(engine, b, "teen maggi aur ek bread"))
        assert lines(a) == {MAGGI: 4} and lines(b) == {MAGGI: 3, "Modern White Bread 400g": 1}
        assert {c["args"].get("customer_id") for c in a.trace} - {None} == {1}  # traces stay apart
        ta, tb = await asyncio.gather(turn(engine, a, "haan"), turn(engine, b, "haan"))
        # Only 5 Maggi: whoever was second is asked again with what is left
        assert sorted([ta.actions, tb.actions]) == [["bill_updated"], ["order_confirmed"]]
        s, t = (b, tb) if ta.actions == ["order_confirmed"] else (a, ta)
        assert "बचे हैं" in t.say.voice
        assert (await turn(engine, s, "haan")).actions == ["order_confirmed"]

    run(story)
    assert stock(MAGGI) == 0


def test_turns_of_one_session_never_overlap():
    async def story(engine):
        s = CounterSession(ROHAN)
        await asyncio.gather(*(turn(engine, s, f"{n} bread") for n in ("ek", "do", "ek")))
        assert lines(s) == {"Modern White Bread 400g": 4}

    run(story)
    assert drafts() == 1


def server_pids(file):
    out = subprocess.run(["pgrep", "-P", str(os.getpid()), "-f", file], capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def test_a_dead_server_is_restarted_and_only_reads_are_retried():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "do maggi dena")
        (p,) = server_pids("inventory_server.py")
        os.kill(p, signal.SIGKILL)
        t = await turn(engine, s, "ek bread dena")  # starts with a search: works as if nothing happened
        assert lines(s) == {MAGGI: 2, "Modern White Bread 400g": 1} and "₹" in t.say.screen

        (p,) = server_pids("billing_server.py")
        os.kill(p, signal.SIGKILL)
        t = await turn(engine, s, "ek bread aur dena")  # a write: not repeated blindly, the customer is asked
        assert "एक बार फिर" in t.say.voice
        await turn(engine, s, "do bread kar do")
        assert lines(s)["Modern White Bread 400g"] == 2

    run(story)
    assert drafts() == 1


def test_engine_close_stops_the_servers():
    async def story(engine):
        assert len(server_pids("servers/")) == 4

    run(story)
    assert server_pids("servers/") == []


def test_turns_may_run_in_other_tasks():
    """Turns run in other tasks than start() and close(), like they will in the web server."""
    async def story(engine):
        s = CounterSession(ROHAN)
        t = await asyncio.create_task(turn(engine, s, "ek maggi"))
        assert re.search("चौदह रुपये", t.say.voice)

    run(story)


def test_model_output_drives_the_engine():
    """A Turn as the LLM returns it, for a sentence the rules would get wrong."""
    odd = "maggi ke do packet kam karke ek hi rakho"
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "teen maggi")
        await turn(engine, s, odd)
        assert lines(s) == {MAGGI: 1}

    run(story, FakeParser({odd: Turn(intent="change", items=[Item(say="maggi", qty=1, action="set")])}))
