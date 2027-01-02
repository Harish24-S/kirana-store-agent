"""Customers do not know what this shop sells: a brand we do not have is never swapped silently, "kya kya milta hai" and "kuch meetha"
get names, and what we do not sell gets an honest answer. In both scripts, by voice and by typing, never with a model."""
import asyncio
from datetime import datetime, timedelta

import pytest
from loguru import logger
from test_brain import DEMO_HI, call
from test_engine import DEMO, GOOD_DAY, MAGGI, MOTHER, lines, one, run, turn

from agent import parser as P
from agent.phrases import compose
from agent.shop_words import ABSENT, DESCRIBING, KIND_OF
from common.db import get_conn
from common.text import norm

pytestmark = pytest.mark.usefixtures("db")
PARLE, MARIE, BREAD, EGGS = "Parle-G Biscuits 80g", "Britannia Marie Gold 250g", "Modern White Bread 400g", "Farm Eggs (6 pcs)"
YIPPEE, RAMEN, LUX, DETTOL = "Yippee Magic Masala Noodles 70g", "Top Ramen Curry Noodles 70g", "Lux Soap 100g", "Dettol Original Soap 125g"
NANDINI, LAYS = "Nandini Toned Milk 500ml", "Lay's Magic Masala 52g"
BISCUITS = "Parle-G, Good Day aur Marie Gold hain. Kaun sa doon?"
MONACO = f"Monaco nahi hai. {BISCUITS}"
LIST = "Doodh, bread, ande, noodles, biscuit, chai, atta, dal aur sabun hai. Kya doon?"
KIRANA = "Yeh toh kirana ki dukaan hai ji! Doodh, bread ya biscuit chahiye?"
PRIVATE = "Yeh hum nahi rakhte."
WHICH = "Kaun sa saamaan? Naam bataiye."
MORE = "Aur kuch chahiye?"


def noted(thing):
    return f"{thing} hum nahi rakhte, par note kar liya. {MORE}"


# The examples of the owner: (Roman, Devanagari, the caption)
BRANDS = [
    ("monaco biscuit de do", "मोनाको बिस्किट दे दो", MONACO),
    ("wai wai noodles", "वाई वाई नूडल्स", "Wai wai nahi hai. Maggi, Yippee aur Top Ramen hain. Kaun sa doon?"),
    ("taj mahal chai", "ताज महल चाय", "Taj mahal nahi hai. Tata Tea aur Red Label hain. Kaun sa doon?"),
    ("bingo chips", "बिंगो चिप्स", "Bingo nahi hai. Lay's, Kurkure aur Aloo Bhujia hain. Kaun sa doon?"),
    ("rin sabun hai kya", "रिन साबुन है क्या", "Rin nahi hai. Lux, Dettol aur Lifebuoy hain."),
]
LISTS = [(r, h, LIST) for r, h in (("kya kya milta hai?", "क्या क्या मिलता है?"), ("aapke paas kya hai?", "आपके पास क्या है?"), ("saamaan dikhao", "सामान दिखाओ"))]
NEEDS = [
    ("kuch meetha", "कुछ मीठा", BISCUITS), ("chai ke saath kuch", "चाय के साथ कुछ", BISCUITS),
    ("nashte ke liye kuch", "नाश्ते के लिए कुछ", "Modern Bread, Farm Eggs aur Maggi hain. Kaun sa doon?"),
    ("kuch namkeen", "कुछ नमकीन", "Lay's, Kurkure aur Aloo Bhujia hain. Kaun sa doon?"),
]
ABSENT_ONES = [
    ("colgate de do", "कोलगेट दे दो", noted("Colgate")), ("toothpaste hai", "टूथपेस्ट है", noted("Toothpaste")), ("shampoo chahiye", "शैम्पू चाहिए", noted("Shampoo")),
    ("namak de do", "नमक दे दो", noted("Namak")), ("pyaaz de do", "प्याज दे दो", noted("Pyaaz")), ("paneer milega", "पनीर मिलेगा", noted("Paneer")),
    ("ghee de do", "घी दे दो", noted("Ghee")), ("butter de do", "बटर दे दो", noted("Butter")), ("cold drink hai kya", "कोल्ड ड्रिंक है क्या", noted("Cold drink")),
    ("detergent de do", "डिटर्जेंट दे दो", noted("Detergent")), ("pepsi milega", "पेप्सी मिलेगा", noted("Pepsi")), ("surf excel de do", "सर्फ एक्सेल दे दो", noted("Surf excel")),
    ("iphone de do", "आईफोन दे दो", KIRANA), ("pizza milega", "पिज़्ज़ा मिलेगा", KIRANA), ("haathi chahiye", "हाथी चाहिए", KIRANA),
    ("dawai hai kya", "दवाई है क्या", PRIVATE), ("cigarette de do", "सिगरेट दे दो", PRIVATE), ("beer milegi", "बीयर मिलेगी", PRIVATE),
    ("paracetamol de do", "पैरासिटामोल दे दो", PRIVATE), ("pepsi aur shampoo de do", "पेप्सी और शैम्पू दे दो", "Pepsi aur shampoo nahi hain."),
]
EXAMPLES = BRANDS + LISTS + NEEDS + ABSENT_ONES


