"""She remembers regulars, offers a second substitute and answers what people say around an order. All in the rules, without an
LLM, in both scripts. One engine serves many conversations; each has its own session, and its bill is cancelled at the end."""
import asyncio

import pytest
from test_brain import DEMO_HI, call
from test_engine import AMUL, DEMO, GOOD_DAY, MAGGI, MOTHER, execute, lines, run, turn

from agent import parser as P
from agent.phrases import P as Product
from agent.phrases import Wali

pytestmark = pytest.mark.usefixtures("db")
NANDINI, BREAD, PARLE, YIPPEE = ("Nandini Toned Milk 500ml", "Modern White Bread 400g", "Parle-G Biscuits 80g", "Yippee Magic Masala Noodles 70g")
MILK = {MOTHER: 1}
DEMO_BILL = {MAGGI: 2, MOTHER: 1, GOOD_DAY: 1}
USUAL = {MAGGI: 2, MOTHER: 2, PARLE: 2}
LAST = {MAGGI: 2, MOTHER: 2, GOOD_DAY: 1}
ASK_28 = "Kul ₹28, pakka kar doon?"
SWAP = "Mother Dairy Toned Milk ki jagah Nandini Toned Milk daal diya. Kul ₹24, pakka kar doon?"
OFFER_NANDINI = "Nandini Toned Milk hai, ₹24. Doon?"
NOT_CLEAR = "Maaf kijiye, samajh nahi aaya. Saamaan ka naam aur ginti bataiye."
RECALL = "Pichli baar Amul Taaza Milk, Britannia Good Day Cashew aur Maggi Noodles liya tha. "


def talk(*conversations, customer=1, prepare=None):
    """Each conversation: [(sentence, reply or None, bill after it or "same")]. The parser is the real one, in rules mode."""
    async def story(engine):
        if prepare:
            prepare()
        for steps in conversations:
            s = await engine.open_session(customer)
            await engine.greeting(s)
            for text, reply, bill in steps:
                before = lines(s)
                t = await turn(engine, s, text)
                where = f"{steps} at {text!r}: {t.say.screen} {lines(s)}"
                assert reply is None or t.say.screen == reply, where
                assert lines(s) == (before if bill == "same" else bill), where
                assert len([c for c in t.say.voice if c in "।?!"]) <= 2, where
            if s.bill:
                await engine.cancel_bill(s, 0)

    run(story, P.Parser(providers=[]))


def both(roman, hindi, *steps):
    """The same conversation with the last sentence of `steps` in Roman and in Devanagari. {} marks it."""
    return [[(text if text != "{}" else said, *rest) for text, *rest in steps] for said in (roman, hindi)]


# ---------- she remembers regulars ----------

def greetings(*ids, lang="hi", prepare=None):
    async def story(engine):
        if prepare:
            prepare()
        return [(await engine.greeting(await engine.open_session(i, lang))) for i in ids]

    return run(story)


def test_greeting_of_a_weekly_regular():
    rohan, priya, abdul, vikram, walk_in = greetings(1, 2, 3, 5, 0)
    assert rohan.voice == "नमस्ते रोहन जी! हमेशा वाली मैगी दूँ, या कुछ और?"
    assert rohan.screen == "Namaste Rohan ji! Hamesha wali Maggi Noodles doon, ya kuch aur?"
    assert vikram.voice == "नमस्ते विक्रम जी! हमेशा वाला छह अंडे का पैकेट दूँ, या कुछ और?"
    assert [x.screen for x in (priya, abdul, walk_in)] == [
        "Namaste Priya ji, aaj kya de doon?", "Namaste Abdul ji, aaj kya de doon?", "Namaste ji, aaj kya de doon?"]


def test_greeting_in_english_and_without_stock():
    assert greetings(1, lang="en")[0].screen == "Hello Rohan! Your usual Maggi Noodles, or something else?"
    sold_out = greetings(1, prepare=lambda: execute("UPDATE products SET stock = 0 WHERE name = ?", MAGGI))
    assert sold_out[0].screen == "Namaste Rohan ji, aaj kya de doon?"


def test_wali_or_wala():
    assert [Wali({"category": c}).voice("deva") for c in ("noodles", "bread", "milk", "biscuit")] == ["वाली", "वाली", "वाला", "वाला"]
    assert Product({"name": MAGGI, "spoken_hi": "मैगी"}).voice("deva") == "मैगी"


