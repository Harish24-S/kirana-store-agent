"""A new customer's name: asked once after the order, never a product, saved with the order, known at the next visit. Typed, tapped
and through Voqalize's text driver, always with the parser in rules mode."""
import json

import pytest
from fastapi.testclient import TestClient
from test_background import IGNORED, IGNORED_ROMAN
from test_brain import Clock, call, silence
from test_engine import execute, lines, one, run, turn
from test_server import failed, plain_env, say, shown, start  # noqa: F401  (plain_env is a fixture)

from agent import names
from agent import parser as P
from common.db import walk_in_customer_id
from server import main as M
from servers import customer_server as cs

pytestmark = pytest.mark.usefixtures("db")
ORDER, BOUGHT = "ek parle g aur ek bread", {"Parle-G Biscuits 80g", "Modern White Bread 400g"}
PARLE, BREAD = ("Parle-G Biscuits 80g", "Modern White Bread 400g")
ASK = "Shukriya, order pakka ho gaya. Naam bata dijiye, agli baar yaad rakhoongi."
CHECK, KNOWN = "Suresh ji, sahi hai?", "Ek Suresh pehle aa chuke hain. Aap wahi hain?"
SAVED = "Dhanyavaad Suresh ji, agli baar yaad rakhoongi."
WELCOME = "Namaste Suresh ji! Pichli baar Parle-G aur Modern Bread liya tha. Wahi doon?"


@pytest.fixture(autouse=True)
def same_bread(db):
    """One bread, so "ek bread" is always the same one."""
    execute("UPDATE products SET stock = 0 WHERE category = 'bread' AND name != ?", BREAD)
    execute("UPDATE products SET stock = 50 WHERE name = ?", BREAD)


def engine_run(story):
    return run(story, P.Parser(providers=[]))


async def talk(engine, s, *steps):
    """(sentence, reply or None, state of the name step or None if none is shown)"""
    for text, reply, state in steps:
        t = await turn(engine, s, text)
        steps_shown = [p["state"] for a, p in t.shows if a == "name_step"]
        assert reply in (None, t.say.screen), (text, t.say.screen)
        assert steps_shown == ([state] if state else []), (text, steps_shown)
        assert len([c for c in t.say.voice if c in "।?!"]) <= 2


def added():
    return one("SELECT COUNT(*) FROM customers") - 7


async def suresh(engine):
    """A Suresh who was here once."""
    s = await engine.open_session(0)
    await talk(engine, s, (ORDER, None, None), ("haan", ASK, "ask"), ("mera naam Suresh hai", CHECK, "check"), ("haan", SAVED, "saved"))
    return s


# ---------- two visits ----------

def test_first_and_second_visit_typed():
    with TestClient(M.create_app(P.Parser(providers=[]))) as client:
        sid = start(client, 0)
        say(client, sid, ORDER)
        body = say(client, sid, "haan")
        bill = shown(body)[1][1]["bill"]
        assert [a for a, _ in shown(body)] == ["caption", "order_confirmed", "name_step", "caption"] and body["say"]["screen"] == ASK
        assert shown(body)[2][1] == {"state": "ask", "bill_id": bill["bill_id"], "name": "", "customer": None}
        assert shown(say(client, sid, "Suresh"))[1][1] == {"state": "check", "bill_id": bill["bill_id"], "name": "Suresh", "customer": None}
        body = say(client, sid, "haan")
        new = shown(body)[1][1]["customer"]
        assert body["say"]["voice"] == "धन्यवाद सुरेश जी, अगली बार याद रखूँगी।" and new["name"] == "Suresh"
        # The bill and its purchases moved, and nothing else did
        assert one("SELECT customer_id FROM bills WHERE id = ?", bill["bill_id"]) == new["id"]
        assert one("SELECT COUNT(*) FROM purchases WHERE customer_id = ?", new["id"]) == 2

        people = client.get("/api/bootstrap").json()["customers"]
        assert people[0] | {"last_visit": None} == {"id": new["id"], "name": "Suresh", "type": "regular", "last_visit": None,
                                                    "usual_items": people[0]["usual_items"]}
        assert set(people[0]["usual_items"]) == {"Parle-G Biscuits", "Modern White Bread"} and people[1]["name"] == "Rohan Sharma"
        hello = client.post("/api/session", json={"customer_id": new["id"]}).json()
        assert hello["say"] == {"voice": "नमस्ते सुरेश जी! पिछली बार पारले जी और ब्रेड लिया था, वही दूँ?", "screen": WELCOME}
        lines_now = shown(say(client, hello["session_id"], "haan"))[-2][1]["bill"]["lines"]
        assert {l["name"]: (l["qty"], l["tag"]) for l in lines_now} == {PARLE: (1, "last_time"), BREAD: (1, "last_time")}
        body = say(client, hello["session_id"], "haan")  # known: nobody asks for the name
        assert "name_step" not in [a for a, _ in shown(body)] and "Naam" not in body["say"]["screen"]


