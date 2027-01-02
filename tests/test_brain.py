"""The voice brain over Voqalize's own text driver: real wire format, real MCP servers, temp DB, no model, no microphone."""
import asyncio
import os
import subprocess
import sys
import time
from contextlib import asynccontextmanager

import pytest
from test_engine import AMUL, DEMO, GOOD_DAY, MAGGI, MOTHER, FakeParser, drafts, lines, one, purchases, stock
from voqalize.conformance.driver import VoqalizeDriver
from voqalize.conformance.host import brain_server
from voqalize.conformance.wire_voqalize import DirectConnection
from voqalize.sdk.wire.frames import EndFrame

from agent.engine import StoreEngine
from voice import brain as B

pytestmark = pytest.mark.usefixtures("db")
DEMO_HI = "दीदी, दो मैगी, एक दूध, और वो वाला बिस्किट जो पिछली बार लिया था"
DEMO_REPLY = "अमूल दूध खत्म है, मदर डेयरी दूध डाल दिया। कुल पचासी रुपये, पक्का कर दूँ?"


class Call:
    """One call, as Voqalize sees it."""

    def __init__(self, engine, url, brains, name):
        self.engine, self.brains = engine, brains
        self.d = VoqalizeDriver(DirectConnection(url, name, token=None), session_id=name, quiet_for=0.1)

    @property
    def counter(self):
        return self.brains[-1].counter

    async def say(self, text, **kw):
        """One turn: (what was spoken, [(action, payload)] without tool_called)."""
        before = len(self.d.ui_commands)
        turn = await self.d.user_says(text, **kw)
        return turn.text, self.shown(before)

    def shown(self, since=0):
        return [(c["command"], c["payload"]) for c in self.d.ui_commands[since:] if c["command"] != "tool_called"]

    def names(self, since=0):
        return [a for a, _ in self.shown(since)]

    async def until(self, action, since=0):
        assert await self.d._wait_for(lambda: action in self.names(since)), self.names(since)

    def voices(self):
        return [(r.config.tts.voice, r.config.tts.language) for r in self.d.requests if r.config.tts]

    def tuned(self, since=0):
        """[(idle ms, patience)] asked for, None = left alone."""
        return [(r.config.idle and r.config.idle.timeout_ms, r.config.stt and r.config.stt.patience) for r in self.d.requests[since:]]

    def ended(self):
        return any(isinstance(r.frame, EndFrame) for r in self.d.log)


def call(story, init=None, prepare=None):
    """Runs story(call, greeting) on a fresh engine and a fresh call."""
    async def go():
        async with StoreEngine(FakeParser()) as engine, server(engine) as dial:
            if prepare:
                await prepare(engine)
            async with dial("s1", init) as (c, greeting):
                return await story(c, greeting)

    return asyncio.run(go())


@asynccontextmanager
async def server(engine):
    brains = []

    def make_brain():
        brains.append(B.KiranaBrain(engine))
        return brains[-1]

    async with brain_server(make_brain, allow_unverified=True) as srv:
        @asynccontextmanager
        async def dial(name, init=None):
            c = Call(engine, srv.url, brains, name)
            await c.d.open()
            try:
                yield c, await c.d.start_session(init=init)
            finally:
                await c.d.aclose()

        yield dial


# ---------- the greeting ----------

@pytest.mark.parametrize("init,voice,screen,lang", [
    ({"customer_id": 1}, "नमस्ते रोहन जी! हमेशा वाली मैगी दूँ, या कुछ और?", "Namaste Rohan ji! Hamesha wali Maggi Noodles doon, ya kuch aur?", "hi"),
    (None, "नमस्ते रोहन जी! हमेशा वाली मैगी दूँ, या कुछ और?", "Namaste Rohan ji! Hamesha wali Maggi Noodles doon, ya kuch aur?", "hi"),  # the Playground sends nothing
    ({"customer_id": 999}, "नमस्ते जी, आज क्या दे दूँ?", "Namaste ji, aaj kya de doon?", "hi"),
    ({"customer_id": "x"}, "नमस्ते जी, आज क्या दे दूँ?", "Namaste ji, aaj kya de doon?", "hi"),
    ({"customer_id": 2, "lang": "en"}, "Hello Priya, what can I get you today?", "Hello Priya, what can I get you today?", "en"),
])
def test_greeting(init, voice, screen, lang):
    async def story(c, greeting):
        assert greeting.text == voice and c.shown() == [("caption", {"who": "agent", "text": screen})]
        assert c.voices() == [("aurivox-1/ananya", lang)]
        (first,) = c.d.requests
        assert list(first.config.stt.languages) == ["hi", "en"] and first.config.idle.timeout_ms == 8000
        assert (first.config.stt.patience, first.config.ack.enabled, first.config.late.enabled) == (5, False, False)

    call(story, init)


