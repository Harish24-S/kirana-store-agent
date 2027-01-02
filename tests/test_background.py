"""The microphone hears the whole shop. In a call she answers only what is meant for her, and a plain "haan" confirms only right
after she asked. Typing is not affected. Through Voqalize's text driver, with the real parser in rules mode."""
import asyncio

import pytest
from loguru import logger
from voice.brain import heard_the_total
from test_brain import Clock, call, silence
from test_engine import MAGGI, lines, run, turn

from agent import parser as P
from voice import brain as B

pytestmark = pytest.mark.usefixtures("db")
BREAD = "Modern White Bread 400g"
IGNORED = ["अरे भाई गाड़ी हटाओ", "मम्मी चलो ना", "दो मिनट रुको", "भैया जल्दी करो", "बारिश होने वाली है", "चाय पी के आते हैं", "तीन नंबर गली में है",
           "आज मैच कौन जीता", "यहाँ साइन कर दो", "हाँ हाँ मैं आ रहा हूँ", "फोन पे कर दिया है", "बिल भेज दो उसको"]
ANSWERED = ["दो मैगी", "पेप्सी मिलेगा", "कोलगेट दे दो", "शैम्पू चाहिए", "चाय पत्ती", "अंडे", "एक और मैगी", "दो कर दो", "कितना हुआ",
            "बिस्किट हटा दो", "नहीं रहने दो", "वही यूज़ुअल दे दो"]
IGNORED_ROMAN = ["are bhai gaadi hatao", "mummy chalo na", "do minute ruko", "bhaiya jaldi karo", "baarish hone wali hai", "chai pee ke aate hain",
                 "teen number gali mein hai", "aaj match kaun jeeta", "yahan sign kar do", "haan haan main aa raha hoon", "phone pe kar diya hai",
                 "bill bhej do usko"]
ANSWERED_ROMAN = ["do maggi", "pepsi milega", "colgate de do", "shampoo chahiye", "chai patti", "ande", "ek aur maggi", "do kar do", "kitna hua",
                  "biscuit hata do", "nahi rehne do", "wahi usual de do"]
MORE_IGNORED = ["कल मिलते हैं", "बेटा इधर आओ", "रास्ता छोड़ो", "मुझे जाने दो", "पापा आ रहे हैं क्या", "दूध वाला आया था", "उसने फोन नहीं उठाया", "दो बजे आना",
                "दाल चावल खा के आया हूँ", "let's go home", "I need to go", "call me later", "ruko", "एक मिनट"]
MORE_ANSWERED = ["एक नैगी", "नैगी", "बासमती चावर", "yeh do de do", "इसका दाम क्या है", "इसके साथ एक दूध", "नमस्ते", "बस", "हो गया", "ठीक है", "नहीं", "कैंसल कर दो",
                 "pichli baar kya liya tha", "koi aur doodh dikhao", "maggi hai kya", "आधा किलो चीनी", "give me two maggi", "how much is it", "kuch aur",
                 "यूपीआई चलेगा", "discount milega", "biscuit dikhao", "नहीं नहीं तीन", "मैगी खत्म हो गई क्या", "do pepsi", "फिर से बोलो", "बच्चों के लिए बिस्किट"]
ASK = "कुल अट्ठाईस रुपये, पक्का कर दूँ?"


@pytest.fixture(autouse=True)
def no_hidden_errors():
    """A turn that crashes is silent too, so silence alone proves nothing."""
    errors = []
    sink = logger.add(lambda m: errors.append(m.record["message"]), level="ERROR")
    yield
    logger.remove(sink)
    assert errors == []


@pytest.mark.parametrize("bill", [True, False])
def test_who_is_it_for(bill):
    async def story(engine):
        s = await engine.open_session(1)
        if bill:
            await turn(engine, s, "do maggi dena")
        before, calls = lines(s), len(s.trace)
        wrong = [(text, want) for texts, want in ((IGNORED + IGNORED_ROMAN + MORE_IGNORED, False), (ANSWERED + ANSWERED_ROMAN + MORE_ANSWERED, True))
                 for text in texts if await engine.meant_for_her(s, text) is not want]
        assert wrong == [] and lines(s) == before
        assert {c["tool"] for c in s.trace[calls:]} == {"search_products"}

    run(story, P.Parser(providers=[]))


def test_what_she_ignores_in_a_call():
    async def story(c, _):
        noisy = []
        await c.say("do maggi dena")
        for text in IGNORED:
            before = len(c.d.ui_commands)
            say, shown = await c.say(text)
            noisy += [name for name, _ in shown]
            assert say == "" and lines(c.counter) == {MAGGI: 2}, text
            assert all(name == "too_noisy" for name, _ in shown) and len(c.d.ui_commands) == before + len(shown), text
        assert len(noisy) == len(IGNORED) // 3  # the page offers the button, nothing else
        assert not c.ended()

    call(story)


