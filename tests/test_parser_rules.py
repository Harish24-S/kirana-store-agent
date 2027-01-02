"""The parser without a network: step A and C rules, and step B with fake models.

How measures map to packs (agent/parser.py and engine.packs): the parser keeps what was said (0.5 kg, 1 dozen); the
engine rounds up to whole packs of the chosen product. See test_packs below.
"""
import asyncio
import json
from types import SimpleNamespace

import httpx
import openai
import pytest

from agent import llm_budget
from agent import parser as P
from agent.engine import packs
from agent.phrases import N

BILL = ["Maggi 2-Minute Noodles 70g", "Mother Dairy Toned Milk 500ml", "Britannia Good Day Cashew 75g"]
DEMO = "Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha"


def item(say, qty=1, unit=None, action="add", ref=None):
    return {"say": say, "qty": qty, "unit": unit, "action": action, "ref": ref}


ORDERS = [  # sentence, items (no bill open)
    (DEMO, [item("maggi", 2), item("doodh"), item("biscuit", ref="last_time")]),
    ("भैया, दो मैगी, एक दूध, और वो वाला बिस्किट जो पिछली बार लिया था", [item("maggi", 2), item("doodh"), item("biscuit", ref="last_time")]),
    ("do maggi kar do", [item("maggi", 2)]),
    ("दो मैगी", [item("maggi", 2)]),
    ("दो मैगी और एक दूध दे दो", [item("maggi", 2), item("doodh")]),
    ("do maggi ek doodh", [item("maggi", 2), item("doodh")]),
    ("ek darjan ande", [item("ande", 1, "dozen")]),
    ("एक दर्जन अण्डे", [item("ande", 1, "dozen")]),
    ("do ande de do", [item("ande", 2)]),
    ("aadha kilo cheeni", [item("cheeni", 0.5, "kg")]),
    ("भैया आधा किलो चीनी देना", [item("cheeni", 0.5, "kg")]),
    ("2kg cheeni aur 1.5 kg chawal", [item("cheeni", 2, "kg"), item("chawal", 1.5, "kg")]),
    ("dedh kilo dal", [item("dal", 1.5, "kg")]),
    ("do sau gram chai patti", [item("chai patti", 200, "g")]),
    ("पाँच सौ ग्राम दाल", [item("dal", 500, "g")]),
    ("२ मैगी", [item("maggi", 2)]),
    ("parle g 2, bread", [item("parle g", 2), item("bread")]),
    ("Maggi do", [item("maggi")]),  # "give Maggi"
    ("2 pav", [item("pav", 2)]),  # bread, not a quarter
    ("पनीर दे दो", [item("paneer")]),
    ("hamesha wala doodh dena", [item("doodh", ref="usual")]),
    ("usual de do", [item("", ref="usual")]),
    ("पिछली बार वाला बिस्किट", [item("biscuit", ref="last_time")]),
    ("I want two Maggi and a bread", [item("maggi", 2), item("bread")]),
    ("can you give me two milk packets", [item("milk", 2)]),
]

CHANGES = [  # sentence, items (BILL is open)
    ("biscuit hata do", [item("biscuit", 0, action="remove")]),
    ("बिस्किट हटा दो", [item("biscuit", 0, action="remove")]),
    ("ek maggi hata do", [item("maggi", 1, action="remove")]),
    ("biscuit aur doodh hata do", [item("biscuit", 0, action="remove"), item("doodh", 0, action="remove")]),
    ("doodh do kar do", [item("doodh", 2, action="set")]),
    ("दूध दो कर दो", [item("doodh", 2, action="set")]),
    ("do maggi kar do", [item("maggi", 2, action="set")]),
    ("haan do kar do", [item("", 2, action="set")]),  # "yes, make it two": the last item
    ("haan, ek aur doodh", [item("doodh")]),
    ("हाँ, एक और दूध", [item("doodh")]),
    ("doodh ek aur", [item("doodh")]),
    ("biscuit hata do, ek bread dena", [item("biscuit", 0, action="remove"), item("bread")]),
    ("remove the biscuit", [item("biscuit", 0, action="remove")]),
    ("make Maggi 3", [item("maggi", 3, action="set")]),
]


@pytest.mark.parametrize("text,items", ORDERS)
def test_orders(text, items):
    t = P.rule_parse(text)
    assert [i.model_dump() for i in t.items] == items
    assert t.intent == "order"


@pytest.mark.parametrize("text,items", CHANGES)
def test_changes_to_an_open_bill(text, items):
    t = P.rule_parse(text, BILL)
    assert [i.model_dump() for i in t.items] == items
    assert t.intent == "change"