@pytest.mark.parametrize("init,lang", [(None, "hi"), ({"customer_id": 2, "lang": "en"}, "en")])
def test_stt_model_audira_hears_only_the_language_of_the_call(monkeypatch, init, lang):
    monkeypatch.setenv("STT_MODEL", "audira")

    async def story(c, greeting):
        (first,) = c.d.requests
        assert (first.config.stt.model, list(first.config.stt.languages)) == ("audira", [lang])

    call(story, init)


def test_voice_id_from_env_and_a_wrong_one(monkeypatch):
    monkeypatch.setenv("VOICE_ID", "aurivox-1/other")

    async def story(c, greeting):
        assert greeting.text and c.voices() == [("aurivox-1/other", "hi")]

    call(story)

    async def refused():
        async with StoreEngine(FakeParser()) as engine, server(engine) as dial:
            async with dial("s1") as (c, _):
                pass
            c = Call(engine, c.d._conn.url.split("?")[0], [], "s2")
            await c.d.open()
            c.d.reject["configure"] = "no such voice"
            greeting = await c.d.start_session()
            assert greeting.text and c.voices() == [("aurivox-1/other", "hi"), ("aurivox-1/ananya", "hi")] and not c.ended()
            await c.d.aclose()

    asyncio.run(refused())


# ---------- the demo ----------

@pytest.mark.parametrize("words,yes", [(DEMO, "haan, kar do"), (DEMO_HI, "हाँ दीदी, कर दो")])
def test_demo_in_both_scripts(words, yes, pid):
    async def story(c, _):
        spoken, shown = await c.say(words, language="en")  # the tag is often wrong: the words decide
        assert spoken == DEMO_REPLY
        assert [a for a, _ in shown] == ["caption", "item_focus", "item_swapped", "item_focus", "bill_updated", "caption"]
        assert shown[0][1] == {"who": "customer", "text": words}
        assert shown[-1][1]["who"] == "agent" and "₹85" in shown[-1][1]["text"]
        assert shown[2][1] == {"from_id": pid(AMUL), "from_name": AMUL, "to_id": pid(MOTHER), "to_name": MOTHER}
        bill = shown[-2][1]["bill"]
        assert bill["total"] == 85 and [(l["name"], l["qty"], l["tag"]) for l in bill["lines"]] == [
            (MAGGI, 2, "usual"), (MOTHER, 1, "substitute"), (GOOD_DAY, 1, "last_time")]
        assert {"server", "tool", "ms", "ok"} == set(next(x["payload"] for x in c.d.ui_commands if x["command"] == "tool_called"))

        # Every MCP call and the parse are in Voqalize's call record
        steps = [(s.kind, s.name) for s in c.d.steps]
        assert steps[0] == ("parser", "fake") and ("mcp", "billing.create_draft_bill") in steps
        assert steps.count(("mcp", "inventory.search_products")) == 3

        spoken, shown = await c.say(yes)
        assert [a for a, _ in shown] == ["caption", "order_confirmed", "caption"] and "पचासी रुपये" in spoken
        assert {r["supplier"] for r in shown[1][1]["reorders"]} == {"Gupta Distributors", "Sharma Dairy"}
        return bill["bill_id"]

    bill_id = call(story, {"customer_id": 1})
    assert stock(MAGGI) == 3 and purchases(bill_id) == 3


# ---------- interruptions ----------

def test_confirm_interrupted_still_reaches_the_page():
    async def story(c, _):
        await c.say(DEMO)
        bill_id, real, go = c.counter.bill["bill_id"], c.engine.call, asyncio.Event()

        async def slow(server, tool, args):
            if tool == "deduct_stock":
                await go.wait()
            return await real(server, tool, args)

        c.engine.call = slow
        before = len(c.d.ui_commands)
        cut = await c.d.barge_in("haan kar do", speak_delay=0.1, wait_for_speech=False)
        assert not cut.units and "order_confirmed" not in c.names(before)
        go.set()
        await c.until("order_confirmed", before)
        spoken, _ = await c.say("haan")
        assert "पक्का हो चुका" in spoken and c.counter.bill is None
        assert c.names(before).count("order_confirmed") == 1
        return bill_id

    bill_id = call(story)
    assert stock(MAGGI) == 3 and purchases(bill_id) == 3
    assert one("SELECT COUNT(DISTINCT bill_id) FROM purchases WHERE customer_id = 1") == 5  # his 4 old visits and this one