@pytest.fixture(autouse=True)
def no_hidden_errors(caplog):
    errors = []
    sink = logger.add(lambda m: errors.append(m.record["message"]), level="ERROR")
    yield
    logger.remove(sink)
    assert errors == [] and [r.message for r in caplog.records if r.levelname == "ERROR"] == []


def talk(*conversations, customer=0):
    """Each conversation: [(sentence or (product, qty) to tap, caption or None, bill after it or "same")], each in a new session."""
    async def story(engine):
        for steps in conversations:
            s = await engine.open_session(customer)
            await engine.greeting(s)
            for said, reply, bill in steps:
                before, t = lines(s), None
                if isinstance(said, tuple):
                    await engine.set_qty(s, 0, one("SELECT id FROM products WHERE name = ?", said[0]), said[1])
                else:
                    t = await turn(engine, s, said)
                where = f"{steps} at {said!r}: {t and t.say.screen} {lines(s)}"
                assert reply is None or t.say.screen == reply, where
                assert lines(s) == (before if bill == "same" else bill), where
                assert t is None or len([c for c in t.say.voice if c in "।.?!"]) <= 2, where
            if s.bill:
                await engine.cancel_bill(s, 0)

    run(story, P.Parser(providers=[]))


def requests(since=""):
    with get_conn() as conn:
        return [(r["name"], r["customer_id"]) for r in conn.execute("SELECT * FROM requested_items WHERE id > ? ORDER BY id", (since or 0,))]


# ---------- every example ----------

def test_every_example_by_typing():
    """In both scripts, also with a bill open: nothing is added."""
    talk(*([(text, caption, None)] for *texts, caption in EXAMPLES for text in texts))
    talk(*([("do bread dena", None, {BREAD: 2}), (text, None, "same")] for *texts, _ in EXAMPLES for text in texts))


def test_every_example_by_voice():
    async def story(c, _):
        for *texts, caption in EXAMPLES:
            for text in texts:
                c.counter.noes = 0  # each one as if it were the first
                spoken, shown = await c.say(text)
                assert shown[0] == ("caption", {"who": "customer", "text": text}) and shown[-1] == ("caption", {"who": "agent", "text": caption}), text
                assert spoken == c.counter.last_say.voice and c.counter.bill is None, text
                c.counter.noted.clear()

    call(story)


def test_english():
    talk([("what do you have?", "We have milk, bread, eggs, noodles, biscuits, tea, atta, dal and soap. What would you like?", None)],
         [("give me two monaco biscuit", "We don't have Monaco, but we have Parle-G, Good Day and Marie Gold. Which one would you like?", None), ("the second one", None, {GOOD_DAY: 2})],
         [("do you have rin soap", "We don't have Rin. We have Lux, Dettol and Lifebuoy.", None)],
         [("हरी मिर्च दे दो", noted("Mirchi"), None)],
         [("something sweet", "We have Parle-G, Good Day and Marie Gold. Which one would you like?", None)],
         [("do you have toothpaste", "We don't keep toothpaste, but I've noted it. Anything else?", None)],
         [("do you have pizza", "This is just a grocery shop! Would you like milk, bread or biscuits?", None)],
         [("can i have a cigarette", "We don't keep that.", None)])