def test_first_and_second_visit_in_a_call():
    async def first(c, _):
        await c.say("एक पारले जी और एक ब्रेड")
        words, actions = await c.say("हाँ")
        assert words.strip() == "शुक्रिया, ऑर्डर पक्का हो गया। नाम बता दीजिए, अगली बार याद रखूँगी।"
        assert [a for a, _ in actions] == ["caption", "order_confirmed", "name_step", "caption"]
        assert (await c.say("सुरेश"))[0] == "सुरेश जी, सही है?"
        words, actions = await c.say("हाँ")
        assert words == "धन्यवाद सुरेश जी, अगली बार याद रखूँगी।"
        return next(p for a, p in actions if a == "name_step")["customer"]["id"]

    async def second(c, greeting):
        assert greeting.text == "नमस्ते सुरेश जी! पिछली बार पारले जी और ब्रेड लिया था, वही दूँ?"
        await c.say("हाँ")
        assert lines(c.counter) == {PARLE: 1, BREAD: 1}

    new = call(first, {"customer_id": 0})
    call(second, {"customer_id": new})


def test_a_silence_does_not_ask_for_the_name_again(monkeypatch):
    clock = Clock(monkeypatch)

    async def story(c, _):
        await c.say("एक पारले जी")
        await c.say("हाँ")
        said = " ".join(str(x) for x in await silence(c, clock, 20) or [])
        assert "नाम" not in said
        assert c.counter.last_say.screen == "Aur kuch chahiye?"
        assert "name_step" not in [a for a, _ in (await c.say("हाँ"))[1]]  # the answer to that, not to the name
        assert (await c.say("मेरा नाम सुरेश है"))[0] == "सुरेश जी, सही है?"  # a name is still a name

    call(story, {"customer_id": 0})


def test_chatter_is_not_a_name():
    async def story(engine):
        s = await engine.open_session(0)
        await talk(engine, s, (ORDER, None, None), ("haan", ASK, "ask"))
        wrong = [x for x in IGNORED + IGNORED_ROMAN if await engine.meant_for_her(s, x)]
        assert wrong == [] and await engine.meant_for_her(s, "सुरेश") and await engine.meant_for_her(s, "Suresh Kumar")

    engine_run(story)


def test_last_times_biscuit_and_a_different_order():
    async def story(engine):
        new = (await suresh(engine)).customer["id"]
        s = await engine.open_session(new)
        assert (await engine.greeting(s)).screen == WELCOME
        await talk(engine, s, ("pichli baar wala biscuit", None, None))
        assert lines(s) == {PARLE: 1}
        other = await engine.open_session(new)
        await engine.greeting(other)
        await talk(engine, other, ("ek maggi", None, None))
        assert list(lines(other)) == ["Maggi 2-Minute Noodles 70g"]  # the offer is over

    engine_run(story)


def test_greetings_of_a_seeded_customer_with_one_visit_stay():
    async def story(engine):
        assert (await engine.greeting(await engine.open_session(3))).screen == "Namaste Abdul ji, aaj kya de doon?"

    engine_run(story)


# ---------- the name, before and after ----------