@pytest.mark.parametrize("text", ["haan", "ha", "ok", "theek hai", "confirm", "kar do", "chalega", "pakka", "yes", "done",
                                  "हाँ", "हां", "ठीक है", "कर दो", "चलेगा", "पक्का", "haan bhaiya, kar do", "haan, confirm kar do",
                                  "हाँ जी कर दो", "bas ji theek hai", "didi, haan kar do", "हाँ दीदी, कर दो", "theek hai behenji", "बहनजी हाँ"])
def test_pure_confirm(text):
    assert P.quick_parse(text).intent == "confirm"


@pytest.mark.parametrize("text", ["cancel", "cancel kar do", "rehne do bhaiya", "nahi chahiye", "रहने दो", "रद्द कर दो", "sab hata do"])
def test_pure_cancel(text):
    assert P.quick_parse(text).intent == "cancel"


@pytest.mark.parametrize("text", ["do maggi kar do", "haan, ek aur doodh", "haan do kar do", "दो मैगी कर दो", "हाँ, एक और दूध",
                                  "biscuit hata do", "ok, 2 bread"])
def test_not_a_confirm(text):
    assert P.quick_parse(text) is None


@pytest.mark.parametrize("text", ["nahi", "confirm mat karo", "haan mat karo", "नहीं", "bhaiya ji"])
def test_a_no_or_filler_never_confirms_or_cancels(text):
    assert P.quick_parse(text).intent == "other"


@pytest.mark.parametrize("text", ["didi do maggi dena", "दीदी दो मैगी देना", "behenji, do maggi dena", "बहनजी, दो मैगी देना"])
def test_didi_is_filler_like_bhaiya(text):
    turn = P.rule_parse(text)
    assert [(i.say, i.qty, i.action) for i in turn.items] == [("maggi", 2, "add")] and turn.lang == "hi"


@pytest.mark.parametrize("text,topic", [
    ("aaj ki bikri kitni hui", "sales"), ("आज की बिक्री कितनी हुई", "sales"), ("stock mein kya kam hai", "low_stock"),
    ("supplier ko kya mangwana hai", "reorders"), ("aaj kaun aane wala hai", "due_today"), ("kya kya nahi mila logon ko", "missed"),
])
def test_store_topics(text, topic):
    t = P.rule_parse(text)
    assert (t.intent, t.store_topic) == ("store", topic)


OWNER = [  # (Roman, Devanagari, topic): the questions of the owner
    ("aaj kitna bika?", "आज कितना बिका?", "sales"), ("aaj kitni bikri hui", "आज कितनी बिक्री हुई", "sales"), ("aaj kitne bill bane", "आज कितने बिल बने", "sales"),
    ("kya khatam ho raha hai?", "क्या खत्म हो रहा है?", "low_stock"), ("stock mein kya kam hai", "स्टॉक में क्या कम है", "low_stock"),
    ("Gupta ji ka order dikhao", "गुप्ता जी का ऑर्डर दिखाओ", "reorders"), ("supplier ka message dikha do", "सप्लायर का मैसेज दिखा दो", "reorders"),
    ("aaj kaun aane wala hai?", "आज कौन आने वाला है?", "due_today"), ("aaj kaun kaun aayega", "आज कौन कौन आएगा", "due_today"),
    ("kya nahi bech paye?", "क्या नहीं बेच पाए?", "missed"), ("log kya maang rahe hain?", "लोग क्या माँग रहे हैं?", "requests"),
]


@pytest.mark.parametrize("roman,hindi,topic", OWNER)
def test_the_owner_asks_in_both_scripts(roman, hindi, topic):
    for text in (roman, hindi):
        t = P.quick_parse(text)  # never a model
        assert t and (t.intent, t.store_topic, t.lang) == ("store", topic, "hi"), text


@pytest.mark.parametrize("text,topic", [("how much did we sell today?", "sales"), ("what is running out", "low_stock"), ("who is coming today", "due_today"),
                                        ("what are customers asking for", "requests"), ("what did we miss, lost sales?", "missed")])
def test_the_owner_asks_in_english(text, topic):
    t = P.quick_parse(text)
    assert (t.intent, t.store_topic, t.lang) == ("store", topic, "en")


@pytest.mark.parametrize("text", ["do maggi de do", "दो मैगी दे दो", "maggi nahi mila", "मैगी नहीं मिला", "kuch kam karoge", "कुछ कम करोगे", "maggi khatam hai kya",
                                  "मैगी खत्म है क्या", "mera order kya hai", "kitna hua", "कितना हुआ", "do maggi aur aaj kitna bika"])
def test_a_customer_is_not_the_owner(text):
    t = P.quick_parse(text)
    assert t is None or t.intent != "store"