def test_spoken_hindi():
    said = {}

    async def story(engine):
        for text in ("monaco biscuit de do", "रिन साबुन है क्या", "क्या क्या मिलता है", "कोलगेट दे दो", "हाथी चाहिए", "सिगरेट दे दो", "पेप्सी और शैम्पू दे दो"):
            said[text] = (await turn(engine, await engine.open_session(0), text)).say.voice

    run(story, P.Parser(providers=[]))
    assert list(said.values()) == [
        "मोनाको नहीं है, पर पारले जी, गुड डे और मैरी गोल्ड हैं। कौन सा दूँ?", "रिन नहीं है। लक्स साबुन, डेटॉल साबुन और लाइफबॉय साबुन हैं।",
        "दूध, ब्रेड, अंडे, नूडल्स, बिस्किट, चाय, आटा, दाल और साबुन है। क्या दूँ?", "कोलगेट हम नहीं रखते, पर नोट कर लिया। और कुछ चाहिए?",
        "यह तो किराने की दुकान है जी! दूध, ब्रेड या बिस्किट चाहिए?", "यह हम नहीं रखते।", "पेप्सी और शैंपू नहीं हैं।"]


@pytest.mark.parametrize("text", [t for r, h, _ in EXAMPLES for t in (r, h)] + ["what do you have?", "something sweet"])
def test_none_of_these_asks_a_model(monkeypatch, text):
    monkeypatch.setenv("PARSER_MODE", "auto")
    monkeypatch.setattr(P, "_providers", lambda: pytest.fail("a model was asked"))
    assert asyncio.run(P.Parser().parse(text, [MAGGI])).source == "rules"


def test_the_demo_order_is_still_85():
    for demo in (DEMO, DEMO_HI):
        talk([(demo, "Amul Taaza Milk khatam hai, Mother Dairy Toned Milk daal diya. Kul ₹85, pakka kar doon?", {MAGGI: 2, MOTHER: 1, GOOD_DAY: 1})], customer=1)


# ---------- A: the answer to "Kaun sa doon?" ----------

@pytest.mark.parametrize("first", ["do monaco biscuit de do", "दो मोनाको बिस्किट दे दो"])
def test_choosing_one(first):
    choose = lambda text, bill: [(first, MONACO, None), (text, None, bill)]  # noqa: E731
    talk(*(choose(t, {PARLE: 2}) for t in ("parle g", "parle g de do", "पारले जी", "पारले जी दे दो", "pehla wala", "pehla", "पहला वाला", "पहला दे दो", (PARLE, 1))),
         *(choose(t, {GOOD_DAY: 2}) for t in ("good day", "गुड डे दे दो", "doosra", "doosra wala de do", "दूसरा", "haan good day", (GOOD_DAY, 1))),
         *(choose(t, {MARIE: 2}) for t in ("marie gold", "teesra", "तीसरा वाला", "aakhri wala")),
         *(choose(t, {GOOD_DAY: 3}) for t in ("doosra teen de do", "teen good day de do", "तीन गुड डे दे दो")))
    talk(*([(first, None, None), (no, MORE, None), ("doosra", None, None), ("parle g de do", None, {PARLE: 1})] for no in ("nahi", "नहीं चाहिए")),
         [(first, None, None), ("ek bread dena", None, {BREAD: 1}), ("pehla wala", None, "same")],  # any other sentence ends it
         [(first, None, None), ("haan", WHICH, None), ("pehla wala", None, {PARLE: 2})],
         [(first, None, None), ("ek bread dena", None, {BREAD: 1}), ((PARLE, 1), None, {BREAD: 1, PARLE: 1})],
         [("gokul doodh de do", "Gokul nahi hai. Mother Dairy aur Nandini hain. Kaun sa doon?", None), ("teesra", WHICH, None), ("doosra", None, {NANDINI: 1})],
         [(first, None, None), ("good day", None, {GOOD_DAY: 2}), ("confirm kar do", None, None)])