def test_what_she_answers_in_a_call():
    async def story(c, _):
        for text in ANSWERED:
            if not c.counter.bill:
                await c.say("do maggi aur ek biscuit dena")
            spoken, shown = await c.say(text)
            assert spoken and shown[0] == ("caption", {"who": "customer", "text": text}) and shown[-1][1].get("who") == "agent", text
            await c.say("cancel kar do")

    call(story)


def test_a_typed_sentence_always_gets_an_answer():
    async def story(engine):
        s = await engine.open_session(1)
        for text in IGNORED:
            assert (await turn(engine, s, text)).say.screen
        await turn(engine, s, "do maggi dena")
        await turn(engine, s, "bas")
        assert (await turn(engine, s, "theek hai")).actions == ["order_confirmed"]

    run(story, P.Parser(providers=[]))


# ---------- cut off by chatter ----------

def test_chatter_that_cuts_her_off():
    async def story(c, _):
        await c.d.barge_in("do maggi dena", wait_for_complete=True, heard_prefix="कुल")
        await asyncio.sleep(0.05)
        spoken, shown = await c.say("मम्मी चलो ना")
        assert spoken == ASK and [p["who"] for a, p in shown] == ["agent"]
        assert await c.say("मम्मी चलो ना") == ("", [])  # this time it did not cut her off
        await c.say("confirm kar do")
        assert c.counter.last_order["bill"]["total"] == 28

    call(story)


@pytest.mark.parametrize("stop", ["ruko", "रुको रुको", "एक मिनट"])
def test_stopping_her(stop):
    """She stops, says only "ji, boliye" and lets them talk. The bill and her question stay."""
    async def story(c, _):
        await c.d.barge_in("do maggi dena", wait_for_complete=True, heard_prefix="कुल")
        await asyncio.sleep(0.05)
        spoken, shown = await c.say(stop)
        assert spoken == "जी, बोलिए।" and [p["who"] for a, p in shown] == ["customer", "agent"]
        assert await c.say(stop) == ("", [])  # she was not talking: it may be for somebody else
        assert (await c.say("teen kar do"))[0].startswith("मैगी अब तीन हैं") and lines(c.counter) == {MAGGI: 3}

    call(story)


def test_chatter_right_after_an_order_does_not_lose_it():
    async def story(c, _):
        real, gate = c.engine.parser.parse, asyncio.Event()

        async def slow(*a):
            await gate.wait()
            return await real(*a)

        c.engine.parser.parse = slow
        before = len(c.d.ui_commands)
        await c.d.barge_in("do maggi dena", wait_for_speech=False, speak_delay=0.1)
        gate.set()
        assert (await c.say("अरे भाई गाड़ी हटाओ"))[0] == ASK and lines(c.counter) == {MAGGI: 2}
        assert [p["text"] for a, p in c.shown(before) if a == "caption" and p["who"] == "customer"] == ["do maggi dena"]

    call(story)


def test_two_ignored_sentences_without_a_bill():
    async def story(c, _):
        said = [(await c.say(text))[0] for text in IGNORED[:5]]
        assert said == ["", "बताइए, क्या चाहिए?", "", "", ""]
        await c.say("haan")  # she asked something else since the greeting, so this is not the usual Maggi
        assert c.counter.bill is None
        assert [(await c.say(text))[0] for text in IGNORED[:2]] == ["", "बताइए, क्या चाहिए?"]  # after an answer it counts from the start

    call(story)


def test_chatter_keeps_the_call_open_and_an_offer_too(monkeypatch):
    clock = Clock(monkeypatch)

    async def story(c, _):
        await c.say("do maggi dena")
        await c.say("bread hai kya")
        for text in IGNORED[:3]:
            clock.now += 30
            assert (await c.say(text))[0] == ""
        assert not c.ended() and await silence(c, clock, 20) != [] and not c.ended()
        await c.say("haan")
        assert lines(c.counter) == {MAGGI: 2, BREAD: 1}

    call(story)


# ---------- the line for a slow turn ----------

def test_the_late_line_is_hers_and_never_for_chatter(monkeypatch):
    monkeypatch.setattr(B, "LATE_MS", 150)

    async def story(c, _):
        assert [r.config.late.enabled for r in c.d.requests if r.config.late] == [False]  # Voqalize's own would also cover silence
        assert (await c.say("मम्मी चलो ना", quiet_for=0.5))[0] == ""
        real = c.engine.parser.parse

        async def slow(*a):
            await asyncio.sleep(0.4)
            return await real(*a)

        c.engine.parser.parse = slow
        turn = await c.d.user_says("do maggi dena", quiet_for=0.6)
        assert [u.text for u in turn.units] == ["बस एक मिनट, देख रही हूँ।", ASK] and lines(c.counter) == {MAGGI: 2}

    call(story)


# ---------- a spoken yes ----------