def test_yes_to_the_greeting_adds_the_usual_quantity():
    talk(*([(yes, ASK_28, {MAGGI: 2})] for yes in ("haan", "हाँ", "de do", "दे दो", "haan de do")),
         [("ek de do", None, {MAGGI: 1})], [("teen de do", None, {MAGGI: 3})],
         [("nahi", "Aur kuch chahiye?", None), ("haan", None, None)],
         [("ek bread dena", None, {BREAD: 1}), ("bread hai kya", None, "same")],
         [("kuch aur", "Ji, boliye.", None)], [("कुछ और", "Ji, boliye.", None)])


def test_the_demo_sentence_still_ends_the_offer():
    talk(*([(demo, "Amul Taaza Milk khatam hai, Mother Dairy Toned Milk daal diya. Kul ₹85, pakka kar doon?", DEMO_BILL)]
           for demo in (DEMO, DEMO_HI)))


def test_the_usual_without_a_name():
    talk(*([(text, ASK_28, {MAGGI: 2})] for text in (
            "jo har Sunday leta hoon wo de do", "जो हर संडे लेता हूँ वो दे दो", "जो हर रविवार लेता हूँ वो दे दो")),
         *([(text, None, USUAL)] for text in (
            "wahi usual de do", "mera usual de do", "hamesha wala de do", "वही यूज़ुअल दे दो", "मेरा यूज़ुअल दे दो", "हमेशा वाला दे दो")))


def test_no_pattern_means_the_usual_items():
    talk([("jo har sunday leta hoon wo de do", None, {"Sugar Loose 1kg": 2, "Toor Dal 1kg": 1, "Fortune Sunflower Oil 1L": 2})], customer=3)
    talk([("jo har sunday leta hoon wo de do", "Aapka purana record nahi mila. Bataiye, kya chahiye?", None)],
         [("pichli baar kya liya tha?", "Aapka purana record nahi mila. Bataiye, kya chahiye?", None)], customer=0)


def test_last_time_is_named_and_offered():
    again = RECALL + "Wahi de doon?"
    talk(*both("pichli baar kya liya tha?", "पिछली बार क्या लिया था?", ("{}", again, None), ("haan", None, LAST)),
         # with a bill open, what is on it already is not added twice
         *both("pichli baar kya liya tha?", "पिछली बार क्या लिया था", ("ek bread dena", None, {BREAD: 1}), ("{}", again, "same"),
               ("हाँ", None, {BREAD: 1, **LAST})),
         [("do maggi dena", None, {MAGGI: 2}), ("pichli baar kya liya tha", again, "same"), ("haan", None, LAST)],
         [(DEMO, None, DEMO_BILL), ("pichli baar kya liya tha", RECALL + "Kul ₹85, pakka kar doon?", "same")],
         [("pichli baar kya liya tha", again, None), ("nahi", "Aur kuch chahiye?", None)])


def test_a_day_with_two_bills_is_one_visit():
    async def story(engine):
        s = await engine.open_session(2)
        for text in ("do maggi dena", "haan", "ek maggi aur ek bread dena", "haan"):
            await turn(engine, s, text)
        assert (await turn(engine, s, "pichli baar kya liya tha")).say.screen.count("Maggi") == 1
        await turn(engine, s, "haan")
        assert lines(s) == {MAGGI: 2, BREAD: 1}  # three, but two are left

    run(story, P.Parser(providers=[]))


# ---------- a second choice ----------

@pytest.mark.parametrize("first,bill", [("ek doodh dena", MILK), ("एक दूध देना", MILK)])
def test_another_milk_takes_its_place(first, bill):
    talk(*([(first, None, bill), (text, SWAP, {NANDINI: 1})] for text in (
            "koi aur doodh dikhao", "doosra doodh de do", "कोई और दूध दिखाओ", "दूसरा दूध दे दो", "yeh nahi, doosra dikhao", "दूसरा दिखाओ")),
         [(first, None, bill), ("koi aur doodh dikhao", SWAP, {NANDINI: 1}),
          ("कोई और दूध दिखाओ", "Iske alawa koi aur nahi hai. Kul ₹24, pakka kar doon?", "same")],
         [(first, None, bill), ("koi aur doodh hai?", OFFER_NANDINI, "same"), ("haan", SWAP, {NANDINI: 1})],
         [(first, None, bill), ("कोई और दूध है", OFFER_NANDINI, "same"), ("nahi", None, "same")])