@pytest.mark.parametrize("heard,maggi", [("कुल", 2), (None, 4)])
def test_the_same_order_again_counts_twice_only_if_the_reply_was_heard(heard, maggi):
    """The whole reply was sent, then the customer talked over the audio (heard = the part that played)."""
    async def story(c, _):
        if heard:
            await c.d.barge_in("do maggi dena", wait_for_complete=True, heard_prefix=heard)
        else:
            await c.say("do maggi dena")
        await c.say("do maggi dena")
        assert lines(c.counter) == {MAGGI: maggi}

    call(story)
    assert drafts() == 1


# ---------- taps on the page ----------

def test_taps_change_the_bill_without_speech(pid):
    async def story(c, _):
        await c.say(DEMO)
        bill_id, turns = c.counter.bill["bill_id"], len(c.d.turns)

        async def tap(event, **payload):
            before = len(c.d.ui_commands)
            await c.d.send_ui_event(event, {"bill_id": bill_id, **payload})
            await c.until("bill_updated", before)
            await asyncio.sleep(0.05)
            return c.shown(before)

        shown = await tap("qty_set", product_id=pid(MAGGI), qty=3)
        assert [a for a, _ in shown] == ["bill_updated"] and shown[0][1]["bill"]["total"] == 99
        shown = await tap("qty_set", product_id=pid(MAGGI), qty=9)  # only 5 left: shown, not spoken
        assert [a for a, _ in shown] == ["bill_updated", "caption"] and "sirf 5" in shown[1][1]["text"]
        await tap("item_removed", product_id=pid(MAGGI))
        assert lines(c.counter) == {MOTHER: 1, GOOD_DAY: 1}
        await c.d.send_ui_event("qty_set", {"bill_id": bill_id})  # nonsense from the page is ignored
        assert (await tap("bill_cancelled"))[-1] == ("bill_updated", {"bill": None})
        assert len(c.d.turns) == turns and not c.ended()  # nothing was spoken
        assert "नमस्ते" in (await c.say("namaste"))[0]

    call(story)


# ---------- silence and time ----------

class Clock:
    """time.monotonic for the brain, moved by the test."""

    def __init__(self, monkeypatch):
        self.now = 1000.0
        monkeypatch.setattr(B, "time", self)

    def monotonic(self):
        return self.now

    perf_counter = staticmethod(time.perf_counter)


async def silence(c, clock, seconds):
    """Nobody says anything for so long: Voqalize's idle turns, as the brain set the timer. Returns what she said."""
    level, spoken, end = 0, [], clock.now + seconds
    while True:
        await asyncio.sleep(0.2)  # the timer is set in the background
        wait = [idle for idle, _ in c.tuned() if idle][-1]
        if clock.now + wait / 1000 > end or c.ended():
            clock.now = max(clock.now, end)
            return spoken
        clock.now += wait / 1000
        level += 1
        if text := (await c.d.user_idle(level=level, idle_ms=wait)).text:
            spoken.append(text)


def test_a_minute_of_silence(monkeypatch):
    """Her question once after 8 seconds, then quiet, then goodbye."""
    clock = Clock(monkeypatch)

    async def story(c, _):
        assert await silence(c, clock, 7) == []
        await c.say(DEMO)
        assert await silence(c, clock, 55) == ["कुल पचासी रुपये, पक्का कर दूँ?"] and not c.ended()
        before = len(c.d.requests)
        await c.say("ek bread dena")  # the minute starts again
        assert c.tuned(before)[0][0] == 8000
        assert await silence(c, clock, 55) == ["कुल एक सौ पच्चीस रुपये, पक्का कर दूँ?"] and not c.ended()
        assert await silence(c, clock, 70) != []  # the goodbye
        assert await c.d._wait_for(c.ended)
        assert [type(r.frame).__name__ for r in c.d.log if type(r.frame).__name__ != "ConfigureFrame"][-2:] == ["SpeechEndFrame", "EndFrame"]

    call(story)


def test_sixty_seconds_from_the_start(monkeypatch):
    clock = Clock(monkeypatch)

    async def story(c, _):
        spoken = await silence(c, clock, 61)
        assert spoken == ["हमेशा वाली मैगी दूँ, या कुछ और?", "अच्छा जी, फिर मिलते हैं। नमस्ते!"] and clock.now >= 1060
        assert await c.d._wait_for(c.ended)

    call(story)