@pytest.mark.parametrize("yes", ["haan", "ठीक है ठीक है", "हाँ कर दो"])
def test_yes_counts_only_right_after_the_question(monkeypatch, yes):
    clock = Clock(monkeypatch)

    async def story(c, _):
        await c.say("do maggi dena")
        await asyncio.sleep(0.05)  # until the brain knows that it was heard
        clock.now += 8
        assert (await c.say(yes))[0] == ASK and c.counter.bill  # too late: she asks again
        await asyncio.sleep(0.05)
        clock.now += 7
        assert "पक्का हो गया" in (await c.say(yes))[0] and c.counter.bill is None

    call(story)


def test_yes_to_a_question_that_was_not_heard():
    async def story(c, _):
        await c.d.barge_in("do maggi dena", wait_for_complete=True, heard_prefix="कुल")
        await asyncio.sleep(0.05)
        assert (await c.say("theek hai"))[0] == ASK and c.counter.bill
        await c.say("theek hai")
        assert c.counter.bill is None

    call(story)


@pytest.mark.parametrize("heard,confirmed", [("कुल अट्ठाईस", False), ("कुल अट्ठाईस रुपये,", True), ("कुल अट्ठाईस रुपये, पक्का", True)])
def test_yes_over_the_end_of_her_question(heard, confirmed):
    """Customers say "haan" as soon as they hear the price, before "pakka kar doon?" is out."""
    async def story(c, _):
        await c.d.barge_in("do maggi dena", wait_for_complete=True, heard_prefix=heard)
        await asyncio.sleep(0.05)
        reply = (await c.say("haan"))[0]
        assert (c.counter.bill is None) == confirmed and (reply == ASK) != confirmed

    call(story)


def test_heard_the_total():
    english = "That's eighty-five rupees, shall I confirm?"
    assert heard_the_total("That's eighty-five rupees,", english) and not heard_the_total("That's eighty", english)
    no_price = "Shall I try again?"
    assert heard_the_total(no_price, no_price) and not heard_the_total("Shall I", no_price)


def test_yes_after_another_reply():
    async def story(c, _):
        await c.say("do maggi dena")
        assert "जल्दी आ रही है" in (await c.say("aaj kitni bikri hui"))[0]  # not "shall I confirm?"
        assert (await c.say("theek hai"))[0] == ASK and c.counter.bill

    call(story)


@pytest.mark.parametrize("text", ["confirm kar do", "pakka kar do", "पक्का कर दो", "कन्फर्म कर दो", "haan, confirm kar do"])
def test_these_always_confirm(monkeypatch, text):
    clock = Clock(monkeypatch)

    async def story(c, _):
        await c.say("do maggi dena")
        clock.now += 50
        assert "पक्का हो गया" in (await c.say(text))[0] and c.counter.bill is None

    call(story)


# ---------- too noisy, and typing during a call ----------

def test_too_noisy_after_three_ignored_sentences(monkeypatch):
    clock = Clock(monkeypatch)

    async def story(c, _):
        await c.say("do maggi dena")
        for text in IGNORED[:2]:
            await c.say(text)
        clock.now += 61  # the first two are too long ago
        for text in IGNORED[2:4]:
            await c.say(text)
        assert "too_noisy" not in c.names()
        await c.say(IGNORED[4])
        assert c.names().count("too_noisy") == 1 and lines(c.counter) == {MAGGI: 2}

    call(story)


def test_too_noisy_after_two_cuts(monkeypatch):
    clock = Clock(monkeypatch)

    async def story(c, _):
        for nth in (0, 1):
            assert c.names().count("too_noisy") == 0
            await c.d.barge_in(("do maggi dena", "teen kar do")[nth], wait_for_complete=True, heard_prefix="कुल" if nth == 0 else "मैगी")
            await asyncio.sleep(0.05)
            clock.now += 4
            assert (await c.d.user_idle(level=1, idle_ms=4000)).text  # no sentence came, so it was noise
        assert c.names().count("too_noisy") == 1

    call(story)


def test_ruko_is_not_noise():
    async def story(c, _):
        for _ in range(3):
            await c.d.barge_in("kitna hua", wait_for_complete=True, heard_prefix="क")
            await asyncio.sleep(0.05)
            assert (await c.say("ruko"))[0]
        assert "too_noisy" not in c.names()

    call(story)


def test_what_is_typed_in_a_call_is_always_answered(monkeypatch):
    clock = Clock(monkeypatch)

    async def story(c, _):
        async def type_in(text):
            await c.d.send_ui_event("typed", {"text": text})
            await asyncio.sleep(0.05)
            return (await c.say(text))[0]

        assert await c.say("ruko") == ("", []) and await type_in("ruko")
        await c.say("do maggi dena")
        clock.now += 60
        assert await c.say("मम्मी चलो ना") == ("", [])  # the sign counts for one sentence only
        assert "पक्का हो गया" in await type_in("haan")  # nobody types a yes by accident

    call(story)