@pytest.mark.parametrize("said", ["mera naam Suresh hai", "मेरा नाम सुरेश है", "main Suresh", "main Suresh hoon", "my name is Suresh"])
def test_a_name_before_the_order_is_never_a_product(said):
    async def story(engine):
        s = await engine.open_session(0)
        t = await turn(engine, s, said)
        assert t.say.screen in ("Ji Suresh ji, kya de doon?", "Hello Suresh, what can I get you?") and s.bill is None and not t.actions
        await talk(engine, s, ("ek parle g", None, None))
        t = await turn(engine, s, "haan")
        assert t.actions == ["order_confirmed", "name_step"] and t.shows[1][1]["state"] == "check" and "Naam" not in t.say.screen
        await talk(engine, s, ("haan", None, "saved"))

    engine_run(story)
    assert added() == 1 and one("SELECT COUNT(*) FROM requested_items") == 20


def test_a_name_and_an_order_in_one_sentence():
    async def story(engine):
        s = await engine.open_session(0)
        await talk(engine, s, ("mera naam Suresh hai, do parle g de do", "Kul ₹20, pakka kar doon?", None),
                   ("haan", "Shukriya, order pakka ho gaya. Suresh ji, sahi hai?", "check"), ("haan", SAVED, "saved"))

    engine_run(story)


@pytest.mark.parametrize("no", ["nahi", "नहीं", "no thanks", "naam nahi bataunga"])
def test_no_name_is_fine_and_she_asks_only_once(no):
    async def story(engine):
        s = await engine.open_session(0)
        await talk(engine, s, (ORDER, None, None), ("haan", ASK, "ask"), (no, None, "closed"), ("ek parle g", None, None))
        t = await turn(engine, s, "haan")
        assert t.actions == ["order_confirmed"] and "Naam" not in t.say.screen

    engine_run(story)
    assert added() == 0


def test_wrong_twice_then_the_field():
    async def story(engine):
        s = await engine.open_session(0)
        await talk(engine, s, (ORDER, None, None), ("haan", ASK, "ask"), ("Suresh", CHECK, "check"),
                   ("nahi", "Achha, ek baar phir naam bataiye.", "ask"), ("Ramesh", "Ramesh ji, sahi hai?", "check"),
                   ("nahi", "Koi baat nahi, naam screen par likh dijiye.", "type"))
        events = await engine.set_name(s, s.unsaved[0], "Rakesh")
        assert [e.payload["customer"]["name"] for e in events if getattr(e, "action", "") == "name_step"] == ["Rakesh"]

    engine_run(story)


def test_a_known_name():
    async def story(engine):
        first = await suresh(engine)
        s = await engine.open_session(0)
        await talk(engine, s, (ORDER, None, None), ("haan", ASK, "ask"), ("Suresh", KNOWN, "known"), ("haan", SAVED, "saved"))
        assert s.customer["id"] == first.customer["id"] and added() == 1
        s = await engine.open_session(0)
        await talk(engine, s, (ORDER, None, None), ("haan", ASK, "ask"), ("Suresh", KNOWN, "known"),
                   ("nahi", "Achha ji, poora naam bataiye.", "full"), ("Suresh Kumar", "Suresh Kumar ji, sahi hai?", "check"), ("haan", SAVED, "saved"))
        assert s.customer["id"] != first.customer["id"] and added() == 2

    engine_run(story)


def test_a_known_name_before_the_order():
    async def story(engine):
        first = await suresh(engine)
        s = await engine.open_session(0)
        await talk(engine, s, ("main Suresh hoon", KNOWN, None), ("haan", WELCOME, "saved"), ("haan", "Kul ₹50, pakka kar doon?", None))
        assert s.customer["id"] == first.customer["id"]
        s = await engine.open_session(0)  # the same with a bill that is open already
        await talk(engine, s, (ORDER, None, None), ("main Suresh hoon", KNOWN, None), ("haan", "Namaste Suresh ji! Kul ₹50, pakka kar doon?", "saved"))
        bill = s.bill["bill_id"]
        await talk(engine, s, ("haan", None, None))
        assert one("SELECT customer_id FROM bills WHERE id = ?", bill) == first.customer["id"]
        assert one("SELECT COUNT(*) FROM purchases WHERE bill_id = ? AND customer_id = ?", bill, first.customer["id"]) == 2

    engine_run(story)