def test_after_an_order_the_reminder_does_not_ask_to_confirm(monkeypatch):
    clock = Clock(monkeypatch)

    async def story(c, _):
        await c.say(DEMO)
        await c.say("haan")
        assert await silence(c, clock, 20) == ["और कुछ चाहिए?"]

    call(story)


@pytest.mark.parametrize("cut", ["playing", "before a word"])
def test_noise_cuts_her_off(monkeypatch, cut):
    """Nothing follows, so after 4 seconds she asks again; a second cut gets one more try, and then she is quiet."""
    clock = Clock(monkeypatch)

    async def story(c, _):
        await c.say("do maggi dena")
        if cut == "playing":
            await c.d.barge_in("ek bread dena", wait_for_complete=True, heard_prefix="कुल")
        else:
            real = c.engine.parser.parse

            async def slow(*a):
                await asyncio.sleep(5)

            c.engine.parser.parse = slow
            await c.d.barge_in("ek bread dena", wait_for_speech=False, speak_delay=0.1)
            c.engine.parser.parse = real
        total = "कुल अड़सठ रुपये" if cut == "playing" else "कुल अट्ठाईस रुपये"
        assert await c.d._wait_for(lambda: [i for i, _ in c.tuned() if i][-1] == 4000)
        assert await silence(c, clock, 5) == [f"{total}, पक्का कर दूँ?"]
        assert await silence(c, clock, 30) == [] and not c.ended()
        assert (await c.say("haan"))[0] == f"{total}, पक्का कर दूँ?"  # she asked too long ago: once more
        assert await c.d._wait_for(lambda: c.brains[-1].may_confirm_at)  # it was heard to the end
        await c.say("haan")
        assert c.counter.last_order["bill"]["total"] == (68 if cut == "playing" else 28)

    call(story)


def test_noise_cuts_off_the_reminder_too(monkeypatch):
    clock = Clock(monkeypatch)

    async def story(c, _):
        await c.say("do maggi dena")
        for _ in range(2):
            clock.now += 8
            turn = await c.d.user_idle(level=1, idle_ms=8000, finalize=False)
            assert "पक्का कर दूँ" in turn.text
            from voqalize.sdk.wire.frames import FinalizeFrame
            await c.d._send(FinalizeFrame(speech_id=turn.units[0].speech_id, heard_text="कुल"))
            await asyncio.sleep(0.05)
        clock.now += 8
        assert (await c.d.user_idle(level=1, idle_ms=8000)).text == "" and not c.ended()

    call(story)


def test_a_real_interruption_sets_the_idle_time_back():
    async def story(c, _):
        await c.d.barge_in("do maggi dena", wait_for_complete=True, heard_prefix="कुल")
        await asyncio.sleep(0.05)
        before = len(c.d.requests)
        assert "अड़सठ" in (await c.say("ek bread dena"))[0]
        assert c.tuned(before)[0][0] == 8000

    call(story)


# ---------- patience, acknowledgement ----------

def test_patience_follows_the_question():
    async def story(c, _):
        assert c.tuned() == [(8000, 5)]
        await c.say("do maggi dena")
        assert await c.d._wait_for(lambda: c.tuned()[-1] == (None, 3)), c.tuned()
        await c.say("bread hai kya")
        assert await c.d._wait_for(lambda: c.tuned()[-1] == (None, 5)), c.tuned()

    call(story)


@pytest.mark.parametrize("value,first", [("8", 8), ("0", 0), ("11", 5), ("x", 5)])
def test_stt_patience_from_env(monkeypatch, value, first):
    monkeypatch.setenv("STT_PATIENCE", value)
    monkeypatch.setenv("VOICE_ACK", "1")

    async def story(c, _):
        await c.say("do maggi dena")
        await asyncio.sleep(0.05)
        assert c.tuned() == ([(8000, first)] if first != 5 else [(8000, 5), (None, 3)])
        assert c.d.requests[0].config.ack.enabled is True

    call(story)


def test_after_six_minutes_the_last_sentence_still_counts(monkeypatch):
    async def story(c, _):
        await c.say(DEMO)
        assert not c.ended()
        monkeypatch.setattr(B, "MAX_CALL_SECONDS", 0)
        turn = await c.d.user_says("haan")
        assert "पक्का हो गया" in turn.units[0].text and "समय पूरा" in turn.units[1].text
        assert await c.d._wait_for(c.ended)

    call(story)
    assert stock(MAGGI) == 3