def test_the_place_and_the_quantity_stay():
    talk([("do doodh aur ek bread dena", None, {MOTHER: 2, BREAD: 1}), ("doosra doodh de do", None, {NANDINI: 2, BREAD: 1})],
         [(DEMO, None, DEMO_BILL), ("koi aur doodh dikhao", None, {MAGGI: 2, NANDINI: 1, GOOD_DAY: 1})],
         [(DEMO_HI, None, DEMO_BILL), ("यह नहीं, नंदिनी दे दो", None, {MAGGI: 2, NANDINI: 1, GOOD_DAY: 1})])


def test_mother_dairy_is_not_wanted():
    removed = "Mother Dairy Toned Milk hata diya. " + OFFER_NANDINI
    for first in ("ek doodh dena", "एक दूध देना"):
        talk(*both("mother dairy nahi chahiye", "मदर डेयरी नहीं चाहिए", (first, None, MILK), ("{}", removed, None),
                   ("haan", "Kul ₹24, pakka kar doon?", {NANDINI: 1}), ("nandini nahi chahiye",
                    "Nandini Toned Milk hata diya, iske alawa koi aur nahi hai. Ab bill khaali hai.", None)),
             [("do maggi do doodh dena", None, {MAGGI: 2, MOTHER: 2}), ("mother dairy nahi chahiye", None, {MAGGI: 2}),
              ("haan", None, {MAGGI: 2, NANDINI: 2})],
             [(first, None, MILK), ("yeh nahi chahiye", removed, None), ("nahi", "Aur kuch chahiye?", None), ("ek doodh dena", None, {NANDINI: 1})])


def test_an_item_that_replaced_nothing_is_only_removed():
    talk([("do maggi ek bread dena", None, {MAGGI: 2, BREAD: 1}), ("bread nahi chahiye", "Modern White Bread hata diya. " + ASK_28, {MAGGI: 2})],
         [(DEMO, None, DEMO_BILL), ("doodh nahi chahiye", "Mother Dairy Toned Milk hata diya. Kul ₹58, pakka kar doon?", {MAGGI: 2, GOOD_DAY: 1})])


def test_only_amul():
    keep = "Amul Taaza Milk khatam hai. Mother Dairy Toned Milk rakhoon?"
    talk(*both("amul hi chahiye", "अमूल ही चाहिए", ("ek doodh dena", None, MILK), ("{}", keep, "same"),
               ("haan", "Kul ₹27, pakka kar doon?", "same")),
         *both("amul hi chahiye", "अमूल ही चाहिए", ("ek doodh dena", None, MILK), ("{}", keep, "same"),
               ("nahi", "Mother Dairy Toned Milk hata diya. " + OFFER_NANDINI, None), ("हाँ", None, {NANDINI: 1})),
         [("amul hi chahiye", "Amul Taaza Milk khatam hai. Mother Dairy Toned Milk hai, ₹27. Doon?", None)],
         [("maggi hi de do", None, {MAGGI: 1}), ("maggi hi chahiye", None, "same")])


def test_not_this_but_that():
    talk(*both("yeh nahi, nandini de do", "यह नहीं, नंदिनी दे दो", ("ek doodh dena", None, MILK), ("{}", SWAP, {NANDINI: 1}),
               ("yeh nahi, amul de do", "Amul Taaza Milk khatam hai. Kul ₹24, pakka kar doon?", "same")),
         [("do maggi dena", None, {MAGGI: 2}), ("yeh nahi, yippee de do", None, {YIPPEE: 2})],
         [("do maggi dena", None, {MAGGI: 2}), ("yeh nahi, ek yippee de do", None, {YIPPEE: 1}),
          ("yeh nahi, pepsi de do", "Pepsi hum nahi rakhte, par note kar liya. Kul ₹15, pakka kar doon?", "same")],
         [("yeh nahi, nandini de do", None, {NANDINI: 1})])


