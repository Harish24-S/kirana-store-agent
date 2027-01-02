"""The owner asks about the shop: the answer, the store page behind it, and the open bill that survives both."""
import json

import pytest
from fastapi.testclient import TestClient
from test_brain import call
from test_engine import AMUL, DEMO, MAGGI, MOTHER, ROHAN, FakeParser, execute, lines, one, run, turn
from test_server import failed, plain_env, say, shown, start  # noqa: F401

from agent.engine import CounterSession
from common import report
from common.db import get_conn
from server import main as M

pytestmark = pytest.mark.usefixtures("db")
MISSED = "SELECT COUNT(*) FROM missed_demand WHERE order_ref IS NOT NULL"


@pytest.fixture
def client(plain_env):  # noqa: F811
    with TestClient(M.create_app(FakeParser()), raise_server_exceptions=False) as c:
        yield c


def read(name, *args):
    with get_conn() as conn:
        return getattr(report, name)(conn, *args)


# ---------- answers ----------

def test_every_topic_opens_the_store_and_says_one_number():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        await turn(engine, s, "confirm kar do")
        sales, outlook, missed, asked = read("sales_summary"), read("stock_outlook"), read("missed_demand"), read("top_requests")
        for text, kind, words in (
                ("aaj kitna bika?", "sales", f"Aaj {sales['bills']} bill, kul ₹{sales['total']:,}."),
                ("kya khatam ho raha hai?", "low_stock", f"{len(outlook['items'])} cheezein mangwani hain, sabse pehle Amul"),
                ("gupta ji ka order dikhao", "reorders", "Gupta ji ka order taiyaar hai, ek message bhejna baaki hai."),
                ("supplier ka message dikhao", "reorders", "Supplier ko 2 message bhejne baaki hain."),
                ("aaj kaun aane wala hai?", "due_today", "Vikram ji"),
                ("kya nahi bech paye?", "missed", f"Is hafte {missed['requests']} baar khatam saamaan maanga gaya, kareeb ₹{missed['value']:,} ka. Sabse zyada Amul"),
                ("log kya maang rahe hain?", "requests", f"Is hafte Colgate {asked['items'][0]['times']} baar maanga gaya. Rakhna shuru karein?")):
            t = await turn(engine, s, text)
            assert t.actions == ["view_changed", "store_card"] and t.shows[0][1] == {"view": "store"}, text
            card = t.shows[1][1]
            assert card["kind"] == kind and card["rows"] and words in t.say.screen, (text, t.say.screen)
            assert "phone" not in json.dumps(card) and "+91" not in json.dumps(card)
        assert engine.parser.seen and s.view == "store"

    run(story)


def test_what_she_says_when_there_is_nothing():
    for table in ("bill_effects", "purchases", "bills", "missed_demand", "requested_items"):
        execute(f"DELETE FROM {table}")
    execute("UPDATE products SET stock = 100")

    async def story(engine):
        s = CounterSession(ROHAN)
        for text, words in (("aaj kitna bika", "Aaj abhi tak koi bill nahi bana."), ("kya khatam ho raha hai", "sab theek hai"), ("Jain ji ka order dikhao", "Jain ji ko abhi kuch bhejna baaki nahi"),
                            ("supplier ka message", "Abhi koi message baaki nahi hai."), ("aaj kaun aane wala hai", "din nahi hai"),
                            ("kya nahi bech paye", "khatam saamaan nahi maanga"), ("log kya maang rahe hain", "nayi cheez nahi maangi")):
            assert words in (await turn(engine, s, text)).say.screen

    run(story)


def test_hindi_suppliers_and_products():
    async def story(engine):
        s = CounterSession(ROHAN)
        assert "गुप्ता जी" in (await turn(engine, s, "गुप्ता जी का ऑर्डर दिखाओ")).say.voice
        assert "शर्मा जी" in (await turn(engine, s, "शर्मा जी का ऑर्डर दिखाओ")).say.voice
        assert (await turn(engine, s, "लोग क्या माँग रहे हैं?")).say.voice == "इस हफ़्ते कोलगेट सात बार माँगा गया। रखना शुरू करें?"

    run(story)


# ---------- the store and the counter ----------