@pytest.mark.parametrize("said", ["mera naam Chini Lal hai", "Chini Lal", "मेरा नाम चीनी लाल है", "main Chini Lal hoon"])
def test_a_name_with_a_product_in_it(said):
    async def story(engine):
        s = await engine.open_session(0)
        await talk(engine, s, (ORDER, None, None), ("haan", ASK, "ask"), (said, "Chini Lal ji, sahi hai?", "check"), ("haan", None, "saved"))

    engine_run(story)


def test_a_product_after_the_question_is_an_order():
    async def story(engine):
        s = await engine.open_session(0)
        await talk(engine, s, (ORDER, None, None), ("haan", ASK, "ask"), ("ek maggi", "Kul ₹14, pakka kar doon?", None))
        await talk(engine, s, ("main parle g loonga", None, None))
        assert set(lines(s)) == {"Maggi 2-Minute Noodles 70g", PARLE} and s.name is None

    engine_run(story)


@pytest.mark.parametrize("text", ["main maggi loonga", "main theek hoon", "mera naam kya hai", "mera naam bataun", "main abhi aata hoon", "do maggi"])
def test_these_have_no_name(text):
    assert names.told(text, lambda w: w in ("maggi", "chini")) is None


# ---------- Save on the page ----------

def test_save_twice_and_an_old_page():
    with TestClient(M.create_app(P.Parser(providers=[]))) as client:
        sid = start(client, 0)
        say(client, sid, ORDER)
        bill = shown(say(client, sid, "haan"))[1][1]["bill"]["bill_id"]

        def tap(event, **payload):
            r = client.post("/api/tap", json={"session_id": sid, "event": event, "payload": {"bill_id": bill, **payload}})
            return [p for a, p in shown(r.json()) if a == "name_step"], r

        for bad in ("7up", "x", "a" * 25, "  ", "Ram<b>"):
            steps, r = tap("name_set", name=bad)
            assert steps == [] and "akshar" in r.text
        (first,), _ = tap("name_set", name="  suresh ")
        (again,), _ = tap("name_set", name="Suresh")
        assert first == again and first["state"] == "saved" and first["customer"]["name"] == "Suresh" and added() == 1
        assert one("SELECT COUNT(*) FROM purchases WHERE bill_id = ?", bill) == 2
        assert tap("name_skipped")[0][0]["state"] == "saved"

        sid = start(client, 0)  # the same name from the next customer: yes and no are buttons
        say(client, sid, ORDER)
        bill = shown(say(client, sid, "haan"))[1][1]["bill"]["bill_id"]
        assert tap("name_set", name="Suresh")[0][0]["state"] == "known" and added() == 1
        assert tap("name_known", yes=False)[0][0]["state"] == "full"
        assert tap("name_set", name="Suresh Rao")[0][0]["state"] == "saved" and added() == 2
        assert failed(client.post("/api/tap", json={"session_id": sid, "event": "name_set", "payload": {"bill_id": bill}}), 422, "bad_request")


def test_no_thanks():
    with TestClient(M.create_app(P.Parser(providers=[]))) as client:
        sid = start(client, 0)
        say(client, sid, ORDER)
        bill = shown(say(client, sid, "haan"))[1][1]["bill"]["bill_id"]
        r = client.post("/api/tap", json={"session_id": sid, "event": "name_skipped", "payload": {"bill_id": bill}}).json()
        assert shown(r)[0][1]["state"] == "closed" and added() == 0


def test_a_failed_save_can_be_tried_again():
    async def story(engine):
        s = await engine.open_session(0)
        await talk(engine, s, (ORDER, None, None), ("haan", ASK, "ask"), ("Suresh", CHECK, "check"))
        real = engine.call

        async def broken(server, tool, args):
            return {"error": "down"} if tool == "assign_bill" else await real(server, tool, args)

        engine.call = broken
        t = await turn(engine, s, "haan")
        assert "dikkat" in t.say.screen and s.walk_in
        engine.call = real
        await talk(engine, s, ("haan", SAVED, "saved"))

    engine_run(story)
    assert added() == 1  # the name was saved the first time, and only then