def test_focus_and_the_usual_one_first(pid):
    from test_engine import drafts

    async def story(engine):
        for customer, first in ((0, PARLE), (2, MARIE)):  # Priya buys Marie Gold
            s = await engine.open_session(customer)
            t = await turn(engine, s, "monaco biscuit de do")
            assert t.actions == ["item_focus"] * 3 and {p["state"] for _, p in t.shows} == {"found"} and t.shows[0][1]["product_id"] == pid(first)
            assert drafts() == 0

    run(story, P.Parser(providers=[]))


def test_only_what_is_in_stock():
    from test_engine import execute
    execute("UPDATE products SET stock = 0 WHERE name = ?", PARLE)
    execute("UPDATE products SET stock = 0 WHERE category = 'tea' AND name LIKE 'Tata%'")
    execute("UPDATE products SET stock = 0 WHERE category IN ('soap', 'bread')")
    talk([("monaco biscuit de do", "Monaco nahi hai. Good Day, Marie Gold aur Bourbon hain. Kaun sa doon?", None)],
         [("do taj mahal chai", "Taj mahal nahi hai. Red Label hai, ₹145. Doon?", None), ("haan", None, {"Red Label Tea 250g": 2})],
         [("rin sabun de do", f"Rin nahi hai. {MORE}", None)],
         [("kya kya milta hai", "Doodh, ande, noodles, biscuit, chai, atta, dal, namkeen aur chawal hai. Kya doon?", None)],
         [("maggi aur rin sabun hai kya", "Maggi Noodles hai, ₹14, Rin nahi hai. Doon?", None), ("haan", None, {MAGGI: 1})],
         [("pizza de do", "Yeh toh kirana ki dukaan hai ji! Doodh, biscuit ya ande chahiye?", None)])


def test_the_other_items_go_on_the_bill():
    talk(*([(text, MONACO, {MAGGI: 2}), ("good day", "Kul ₹118, pakka kar doon?", {MAGGI: 2, GOOD_DAY: 3}), ("haan", None, None)]
           for text in ("do maggi aur teen monaco biscuit de do",)),
         [("दो यिप्पी तीन मोनाको बिस्किट दे दो", MONACO, {YIPPEE: 2}), ("पहला", None, {YIPPEE: 2, PARLE: 3})],
         [("do yippee aur ek pepsi de do", "Pepsi hum nahi rakhte, par note kar liya. Kul ₹30, pakka kar doon?", {YIPPEE: 2})],
         [("do yippee, pepsi aur shampoo de do", "Pepsi aur shampoo nahi hain. Kul ₹30, pakka kar doon?", {YIPPEE: 2})],
         [("teen monaco biscuit aur do rin sabun de do", "Monaco aur Rin nahi hain. Parle-G, Good Day aur Lux hain. Kaun sa doon?", None), ("lux", None, {LUX: 2})],
         [("monaco biscuit aur pepsi de do", "Pepsi hum nahi rakhte, par note kar liya, Monaco nahi hai. Parle-G, Good Day aur Marie Gold mein se kaun sa doon?", None)])


def test_instead_of_this_one():
    offer = "Wai wai nahi hai. Maggi aur Top Ramen hain. Kaun sa doon?"
    for text in ("yeh nahi, wai wai noodles de do", "यह नहीं, वाई वाई नूडल्स दे दो"):
        talk(*([("do yippee dena", None, {YIPPEE: 2}), (text, offer, "same"), (pick, None, {RAMEN: 2})] for pick in ("doosra", (RAMEN, 1))))


def test_a_brand_next_to_a_known_word_is_not_swapped_either():
    talk([("mother dairy ghee de do", noted("Mother dairy ghee"), None)], [("amul butter de do", noted("Amul butter"), None)],
         [("amul biscuit de do", f"Amul biscuit nahi hai. {BISCUITS}", None)], [("अमूल बिस्किट दे दो", f"Amul biscuit nahi hai. {BISCUITS}", None)],
         [("parle monaco biscuit de do", f"Parle monaco biscuit nahi hai. {BISCUITS}", None)],
         [("amul gold doodh de do", "Amul gold doodh nahi hai. Mother Dairy aur Nandini hain. Kaun sa doon?", None)],
         [("atta noodles de do", "Atta noodles nahi hai. Maggi, Yippee aur Top Ramen hain. Kaun sa doon?", None)],
         [("chocolate de do", noted("Chocolate"), None)], [("masala de do", noted("Masala"), None)])