@pytest.mark.parametrize("text,intent", [("namaste bhaiya", "greeting"), ("नमस्ते", "greeting"), ("doodh kitne ka hai", "ask"),
                                         ("kal mausam bahut accha tha yaar", "other"), ("", "other")])
def test_greeting_and_other(text, intent):
    assert P.rule_parse(text).intent == intent


@pytest.mark.parametrize("text,lang", [
    ("two Maggi and one milk please", "en"), ("how much did we sell today", "en"), ("remove the biscuit", "en"),
    ("2 Maggi, ek milk", "hi"), ("mujhe two bread dena", "hi"), ("Maggi", "hi"), ("दो मैगी please", "hi"),
])
def test_language(text, lang):
    assert P.rule_parse(text).lang == lang


def test_say_is_always_roman():
    assert P.Item(say="मैगी").say == "maggi"
    assert P.romanise("शिमला") == "shimalaa"  # a word we have no spelling for
    assert P.spoken_word("paneer", "") == "पनीर"
    assert P.spoken_word("shimalaa", "एक शिमला देना") == "शिमला"  # what the customer said


@pytest.mark.parametrize("qty,unit,name,expected", [
    (0.5, "kg", "Sugar Loose 1kg", (1, N(1, "kg"))),  # half a kilo: one whole pack, and the customer is told
    (1, "kg", "Sugar Loose 1kg", (1, None)),
    (1.5, "kg", "Sugar Loose 1kg", (2, N(1, "kg"))),
    (5, "kg", "Aashirvaad Whole Wheat Atta 5kg", (1, None)),
    (200, "g", "Tata Tea Premium 250g", (1, N(250, "g"))),
    (1, "l", "Amul Taaza Milk 500ml", (2, None)),
    (1, "dozen", "Farm Eggs (6 pcs)", (2, None)),
    (0.5, "dozen", "Farm Eggs (6 pcs)", (1, None)),
    (1, "dozen", "Farm Eggs Tray (30 pcs)", (1, N(30, "pcs"))),
    (1, "dozen", "Maggi 2-Minute Noodles 70g", (12, None)),
    (2, None, "Farm Eggs (6 pcs)", (1, N(6, "pcs"))),  # two eggs
    (2, "pack", "Farm Eggs (6 pcs)", (2, None)),
    (0.5, None, "Maggi 2-Minute Noodles 70g", (1, None)),
])
def test_packs(qty, unit, name, expected):
    assert packs(qty, unit, name) == expected


# ---------- step B with fake models ----------

GOOD = json.dumps({"intent": "order", "lang": "hi", "items": [{"say": "maggi", "qty": 2, "action": "add"}]})


def http_error(cls, status, headers={}):
    r = httpx.Response(status, headers=headers, request=httpx.Request("POST", "http://test"))
    return cls("error", response=r, body=None)


class FakeModel:
    """One provider. Each answer is a string, an exception or a number of seconds to hang."""

    def __init__(self, name, *answers):
        self.name, self.answers, self.requests = name, list(answers), []
        self.chat = SimpleNamespace(completions=self)

    async def create(self, **kw):
        self.requests.append(kw)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        if isinstance(a, (int, float)):
            await asyncio.sleep(a)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=a))],
                               usage=SimpleNamespace(prompt_tokens=400, completion_tokens=30))


@pytest.fixture
def auto(monkeypatch):
    monkeypatch.setenv("PARSER_MODE", "auto")


def make(*models):
    return P.Parser([{"model": m.name, "client": m} for m in models])


def parse(parser, text="do maggi dena", bill=()):
    return asyncio.run(parser.parse(text, bill))


def test_rules_mode_never_calls_a_model():
    m = FakeModel("a", GOOD)
    assert parse(make(m)).source == "rules" and not m.requests


def test_one_call_then_the_cache(auto):
    m = FakeModel("a", "<think>two maggi</think>```json\n" + GOOD + "\n```", GOOD)
    p = make(m)
    first, again = parse(p), parse(p, "Do  MAGGI, dena!")
    assert first.source == "llm" and first.turn.items[0].qty == 2 and first.tokens == {"prompt": 400, "completion": 30}
    assert again.source == "cache" and again.turn == first.turn and len(m.requests) == 1
    assert parse(p, bill=["Maggi"]).source == "llm"  # another open bill is another question
    assert llm_budget.used("a") == 2


def test_cache_keeps_decimals_apart():
    assert P.Parser.cache_key("1.5 kg cheeni", []) != P.Parser.cache_key("15 kg cheeni", [])