# ---------- language ----------

def test_language_changes_after_two_turns_in_a_row():
    async def story(c, _):
        assert "कुल" in (await c.say("I want two Maggi", language="en"))[0]
        assert "कुल" in (await c.say("ek bread dena", language="en"))[0]  # Hinglish tagged en: starts the count again
        assert "कुल" in (await c.say("give me one bread"))[0]
        assert "पक्का" in (await c.d.user_idle(level=1, idle_ms=8000)).text
        assert "shall I confirm" in (await c.say("and one milk please"))[0]
        assert c.voices() == [("aurivox-1/ananya", "hi"), ("aurivox-1/ananya", "en")]
        assert "confirmed" in (await c.say("ok"))[0]

    call(story)


# ---------- voice and typing share one session ----------

def test_an_open_bill_survives_switching_between_typing_and_voice():
    async def story():
        async with StoreEngine(FakeParser()) as engine, server(engine) as dial:
            typed = await engine.open_session(1)
            assert [e async for e in engine.handle(typed, "do maggi dena")]
            async with dial("s1", {"session_id": typed.id}) as (c, greeting):
                assert c.counter is typed and "बिल अभी खुला है" in greeting.text
                assert c.shown()[0][1]["bill"]["total"] == 28
                await c.say("ek bread dena")
            for _ in range(100):  # the call is over: typing gets its screen actions back
                if typed.on_show is None:
                    break
                await asyncio.sleep(0.02)
            events = [e async for e in engine.handle(typed, "haan")]
            assert "order_confirmed" in [getattr(e, "action", "") for e in events]
            async with dial("s2", {"session_id": "unknown"}) as (c, _):
                assert c.counter is not typed and c.counter.customer["name"] == "Rohan Sharma"

    asyncio.run(story())


# ---------- errors ----------

def test_an_exception_gets_an_apology_and_the_call_goes_on():
    async def story(c, _):
        real_handle, real_order = c.engine.handle, c.engine._order

        async def broken_handle(*a):
            raise RuntimeError("boom")
            yield

        async def broken_order(*a):
            raise RuntimeError("boom")

        c.engine.handle = broken_handle
        assert "दिक्कत" in (await c.say("ek maggi dena"))[0]
        c.engine.handle, c.engine._order = real_handle, broken_order
        assert "दिक्कत" in (await c.say("ek maggi dena"))[0]
        c.engine._order = real_order
        assert "चौदह रुपये" in (await c.say("ek maggi dena"))[0] and not c.ended() and not c.d.errors

    call(story)


def test_a_customer_that_cannot_be_loaded_does_not_end_the_call():
    async def prepare(engine):
        async def broken(*a):
            raise RuntimeError("boom")
        engine.open_session = broken

    async def story(c, greeting):
        assert greeting.text == "नमस्ते जी, आज क्या दे दूँ?" and not c.ended()

    call(story, prepare=prepare)


# ---------- small things ----------

def test_chunks():
    assert "".join(B.chunks(DEMO_REPLY)) == DEMO_REPLY and len(B.chunks(DEMO_REPLY)) == 2
    for text in ("शब्द " * 300, "ek, do, " * 200, "x" * 1500):
        parts = B.chunks(text)
        assert all(len(p) <= B.MAX_SENTENCE + 2 and p.strip()[-1] in "।.?!" for p in parts)
    assert B.chunks("") == []


def test_action_and_event_names_are_the_contract():
    assert set(B.ACTIONS) == {"bill_updated", "item_focus", "item_swapped", "order_confirmed", "view_changed", "menu_opened", "menu_moved", "store_card",
                              "caption", "tool_called", "too_noisy", "name_step"}
    taps = {"qty_set", "item_removed", "bill_cancelled", "name_set", "name_known", "name_skipped", "view_opened"}
    assert {e.__voqal_event__ for e in B.EVENTS} == taps
    assert {e.__voqal_event__ for e in B.CALL_EVENTS} == taps | {"typed"}


def test_run_local_names_a_missing_variable():
    env = {**os.environ, "VOQALIZE_AGENT_ID": "a", "VOQALIZE_AGENT_SECRET": "", "VOQALIZE_CORTEX_URL": "ws://127.0.0.1:1"}
    out = subprocess.run([sys.executable, "voice/run_local.py"], env=env, capture_output=True, text=True, timeout=60)
    assert out.returncode == 1 and "VOQALIZE_AGENT_SECRET" in out.stderr and "VOQALIZE_AGENT_ID" not in out.stderr