def test_words_that_are_no_names():
    talk(*([(t, None, {PARLE: 1})] for t in (
        "biscuit de do", "accha biscuit de do", "sasta wala biscuit de do", "chhota packet biscuit de do", "bada biscuit de do", "बिस्किट दे दो", "अच्छा बिस्किट दे दो",
        "सस्ता बिस्किट दे दो", "छोटा वाला बिस्किट दे दो", "बच्चों के लिए बिस्किट", "biscuit khilao yaar", "chai ke saath biscuit de do", "चाय के साथ बिस्किट दे दो")),
         [("namkeen de do", None, {LAYS: 1})], [("chocolate biscuit de do", None, {"Britannia Bourbon 150g": 1})], [("brown bread de do", None, {"Harvest Gold Brown Bread 400g": 1})])
    talk(*([(t, None, {GOOD_DAY: 1})] for t in ("pichli baar wala biscuit de do", "पिछली बार वाला बिस्किट दे दो")), customer=1)


def test_taking_off_a_biscuit_still_works():
    talk([("ek parle g dena", None, {PARLE: 1}), ("sasta biscuit hata do", None, None)], [("ek parle g dena", None, {PARLE: 1}), ("monaco biscuit hata do", None, "same")])


# ---------- B and C ----------

def test_a_yes_to_the_list_never_confirms():
    for text in ("kya kya milta hai", "iphone hai kya"):
        talk([("do bread dena", None, {BREAD: 2}), (text, None, "same"), ("haan", WHICH, "same"), ("ek lux", None, {BREAD: 2, LUX: 1})])


@pytest.mark.parametrize("text", ["pichli baar kya liya tha", "kitna hua", "maggi hai kya", "biscuit dikhao", "stock dikhao", "kya?", "aaj kitni bikri hui", "chai de do",
                                  "nashta ho gaya kya bhaiya", "namkeen de do"])
def test_not_a_list_and_not_a_need(text):
    assert P.rule_parse(text).intent not in ("list", "need")


def test_choosing_after_a_need():
    talk([("nashte ke liye kuch", None, None), ("ande de do", None, {EGGS: 1})], [("kuch meetha", None, None), ("doosra wala", None, {GOOD_DAY: 1})],
         [("कुछ नमकीन", None, None), ("पहला", None, {LAYS: 1})])


# ---------- D ----------

def test_the_second_no_in_a_row_gets_the_list():
    talk([("colgate de do", noted("Colgate"), None), ("shampoo hai kya", LIST, None), ("namak de do", noted("Namak"), None)],
         [("कोलगेट दे दो", noted("Colgate"), None), ("कोलगेट दे दो", LIST, None)],
         [("pizza de do", KIRANA, None), ("pepsi de do", LIST, None)], [("charger hai", None, None), ("pepsi aur shampoo de do", LIST, None)],
         [("colgate de do", None, None), ("kya?", noted("Colgate"), None), ("namak de do", LIST, None)],  # "say that again" is not in between
         [("colgate de do", None, None), ("ek bread dena", None, {BREAD: 1}), ("namak de do", "Namak hum nahi rakhte, par note kar liya. Kul ₹40, pakka kar doon?", "same")],
         [("cigarette de do", PRIVATE, None), ("beer de do", PRIVATE, None)])


def test_what_is_written_down():
    last = one("SELECT MAX(id) FROM requested_items")

    async def story(engine):
        s = await engine.open_session(2)
        for text in ("colgate de do", "कोलगेट है क्या", "pepsi aur shampu de do", "tata namak", "iphone de do", "cigarette de do", "dawai chahiye", "xyzabc de do", "monaco biscuit de do"):
            await turn(engine, s, text)
        assert requests(last) == [("colgate", 2), ("pepsi", 2), ("shampoo", 2), ("namak", 2)]
        await turn(engine, await engine.open_session(0), "colgate de do")  # another customer
        assert [n for n, _ in requests(last)][-1] == "colgate" and len(requests(last)) == 5
        calls = [c for c in s.trace if c["tool"] == "note_request"]
        assert len(calls) == 4 and all(c["ok"] for c in calls)

    run(story, P.Parser(providers=[]))