def test_a_swap_that_was_cut_off_is_not_done_twice():
    async def story(engine):
        s = await engine.open_session(1)
        await turn(engine, s, "ek doodh dena")
        async for _ in engine.handle(s, "koi aur doodh dikhao"):
            break
        t = await turn(engine, s, "koi aur doodh dikhao")
        assert lines(s) == {NANDINI: 1} and t.say.screen == SWAP
        assert [(l["tag"], l["note"]) for l in engine.view(s)["lines"]] == [("substitute", "Amul Taaza Milk ki jagah")]

    run(story, P.Parser(providers=[]))


def test_screen_actions_of_a_swap(pid):
    async def story(engine):
        s = await engine.open_session(1)
        await turn(engine, s, "ek doodh dena")
        t = await turn(engine, s, "doosra doodh de do")
        assert t.actions == ["item_swapped", "bill_updated"]
        assert t.shows[0][1] == {"from_id": pid(MOTHER), "from_name": MOTHER, "to_id": pid(NANDINI), "to_name": NANDINI}

    run(story, P.Parser(providers=[]))


# ---------- what people say around an order ----------

def with_maggi(reply, *sentences):
    return [[("do maggi dena", None, {MAGGI: 2}), (text, reply, "same")] for text in sentences]


def test_that_is_all():
    words = ("bas", "bas itna hi", "ho gaya", "aur kuch nahi", "बस", "बस इतना ही", "हो गया", "और कुछ नहीं", "haan bas itna hi", "bas kar do", "बस कर दो", "that's all")
    talk(*with_maggi(ASK_28, *words), *([(w, "Achha ji, phir milte hain. Namaste!", None)] for w in words))


def test_discount_and_payment():
    fixed, pay = "Daam fixed hain. ", "Payment counter par kar dijiye. "
    less = ("discount milega?", "thoda kam karo", "डिस्काउंट मिलेगा?", "थोड़ा कम करो", "maggi pe discount milega", "koi offer hai")
    upi = ("UPI chalega?", "यूपीआई चलेगा?", "यू पी आई चलेगा", "card chalega kya", "कार्ड चलेगा", "paytm se payment kar doon")
    talk(*with_maggi(fixed + ASK_28, *less), *with_maggi(pay + ASK_28, *upi),
         [("discount milega", fixed + "Aur kuch chahiye?", None)], [("UPI chalega", pay + "Aur kuch chahiye?", None)],
         [("do maggi dena", None, {MAGGI: 2}), ("ek maggi kam karo", None, {MAGGI: 1})],
         [("do maggi dena", None, {MAGGI: 2}), ("can i pay by card", "Please pay at the counter. That's ₹28, shall I confirm?", "same"),
          ("any discount?", "Our prices are fixed. That's ₹28, shall I confirm?", "same")])


def test_say_that_again():
    say = ("kya?", "phir se bolo", "क्या?", "फिर से बोलो")
    talk(*with_maggi(ASK_28, *say),
         *([(w, "Namaste Rohan ji! Hamesha wali Maggi Noodles doon, ya kuch aur?", None), ("haan", None, {MAGGI: 2})] for w in say),
         # the offer is still open after it
         [("do maggi dena", None, {MAGGI: 2}), ("bread hai kya", None, "same"), ("kya?", "Haan, Modern White Bread hai, ₹40. Kitne doon?", "same"),
          ("haan", None, {MAGGI: 2, BREAD: 1})])


def test_wait():
    talk(*with_maggi("Ji, boliye.", "ruko", "रुको", "ek minute", "haan ruko"), [("ruko", "Ji, boliye.", None)])


def test_which_biscuits(pid):
    names = "Parle-G Biscuits, Britannia Good Day Cashew aur Britannia Marie Gold hain. Kaun sa doon?"
    ask = ("kaun sa biscuit hai?", "biscuit dikhao", "कौन सा बिस्किट है?", "बिस्किट दिखाओ")
    talk(*([(w, names, None)] for w in ask), *with_maggi(names, *ask),
         # "haan" is no answer to "which one", and never confirms
         [("do maggi dena", None, {MAGGI: 2}), ("biscuit dikhao", names, "same"), ("haan", "Kaun sa saamaan? Naam bataiye.", "same"),
          ("good day de do", None, {MAGGI: 2, GOOD_DAY: 1})],
         [("doodh dikhao", "Mother Dairy Toned Milk aur Nandini Toned Milk hain. Kaun sa doon?", None)],
         [("maggi dikhao", "Haan, Maggi Noodles hai, ₹14. Kitne doon?", None)],
         [("pepsi dikhao", "Pepsi hum nahi rakhte, par note kar liya. Aur kuch chahiye?", None)])

    async def story(engine):
        s = await engine.open_session(1)
        t = await turn(engine, s, "biscuit dikhao")
        assert t.shows == [("menu_opened", {"category": "biscuit"}),
                           *[("item_focus", {"product_id": pid(n), "state": "found"}) for n in (PARLE, GOOD_DAY, "Britannia Marie Gold")]]

    run(story, P.Parser(providers=[]))