def test_an_order_brings_the_counter_back_and_the_bill_is_never_lost():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "do maggi de do")
        bill = s.bill["bill_id"]
        t = await turn(engine, s, "aaj kitna bika?")
        assert "bill_updated" not in t.actions and s.bill["bill_id"] == bill
        t = await turn(engine, s, "ek doodh bhi de do")
        assert t.actions[0] == "view_changed" and t.shows[0][1] == {"view": "counter"} and lines(s) == {MAGGI: 2, MOTHER: 1} and s.bill["bill_id"] == bill
        assert "view_changed" not in (await turn(engine, s, "ek bread bhi")).actions  # it is open already

    run(story)


def test_a_yes_after_an_answer_does_not_confirm_the_bill():
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "do maggi de do")
        await turn(engine, s, "log kya maang rahe hain?")
        t = await turn(engine, s, "haan")
        assert "pakka kar doon?" in t.say.screen and s.bill["status"] == "draft"
        assert t.shows[0][1] == {"view": "counter"}
        assert (await turn(engine, s, "haan")).actions[-1] == "order_confirmed"
        await turn(engine, s, "aaj kitna bika?")
        assert (await turn(engine, s, "log kya maang rahe hain?")) and "sabse upar hai" in (await turn(engine, s, "haan")).say.screen
        await turn(engine, s, "do maggi de do")
        await turn(engine, s, "aaj kitna bika?")
        assert "order_confirmed" in (await turn(engine, s, "confirm kar do")).actions  # the page's button, and who says it

    run(story)


# ---------- lost sales ----------

def test_lost_sales_are_written_down_once_per_order(pid):
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, DEMO)
        assert one(MISSED) == 1 and one(MISSED + " AND substitute_id IS NULL") == 1  # nobody has taken anything yet
        s.last_turn["heard"] = False
        await turn(engine, s, DEMO)  # the reply was cut off, and they say it again
        await turn(engine, s, "amul hi chahiye")
        await turn(engine, s, "ek amul doodh aur")
        assert one(MISSED) == 1
        await turn(engine, s, "confirm kar do")
        assert one(MISSED + " AND product_id = ? AND substitute_id = ?", pid(AMUL), pid(MOTHER)) == 1 and one(MISSED) == 1
        await turn(engine, s, "ek amul doodh de do")  # the next order
        assert one(MISSED) == 2
        calls = [c["tool"] for c in s.trace if c["tool"] == "note_missed_demand"]
        assert len(calls) == 3

    run(story)


def test_a_question_counts_and_a_refused_substitute_is_not_accepted(pid):
    async def story(engine):
        s = CounterSession(ROHAN)
        await turn(engine, s, "amul doodh hai kya?")
        assert one(MISSED) == 1
        await turn(engine, s, "nahi chahiye")
        await turn(engine, s, "do maggi de do")
        await turn(engine, s, "confirm kar do")
        assert one(MISSED) == 1 and one(MISSED + " AND substitute_id IS NULL") == 1
        other = CounterSession(ROHAN)
        await turn(engine, other, "amul doodh hai kya?")
        await turn(engine, other, "haan")
        await turn(engine, other, "confirm kar do")
        assert one(MISSED + " AND substitute_id = ?", pid(MOTHER)) == 1

    run(story)


def test_an_order_goes_on_if_it_cannot_be_written_down():
    async def story(engine):
        real = engine.call

        async def broken(server, tool, args):
            return {"error": "disk full"} if tool == "note_missed_demand" else await real(server, tool, args)

        engine.call = broken
        s = CounterSession(ROHAN)
        assert "₹85" in (await turn(engine, s, DEMO)).say.screen and "order_confirmed" in (await turn(engine, s, "confirm kar do")).actions

    run(story)


# ---------- a call ----------

def test_the_owner_asks_in_a_call():
    async def story(c, _):
        voice, acts = await c.say("आज कितना बिका?")
        s = read("sales_summary")
        assert [a for a, _ in acts if a != "caption"] == ["view_changed", "store_card"]
        assert voice.startswith("आज") and dict(acts)["store_card"]["rows"][0]["total"] == s["total"]
        voice, acts = await c.say("लोग क्या माँग रहे हैं?")
        assert voice == "इस हफ़्ते कोलगेट सात बार माँगा गया। रखना शुरू करें?" and dict(acts)["store_card"]["kind"] == "requests"
        _, acts = await c.say("दो मैगी दे दो")
        assert dict(acts)["view_changed"] == {"view": "counter"} and c.counter.bill

    call(story)