def test_cut_off_and_said_again_is_one_request():
    last = one("SELECT MAX(id) FROM requested_items")

    async def story(engine):
        s = await engine.open_session(0)
        async for _ in engine.handle(s, "colgate de do"):
            break
        assert (await turn(engine, s, "colgate de do")).say.screen == noted("Colgate")  # not the second no
        assert len(requests(last)) == 1

    run(story, P.Parser(providers=[]))


def test_she_says_noted_only_if_it_is():
    async def story(engine):
        real = engine.call

        async def broken(server, tool, args):
            return {"error": "disk full"} if tool == "note_request" else await real(server, tool, args)

        engine.call = broken
        s = await engine.open_session(0)
        assert (await turn(engine, s, "colgate de do")).say.screen == f"Colgate hum nahi rakhte. {MORE}" and s.noted == set()

    run(story, P.Parser(providers=[]))


def test_the_tool():
    from servers.inventory_server import note_request
    assert note_request("  Colgate ", 1) == {"ok": True, "name": "colgate"}
    assert not note_request("", 1)["ok"] and not note_request("x" * 61)["ok"] and not note_request("colgate", 999)["ok"]


def test_the_seeded_requests():
    with get_conn() as conn:
        rows = conn.execute("SELECT name, COUNT(*) AS n FROM requested_items GROUP BY name ORDER BY n DESC").fetchall()
        times = [r["created_at"] for r in conn.execute("SELECT created_at FROM requested_items")]
    assert sum(r["n"] for r in rows) == 20 and [r["name"] for r in rows[:3]] == ["colgate", "shampoo", "namak"] and rows[0]["n"] > rows[1]["n"] > rows[2]["n"]
    now = datetime.now()
    assert all(now - timedelta(days=7) < datetime.fromisoformat(t) < now for t in times)


# ---------- the words ----------

def test_no_product_is_on_the_list_of_what_we_do_not_sell():
    """Whole names and general words. "masala" and "chocolate" are only parts of a name."""
    with get_conn() as conn:
        rows = conn.execute("SELECT name, aliases, aliases_hi FROM products").fetchall()
    names = {tuple(norm(a).split()) for r in rows for a in (r["name"], *r["aliases"].split(","), *r["aliases_hi"].split(","))}
    assert names & set(ABSENT) == set() and set(KIND_OF) & set(ABSENT) == set()
    assert {w for n in names for w in n if len(n) == 1} & DESCRIBING == {"taaza"}  # Amul Taaza: the product search looks first


# ---------- in a call ----------

def test_choosing_in_a_call():
    async def story(c, _):
        for first, pick, bill in (("दो मोनाको बिस्किट दे दो", "दूसरा वाला", {GOOD_DAY: 2}), ("do monaco biscuit de do", "pehla wala", {PARLE: 2}), ("कुछ मीठा", "मैरी गोल्ड", {MARIE: 1})):
            assert [a for a, _ in (await c.say(first))[1]].count("item_focus") == 3
            assert (await c.say("मम्मी चलो ना"))[0] == ""  # background talk does not end the question
            await c.say(pick)
            assert lines(c.counter) == bill
            await c.say("cancel kar do")

    call(story)


def test_background_talk_about_these_things():
    texts = ("चाय पी के आते हैं", "pizza kha ke aaye hain", "कोलगेट से दाँत साफ करो बेटा", "mummy ne nashta bana diya", "हाथी देखा था कल", "phone pe kar diya hai")

    async def story(engine):
        s = await engine.open_session(0)
        assert [t for t in texts if await engine.meant_for_her(s, t)] == []
        assert [t for r, h, _ in EXAMPLES for t in (r, h) if not await engine.meant_for_her(s, t)] == []

    run(story, P.Parser(providers=[]))


def test_silence_repeats_the_question():
    async def story(engine):
        s = await engine.open_session(0)
        say = (await turn(engine, s, "monaco biscuit de do")).say
        assert engine.reminder(s) == say and compose("hi", [], "anything_else") != say

    run(story, P.Parser(providers=[]))