def test_everyday_words_are_not_products():
    still_open = "Bill abhi khula hai, kul ₹28. Kuch badalna hai ya pakka kar doon?"
    words = ("mera", "koi", "mujhe kuch chahiye", "मेरा", "कोई", "मुझे कुछ चाहिए", "mera saamaan de do", "kahani sunao", "sab milake", "stock dikhao")
    talk(*([(w, NOT_CLEAR, None)] for w in words), *with_maggi(still_open, *words),
         [("pepsi de do", "Pepsi hum nahi rakhte, par note kar liya. Aur kuch chahiye?", None)],
         [("पेप्सी दे दो", "Pepsi hum nahi rakhte, par note kar liya. Aur kuch chahiye?", None)],
         [("koi biscuit de do", None, {PARLE: 1})],
         [("meri gold de do", None, {"Britannia Marie Gold 250g": 1})])


@pytest.mark.parametrize("text", [
    "jo har Sunday leta hoon wo de do", "mera usual de do", "pichli baar kya liya tha?", "koi aur doodh dikhao", "mother dairy nahi chahiye",
    "amul hi chahiye", "yeh nahi, nandini de do", "bas itna hi", "discount milega?", "UPI chalega?", "kya?", "ruko", "biscuit dikhao",
    "जो हर संडे लेता हूँ वो दे दो", "पिछली बार क्या लिया था", "दूसरा दूध दे दो", "मदर डेयरी नहीं चाहिए", "अमूल ही चाहिए", "यह नहीं, नंदिनी दे दो"])
def test_none_of_these_asks_a_model(monkeypatch, text):
    monkeypatch.setenv("PARSER_MODE", "auto")
    monkeypatch.setattr(P, "_providers", lambda: pytest.fail("a model was asked"))
    assert asyncio.run(P.Parser().parse(text, [MOTHER])).source == "rules"


@pytest.mark.parametrize("text,items", [
    ("do maggi dena", [("maggi", 2)]), ("ek aur doodh", [("doodh", 1)]), ("aur doodh do", [("doodh", 1)]), ("ek hi maggi do", [("maggi", 1)]),
    ("ek minute, do maggi dena", [("maggi", 2)]), ("hamesha wala doodh dena", [("doodh", 1)]), ("bas do maggi dena", [("maggi", 2)])])
def test_orders_that_look_like_these(text, items):
    t = P.rule_parse(text)
    assert t.intent == "order" and [(i.say, i.qty) for i in t.items] == items


def test_a_model_cannot_use_the_rules_only_intents():
    with pytest.raises(ValueError):
        P.read_reply('{"intent":"done","lang":"hi"}', "x")


# ---------- in a call ----------

def test_yes_to_the_greeting_in_a_call():
    async def story(c, greeting):
        assert greeting.text == "नमस्ते रोहन जी! हमेशा वाली मैगी दूँ, या कुछ और?"
        spoken, _ = await c.say("हाँ")
        assert spoken == "कुल अट्ठाईस रुपये, पक्का कर दूँ?" and lines(c.counter) == {MAGGI: 2} and c.counter.last_order is None
        await c.say("हाँ")
        assert c.counter.last_order["bill"]["total"] == 28

    call(story)


def test_last_time_in_a_call_with_a_bill_open():
    async def story(c, _):
        await c.say("ek bread dena")
        spoken, shown = await c.say("पिछली बार क्या लिया था")
        assert spoken == "पिछली बार अमूल दूध, गुड डे और मैगी लिया था। वही दे दूँ?" and [a for a, _ in shown] == ["caption", "caption"]
        await c.say("haan")
        assert lines(c.counter) == {BREAD: 1, **LAST} and c.counter.last_order is None and AMUL not in lines(c.counter)

    call(story)