def test_a_call_that_starts_on_the_store_page_greets_the_owner():
    async def story(engine):
        for who in ({"id": None, "name": "Walk-in"}, ROHAN):  # also if a customer is chosen: the page is about the shop
            s = CounterSession(who)
            s.view = "store"
            assert (await engine.greeting(s)).screen == "Ji, dukaan ke baare mein poochiye." and not s.offer
    run(story)


def test_the_page_tells_her_which_view_is_open():
    async def story(c, _):
        await c.d.send_ui_event("view_opened", {"view": "store"})
        _, acts = await c.say("do maggi de do")
        assert dict(acts)["view_changed"] == {"view": "counter"}

    call(story)


# ---------- the page's endpoint ----------

def test_the_demo_order_shows_at_once(client):
    before = client.get("/api/store").json()
    sid = start(client)
    say(client, sid, DEMO)
    say(client, sid, "haan, confirm kar do")
    r = client.get("/api/store")
    after = r.json()
    assert after["sales"]["total"] - before["sales"]["total"] == 85 and after["sales"]["bills"] == before["sales"]["bills"] + 1
    assert after["daily"][-1]["total"] == after["sales"]["total"] and len(after["daily"]) == 14
    soon = {i["name"]: i for i in after["outlook"]["items"]}
    assert soon[MAGGI]["stock"] == 3 and soon[AMUL]["status"] == "out" and soon[MAGGI]["supplier"] == "Gupta Distributors"
    amul = {p["name"]: p["times"] for p in after["missed"]["products"]}[AMUL]
    assert amul == {p["name"]: p["times"] for p in before["missed"]["products"]}.get(AMUL, 0) + 1
    assert after["reorders"]["to_send"] == 2 and {d["supplier"] for d in after["reorders"]["drafts"]} == {"Gupta Distributors", "Sharma Dairy"}
    bill = after["bills"][0]
    assert (bill["customer"], bill["total"], bill["status"], len(bill["lines"])) == ("Rohan Sharma", 85, "confirmed", 3) and len(after["bills"]) == 20
    assert len(after["inventory"]["products"]) == 34 and len(after["top_week"]) == 5 and after["customers"][0]["visits"] == 5
    assert "phone" not in r.text and "+91" not in r.text and "98110" not in r.text

    t = say(client, sid, "aaj kitna bika?")  # the same number in words
    assert f"₹{after['sales']['total']:,}" in t["say"]["screen"] and ("view_changed", {"view": "store"}) in shown(t)


def test_mark_as_sent(client):
    sid = start(client)
    say(client, sid, DEMO)
    say(client, sid, "haan, confirm kar do")
    first, second = (d["draft_id"] for d in client.get("/api/store").json()["reorders"]["drafts"])
    assert client.post("/api/store/sent", json={"draft_id": first}).json() == {"draft_id": first, "status": "sent", "actions": []}  # no session, voice off
    again = client.post("/api/store/sent", json={"draft_id": first, "session_id": sid}).json()
    assert [(a["command"], a["payload"]["tool"]) for a in again["actions"]] == [("tool_called", "mark_draft_sent")]
    after = client.get("/api/store").json()["reorders"]
    assert after["to_send"] == 1 and [(d["draft_id"], d["status"]) for d in after["drafts"]] == [(second, "draft"), (first, "sent")]
    assert failed(client.post("/api/store/sent", json={"draft_id": 999}), 404, "unknown_draft")
    assert failed(client.post("/api/store/sent", json={"draft_id": "x"}), 422, "bad_request")


def test_private_names_stay_private(client, monkeypatch):
    monkeypatch.setenv("NEW_CUSTOMERS", "private")
    execute("UPDATE customers SET added_by = 'somebody else' WHERE name = 'Vikram Singh'")
    r = client.get("/api/store")
    assert "Vikram" not in r.text and r.json()["due"]["customers"] is not None
    monkeypatch.setenv("NEW_CUSTOMERS", "shared")
    assert "Vikram" in client.get("/api/store").text


def test_the_top_buttons_tell_the_engine(client):
    sid = start(client)
    assert client.post("/api/tap", json={"session_id": sid, "event": "view_opened", "payload": {"view": "store"}}).json() == {"actions": []}
    assert ("view_changed", {"view": "counter"}) in shown(say(client, sid, "do maggi de do"))
    assert failed(client.post("/api/tap", json={"session_id": sid, "event": "view_opened", "payload": {"view": "moon"}}), 422, "bad_request")