@pytest.mark.parametrize("bad", ["not json", '{"intent": "buy"}', '{"intent": "order", "items": [{"say": "maggi", "qty": -1}]}',
                                 http_error(openai.InternalServerError, 503), http_error(openai.BadRequestError, 400)])
def test_a_bad_answer_goes_to_the_next_model(auto, bad):
    a, b = FakeModel("a", bad), FakeModel("b", GOOD)
    r = parse(make(a, b))
    assert (r.source, r.model) == ("llm", "b") and len(a.requests) == 1


def test_a_slow_model_is_dropped(auto, monkeypatch):
    monkeypatch.setattr(P, "MODEL_TIMEOUT", 0.05)
    r = parse(make(FakeModel("a", 5), FakeModel("b", GOOD)))
    assert r.model == "b" and r.ms < 2000


def test_total_time_is_limited(auto, monkeypatch):
    monkeypatch.setattr(P, "MODEL_TIMEOUT", 0.2)
    monkeypatch.setattr(P, "TOTAL_TIMEOUT", 0.5)
    models = [FakeModel(n, 5) for n in "abcdef"]
    r = parse(make(*models), DEMO)
    assert r.source == "fallback" and len(r.turn.items) == 3 and r.ms < 1500
    assert sum(len(m.requests) for m in models) < 4


@pytest.mark.parametrize("header,wait", [({"retry-after": "7"}, 60), ({"retry-after": "300"}, 300), ({}, 60)])
def test_429_skips_the_model_for_a_while(auto, header, wait):
    a, b = FakeModel("a", http_error(openai.RateLimitError, 429, header), GOOD), FakeModel("b", GOOD, GOOD)
    p = make(a, b)
    assert parse(p, "ek maggi dena").model == "b"
    assert parse(p, "do maggi dena").model == "b" and len(a.requests) == 1  # not asked again
    assert p._skip_until["a"] - P.time.monotonic() == pytest.approx(wait, abs=2)
    p._skip_until["a"] = P.time.monotonic() - 1  # the wait is over
    assert parse(p, "teen maggi dena").model == "a"


def test_daily_cap_makes_a_model_unavailable(auto, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CAP", "2")
    llm_budget.record("a")
    llm_budget.record("a")
    a, b = FakeModel("a", GOOD), FakeModel("b", GOOD)
    assert parse(make(a, b)).model == "b" and not a.requests
    assert llm_budget.left("a") == 0 and llm_budget.left("b") == 1


def test_budget_forgets_after_24_hours():
    now = P.time.time()
    llm_budget.usage_path().write_text(json.dumps({"a": [now - 25 * 3600, now - 23 * 3600]}))
    assert llm_budget.used("a") == 1
    llm_budget.record("a")
    assert llm_budget.used("a") == 2 and len(json.loads(llm_budget.usage_path().read_text())["a"]) == 2


@pytest.mark.parametrize("reply,text,expected", [
    ({"intent": "confirm", "items": [{"say": "doodh"}]}, "haan, ek aur doodh", ("change", 1)),  # never confirm past an item
    ({"intent": "change", "items": [{"say": "biscuit", "qty": 1, "action": "remove"}]}, "biscuit hata do", ("change", 0)),
    ({"intent": "change", "items": [{"say": "maggi", "qty": 1, "action": "remove"}]}, "ek maggi hata do", ("change", 1)),
    ({"intent": "order", "items": [{"say": "ande", "qty": 12, "unit": "dozen"}]}, "ek darjan ande dena", ("order", 1)),
    ({"intent": "order", "items": [{"say": "ande", "qty": 12, "unit": "dozen"}]}, "barah darjan ande dena", ("order", 12)),
    ({"intent": "order", "items": []}, "kuch dena", ("other", None)),
    ({"intent": "order", "lang": "en", "items": [{"say": "दूध", "qty": 2.0, "unit": None, "ref": None}]}, "दो दूध", ("order", 2)),
])
def test_model_answers_are_checked(reply, text, expected):
    t = P.read_reply(json.dumps(reply), text)
    assert (t.intent, t.items[0].qty if t.items else None) == expected
    assert t.lang == "hi"


def test_a_removal_the_model_missed_is_added():
    """What gpt-oss-20b really answered in the live check."""
    reply = json.dumps({"intent": "change", "lang": "hi", "items": [{"say": "maggi", "qty": 1}]})
    t = P.read_reply(reply, "बिस्किट रहने दो और एक मैगी और दे दो", BILL)
    assert [(i.say, i.qty, i.action) for i in t.items] == [("biscuit", 0, "remove"), ("maggi", 1, "add")]
    t = P.read_reply(reply, "ek maggi aur dena", BILL)
    assert [(i.say, i.action) for i in t.items] == [("maggi", "add")]