# ---------- the tools ----------

def test_assign_bill_moves_one_bill_once():
    async def story(engine):
        s = await engine.open_session(0)
        for _ in range(2):
            await talk(engine, s, (ORDER, None, None))
            await turn(engine, s, "haan")
        return list(s.unsaved)

    one_bill, other = engine_run(story)
    new = cs.create_customer("Suresh", bill_id=one_bill)["customer_id"]
    assert cs.create_customer("suresh", bill_id=one_bill)["customer_id"] == new and added() == 1
    assert cs.assign_bill(one_bill, new) == {"ok": True, "bill_id": one_bill, "customer_id": new, "purchases": 2}
    assert cs.assign_bill(one_bill, new) == {"ok": True, "bill_id": one_bill, "customer_id": new, "purchases": 0}
    assert not cs.assign_bill(one_bill, 1)["ok"] and not cs.assign_bill(other, 999)["ok"] and not cs.assign_bill(99999, new)["ok"]
    assert not cs.assign_bill(other, walk_in_customer_id())["ok"]
    assert one("SELECT customer_id FROM bills WHERE id = ?", other) == walk_in_customer_id()


@pytest.mark.parametrize("name,ok", [("Jo", True), ("सुरेश कुमार", True), ("S. Kumar", True), ("சுரேஷ்", True), ("A" * 24, True), ("A", False),
                                     ("A" * 25, False), ("Ravi 2", False), ("<b>", False), ("..", False), ("walk-in", False)])
def test_which_names_are_allowed(name, ok):
    assert cs.create_customer(name)["created"] is ok


# ---------- a public link ----------

ANNA, BINA = "a" * 32, "b" * 32


@pytest.mark.parametrize("mode,private", [(None, False), ("shared", False), ("private", True), ("Private ", True), ("typo", True)])
def test_who_sees_a_new_name(monkeypatch, mode, private):
    if mode:
        monkeypatch.setenv("NEW_CUSTOMERS", mode)
    with TestClient(M.create_app(P.Parser(providers=[]))) as client:
        def session(device, customer_id=0):
            return client.post("/api/session", json={"customer_id": customer_id}, headers={"X-Device": device} if device else {})

        def order_as(device, *answers):
            sid = session(device).json()["session_id"]
            for text in (ORDER, "haan", *answers):
                body = say(client, sid, text)
            return body

        new = shown(order_as(ANNA, "Suresh", "haan"))[1][1]["customer"]["id"]
        sees = {d: "Suresh" in [c["name"] for c in client.get("/api/bootstrap", headers={"X-Device": d} if d else {}).json()["customers"]]
                for d in (ANNA, BINA, None, "short")}
        assert sees == {ANNA: True, BINA: not private, None: not private, "short": not private}
        assert session(ANNA, new).status_code == 200
        assert failed(session(BINA, new), 404, "unknown_customer") if private else session(BINA, new).status_code == 200
        assert order_as(BINA, "Suresh")["say"]["screen"] == (CHECK if private else KNOWN)
        assert order_as(ANNA, "Suresh")["say"]["screen"] == KNOWN
        assert session(BINA, 1).status_code == 200  # the demo customers are everybody's
        assert ANNA not in json.dumps([one("SELECT added_by FROM customers WHERE id = ?", new)])  # only its hash is stored


def test_a_reset_forgets_new_customers(monkeypatch):
    monkeypatch.setenv("DEMO_KEY", "k")
    with TestClient(M.create_app(P.Parser(providers=[]))) as client:
        sid = start(client, 0)
        for text in (ORDER, "haan", "Suresh", "haan"):
            say(client, sid, text)
        assert client.post("/api/reset", headers={"X-Demo-Key": "k"}).json() == {"ok": True}
        assert added() == 0
        execute("UPDATE products SET stock = 50 WHERE name = ?", BREAD)
        say(client, sid, ORDER)
        assert say(client, sid, "haan")["say"]["screen"] == ASK  # a new customer again
