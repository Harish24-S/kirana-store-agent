"""The Voqalize brain: a thin adapter that gives agent/engine.py a voice. No business logic here.

    async with StoreEngine() as engine:
        await serve(brain_factory(engine), version="1.0.0", cortex_url=..., api_key=...)

Voqalize listens, decides when the customer has finished, handles interruptions and fills short waits. One KiranaBrain
serves one call:
- The engine's Show events become screen actions (session.on_show -> session.dispatch), also after an interruption.
- Each Say becomes one unit of speech plus a caption.
- A sentence that is not meant for her (engine.meant_for_her) is ignored: no speech, no caption, no change. Such a turn must not
  get Voqalize's line for a slow turn, so that is off and the brain says it itself, only for sentences she answers.
- Taps on the page (on_rtvi) change the bill silently: a brain cannot speak there.
- Text typed during a call arrives like a spoken sentence. The page announces it with `typed`, so it is never taken for chatter.
- Too much noise: the page is told once (too_noisy) and offers a button to hold while talking.

session.init (all optional): session_id = carry on with that CounterSession (voice <-> typing), customer_id (default: Rohan
Sharma; an unknown id is a walk-in), lang = "hi" | "en".
"""
import asyncio
import os
import re
import sys
import time
from collections import deque
from contextlib import aclosing
from pathlib import Path
from typing import Literal

from loguru import logger
from voqalize.sdk import (Action, AppEvent, AppEvents, Brain, RequestRejected, SpeechChunk, SpeechEnd, SpeechStart, TurnStep,
                          Unsupported)
from voqalize.sdk.wire import AckConfig, Config, IdleConfig, LateConfig, SttConfig, TtsConfig

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.engine import CounterSession, Show, StoreEngine  # noqa: E402
from agent.parser import ParseResult, quick_parse  # noqa: E402
from agent.phrases import ASKS_TO_CONFIRM, LATE, TAKES_YES, Say, compose  # noqa: E402

DEFAULT_VOICE = "aurivox-1/ananya"
DEFAULT_HEARING = "audira-multi"  # Hindi and English in one call; "audira" hears only the language the call is in
DEFAULT_CUSTOMER = 1  # Rohan Sharma, for a Playground call, which sends no init
MAX_CALL_SECONDS = 6 * 60  # a public link must not use up the credits
IDLE_MS = 8_000  # of silence until she asks her open question again
CUT_IDLE_MS = 4_000  # the same when something cut her off: if no sentence follows, it was noise
GOODBYE_AFTER_MS = 60_000  # of silence until she says goodbye and hangs up
MAX_REMINDERS = 2  # the second one only if noise cut off the first
LATE_MS = 6_000
YES_SECONDS = 8  # a spoken "haan" confirms only this long after she asked
NOISE_SECONDS, NOISE_CUTS, NOISE_IGNORED = 60, 2, 3  # too noisy: so many replies cut off by noise, or sentences ignored, in a minute
MAX_IGNORED = 2  # sentences in a row that were not for her, until she asks what the customer wants
PATIENCE_LISTING = 5  # 0 to 10: how long a pause in the middle of a list may be
PATIENCE_CONFIRM = 3  # after "shall I confirm?" the answer is short
MAX_SENTENCE = 240  # characters; the voice stays silent for a sentence over about 500


# ---------- screen actions (brain -> page): the contract in docs/VOICE_SPEC.md ----------

class BillUpdated(Action, name="bill_updated"):
    bill: dict | None


class ItemFocus(Action, name="item_focus"):
    product_id: int
    state: Literal["found", "added", "removed", "out_of_stock"]


class ItemSwapped(Action, name="item_swapped"):
    from_id: int
    from_name: str
    to_id: int
    to_name: str


class OrderConfirmed(Action, name="order_confirmed"):
    bill: dict
    stock: list[dict]
    low: list[dict]
    reorders: list[dict]


class NameStep(Action, name="name_step"):
    """Where the question about a new customer's name stands. bill_id 0 = nothing was confirmed yet."""
    state: Literal["ask", "check", "known", "full", "type", "saved", "closed"]
    bill_id: int
    name: str
    customer: dict | None  # {id, name} when saved


class ViewChanged(Action, name="view_changed"):
    view: Literal["counter", "store"]


class MenuOpened(Action, name="menu_opened"):
    """The customer asked what there is: everything, or one category."""
    category: str | None


class MenuMoved(Action, name="menu_moved"):
    """"neeche dikhao", "upar", "menu band karo"."""
    to: Literal["down", "up", "closed"]


class StoreCard(Action, name="store_card"):
    kind: str
    title: str
    rows: list[dict]


class Caption(Action, name="caption"):
    who: Literal["agent", "customer"]
    text: str


class ToolCalled(Action, name="tool_called"):
    server: str
    tool: str
    ms: int
    ok: bool


class TooNoisy(Action, name="too_noisy"):
    """The page offers to hold a button while talking."""


ACTIONS = {cls.__voqal_action__: cls for cls in
           (BillUpdated, ItemFocus, ItemSwapped, OrderConfirmed, NameStep, ViewChanged, MenuOpened, MenuMoved, StoreCard, Caption, ToolCalled, TooNoisy)}


# ---------- page events (page -> brain) ----------

class QtySet(AppEvent, name="qty_set"):
    bill_id: int
    product_id: int
    qty: int


class ItemRemoved(AppEvent, name="item_removed"):
    bill_id: int
    product_id: int


class BillCancelled(AppEvent, name="bill_cancelled"):
    bill_id: int


class NameSet(AppEvent, name="name_set"):
    """Save, under the confirmed order."""
    bill_id: int
    name: str


class NameKnown(AppEvent, name="name_known"):
    """Yes or no to "Aap wahi hain?"."""
    bill_id: int
    yes: bool


class NameSkipped(AppEvent, name="name_skipped"):
    bill_id: int


class ViewOpened(AppEvent, name="view_opened"):
    """The Counter and Store buttons at the top: then an order has to bring the counter back."""
    view: Literal["counter", "store"]


class Typed(AppEvent, name="typed"):
    """Sent right before the same text arrives as a user turn. Only in a call: /api/turn needs no such sign."""
    text: str


TAPS = (QtySet, ItemRemoved, BillCancelled, NameSet, NameKnown, NameSkipped, ViewOpened)
EVENTS = AppEvents(*TAPS)  # in a call and for /api/tap
CALL_EVENTS = AppEvents(*TAPS, Typed)


async def apply_tap(engine: StoreEngine, counter: CounterSession, e: AppEvent, copy: bool = False) -> list:
    """What a tap does, for a call (on_rtvi) and for typing (/api/tap). Returns the engine's events."""
    match e:
        case QtySet():
            return await engine.set_qty(counter, e.bill_id, e.product_id, e.qty, copy)
        case ItemRemoved():
            return await engine.remove_item(counter, e.bill_id, e.product_id, copy)
        case BillCancelled():
            return await engine.cancel_bill(counter, e.bill_id, copy)
        case NameSet():
            return await engine.set_name(counter, e.bill_id, e.name, copy)
        case NameKnown():
            return await engine.known_name(counter, e.bill_id, e.yes, copy)
        case NameSkipped():
            return await engine.skip_name(counter, e.bill_id, copy)
        case ViewOpened():
            counter.view = e.view
    return []


# ---------- speech ----------

def chunks(text: str) -> list[str]:
    """One chunk per sentence, each ending in punctuation. A very long sentence is cut at a comma or a space."""
    stop = "।" if re.search("[\u0900-\u097f]", text) else "."
    out = []
    for sentence in re.findall(r"\S.*?(?:[।.?!]+(?=\s|$)|$)", text, re.S):
        while len(sentence) > MAX_SENTENCE:
            head = sentence[:MAX_SENTENCE]
            cut = max(head.rfind(", "), 0) or max(head.rfind(" "), 0) or MAX_SENTENCE
            out.append(sentence[:cut] + stop)
            sentence = sentence[cut:].lstrip(", ")
        if sentence:
            out.append(sentence if sentence[-1] in "।.?!" else sentence + stop)
    return [c + " " for c in out[:-1]] + out[-1:]


def heard_the_total(heard: str, generated: str) -> bool:
    """Did the customer hear the price, or the whole reply if it has none? heard is the start of generated, up to the cut."""
    price = list(re.finditer(r"रुपय[ेा]|रुपए|rupay?ee?|rupees?", generated, re.I))
    return len(heard.rstrip()) >= (price[-1].end() if price else len(generated.rstrip()))


class KiranaBrain(Brain):
    def __init__(self, engine: StoreEngine):
        self.engine = engine
        self.counter = CounterSession({"id": None, "name": "Walk-in", "walk_in": True})  # until on_session_start
        self.started = time.monotonic()
        self.voice = os.getenv("VOICE_ID") or DEFAULT_VOICE
        self.hearing = os.getenv("STT_MODEL") or DEFAULT_HEARING
        self.voice_language: str | None = None  # what the voice is set to now
        self.attached = False
        self.spoken_turns: dict[int, dict] = {}  # speech_id -> the engine's turn, until we know if it was heard
        self.speech_of: dict[int, int] = {}  # speech_id -> how many sentences the customer had said by then
        self.sentences = 0
        self.cut = False  # her last reply was cut off, and no sentence has followed
        self.reminders = 0  # how often she has asked her question again in this silence
        self.silent_since: float | None = None
        self.ignored = 0  # sentences in a row that were not meant for her
        self.noise: deque[tuple[float, str]] = deque()  # (when, "cut" or "ignored") in the last minute
        self.typed: str | None = None  # what the customer has just typed, until it arrives as a turn
        self.lost: tuple[str, bool] | None = None  # the customer's last sentence, if cut off before she said a word; is it on the page?
        self.last_speech: tuple[int | None, str] = (None, "")  # (speech_id, ending) of what she said last; None = the greeting
        self.may_confirm_at: float | None = None  # when her question "shall I confirm?" had been heard to the end
        self.patience = _patience()
        self.asked: dict[str, int] = {}  # the idle time and the patience Voqalize was last asked for
        self.tasks: set[asyncio.Task] = set()

    # ---------- start and end ----------

    async def on_session_start(self, session) -> None:
        init = session.init or {}
        language = init["lang"] if init.get("lang") in ("hi", "en") else None
        try:
            known = self.engine.find_session(str(init.get("session_id")))
            if known:
                self.counter, self.attached = known, True
                known.language = language or known.language
                known.offer = []  # the greeting asks about the bill: "haan" is the answer to that
            else:
                self.counter = await self.engine.open_session(_customer_id(init), language or "hi")
        except Exception:  # an error here would end the call
            logger.exception("could not load the customer; going on as a walk-in")
        self.counter.switch_after = 2  # one odd turn is not a new language
        self.counter.on_show, self.counter.on_parse = self._on_show, self._on_parse
        await self._set_voice(session, first=True)

    async def on_session_end(self, session) -> None:
        for task in self.tasks:
            task.cancel()
        if self.counter.on_show == self._on_show:  # not if a newer call has taken over
            self.counter.on_show = self.counter.on_parse = None
            self.counter.switch_after = 1

    async def greet(self, session) -> str:
        s = self.counter
        if s.bill:  # came over from typing
            session.dispatch(BillUpdated(bill=self.engine.view(s)))
        say = await self.engine.greeting(s)
        session.dispatch(Caption(who="agent", text=say.screen))
        self.last_speech = (None, say.ending)
        return say.voice

    async def _set_voice(self, session, first: bool = False) -> None:
        """Voice and language, if they are not set already. Voqalize wants both legs of a language every time."""
        language = self.counter.language
        if language == self.voice_language:
            return
        for voice in dict.fromkeys((self.voice, DEFAULT_VOICE)):  # a wrong VOICE_ID must not make the shop mute
            try:
                await session.configure(Config(
                    stt=SttConfig(model=self.hearing, languages=[language] if self.hearing == "audira" else ["hi", "en"],
                                  patience=self._patience_now() if first else None),
                    tts=TtsConfig(voice=voice, language=language),
                    idle=IdleConfig(timeout_ms=IDLE_MS) if first else None,
                    ack=AckConfig(enabled=_ack()) if first else None,
                    late=LateConfig(enabled=False) if first else None))
                self.voice, self.voice_language = voice, language
                if first:
                    self.asked = {"idle": IDLE_MS, "patience": self._patience_now()}
                return
            except (RequestRejected, Unsupported, TimeoutError) as e:
                logger.error("voice {} in {} was not set: {}", voice, language, e)

    def _patience_now(self) -> int:
        if self.patience is not None:
            return self.patience
        last = self.counter.last_say
        return PATIENCE_CONFIRM if last and last.ending in ASKS_TO_CONFIRM else PATIENCE_LISTING

    def _tune(self, idle_ms: int = IDLE_MS) -> None:
        """Idle time and patience, if they have to change. In the background: a reply never waits for it, and on_finalize must not
        (the answer would be queued behind it)."""
        want = {"idle": idle_ms, "patience": self._patience_now()}
        new = {k: v for k, v in want.items() if self.asked.get(k) != v}
        if not new:
            return
        self.asked = want

        async def send():
            try:
                await self.session.configure(Config(idle=IdleConfig(timeout_ms=new["idle"]) if "idle" in new else None,
                                                    stt=SttConfig(patience=new["patience"]) if "patience" in new else None))
            except (RequestRejected, Unsupported, TimeoutError) as e:
                logger.error("{} was not set: {}", new, e)
                self.asked = {}  # ask for both next time

        task = asyncio.create_task(send())  # tasks start in order, so the last one wins
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    # ---------- turns: the only places that may speak ----------

    async def on_user_message(self, session, msg):
        now, t0 = time.monotonic(), time.perf_counter()
        last_turn = now - self.started >= MAX_CALL_SECONDS
        text, shown, answered, sentence = msg.text, False, False, 0
        typed = self.typed is not None and text.strip() == self.typed
        if typed:
            self.typed = None
        try:
            if not typed and not await self._meant_for_her(text):
                self._count_noise(session, text)
                self._report(TurnStep(kind="parser", name="ignored", duration_ms=round((time.perf_counter() - t0) * 1000)))
                self.ignored += 1
                self.silent_since = None  # the shop is not silent
                if not self.lost:
                    async for speech in self._not_for_her(session, text, last_turn):
                        yield speech
                    answered = True
                    return
                text, shown = self.lost  # the chatter cut off an order before she had answered it
            else:
                self.ignored = 0
            if not shown:
                session.dispatch(Caption(who="customer", text=text))
            self.sentences += 1
            sentence, self.lost = self.sentences, (text, True)
            self.cut, self.reminders, self.silent_since = False, 0, None
            self._tune()
            try:
                may_confirm = typed or self.may_confirm_at is not None and now - self.may_confirm_at < YES_SECONDS
                async with aclosing(self._events(text, may_confirm)) as events:
                    async for event in events:
                        if isinstance(event, str):
                            async for speech in self._unit(event):
                                yield speech
                        elif isinstance(event, Say):
                            self.lost = None
                            await self._set_voice(session)
                            self._tune()  # she may be asking to confirm now
                            async for speech in self._speak(session, event, self.counter.last_turn):
                                yield speech
            except Exception:
                logger.exception("turn failed")
                async for speech in self._speak(session, compose(self.counter.language, [], "error")):
                    yield speech
            if last_turn:  # the sentence above still counts: it may have been the "haan"
                async for speech in self._speak(session, compose(self.counter.language, [], "time_up")):
                    yield speech
            answered = True
        finally:
            if answered:
                self.lost = None
            elif not sentence:  # cut off before it was clear whether it was for her: take it as an order
                self.lost = self.lost or (text, False)
                self._cut_off()
            elif sentence == self.sentences:  # cut off before the end, maybe before the first word
                self._cut_off()
            if last_turn:  # also if the customer talks over the goodbye
                session.end("time_limit")

    async def _meant_for_her(self, text: str) -> bool:
        try:
            return await self.engine.meant_for_her(self.counter, text)
        except Exception:
            logger.exception("could not tell who a sentence was for; answering it")
            return True

    def _count_noise(self, session, text: str | None = None) -> None:
        """An ignored sentence, or (text None) a reply that was cut off and no sentence came. Tells the page if it is too much."""
        turn = quick_parse(text) if text and self.cut else None
        if turn and turn.intent == "wait":  # "ruko": they stopped her on purpose
            return
        now = time.monotonic()
        self.noise.extend((now, kind) for kind, yes in (("cut", self.cut), ("ignored", bool(text))) if yes)
        while self.noise and now - self.noise[0][0] > NOISE_SECONDS:
            self.noise.popleft()
        kinds = [kind for _, kind in self.noise]
        if kinds.count("cut") >= NOISE_CUTS or kinds.count("ignored") >= NOISE_IGNORED:
            self.noise.clear()
            session.dispatch(TooNoisy())

    async def _not_for_her(self, session, text: str, last_turn: bool):
        """Silence, unless the talk cut her off: then her question again, or only "ji, boliye" after "ruko". Without a bill she asks
        once what they want."""
        if last_turn:
            async for speech in self._speak(session, compose(self.counter.language, [], "time_up")):
                yield speech
            return
        turn = quick_parse(text)
        if self.cut and turn and turn.intent == "wait":  # they stopped her to say something: do not talk on
            session.dispatch(Caption(who="customer", text=text))
            say = compose(self.counter.language, [], "go_on")
        elif self.ignored == MAX_IGNORED and not self.counter.bill:
            say = self.engine.what_else(self.counter)
        elif self.cut:
            say = self.engine.reminder(self.counter)
        else:
            return
        self.cut = False
        self._tune()
        async for speech in self._speak(session, say):
            yield speech

    async def _events(self, text: str, may_confirm: bool):
        """The engine's events, and once the line for a slow turn (a str) if the first one takes long."""
        async with aclosing(self.engine.handle(self.counter, text, may_confirm=may_confirm)) as events:
            wait: float | None = LATE_MS / 1000
            while True:
                step = asyncio.ensure_future(anext(events, None))
                try:
                    done, _ = await asyncio.wait({step}, timeout=wait)
                    if not done:
                        yield LATE[self.counter.language]
                    wait, event = None, await step
                finally:
                    if not step.done():
                        step.cancel()
                        await asyncio.gather(step, return_exceptions=True)
                if event is None:
                    return
                yield event

    async def on_user_idle(self, session, idle):
        """Her open question once more, then quiet, then a goodbye after a minute. Not by idle.level: a cut restarts that."""
        now = time.monotonic()
        if self.silent_since is None:
            self.silent_since = now - idle.idle_ms / 1000
        if self.cut:
            self._count_noise(session)
        left = GOODBYE_AFTER_MS - round((now - self.silent_since) * 1000)
        if left > 500 and (self.cut or not self.reminders) and self.reminders < MAX_REMINDERS:
            self.cut = False
            self.reminders += 1
            say = self.engine.reminder(self.counter)
            self._tune(left)
            async for speech in self._speak(session, say):
                yield speech
            return
        if left > 500:  # too early for the goodbye: wait for the rest
            self.cut = False
            self.asked.pop("idle", None)
            self._tune(left)
            return
        async for speech in self._speak(session, compose(self.counter.language, [], "goodbye")):
            yield speech
        session.end("idle")  # after the goodbye, so it plays to the end

    async def _speak(self, session, say: Say, turn: dict | None = None):
        session.dispatch(Caption(who="agent", text=say.screen))
        async for speech in self._unit(say.voice, say.ending, turn):
            yield speech

    async def _unit(self, text: str, ending: str = "", turn: dict | None = None):
        start = SpeechStart()
        yield start
        self.speech_of[start.speech_id] = self.sentences
        self.last_speech, self.may_confirm_at = (start.speech_id, ending), None
        if turn:
            self.spoken_turns[start.speech_id] = turn
        for chunk in chunks(text):
            yield SpeechChunk(chunk)
        yield SpeechEnd()

    async def on_finalize(self, session, fin) -> None:
        """handle() counts a reply as heard once it is sent. If the customer cut off the audio, it was not, and the same
        sentence again must not add the items twice."""
        turn = self.spoken_turns.pop(fin.speech_id, None)
        if turn and fin.interrupted:
            turn["heard"] = False
        # The greeting is not in speech_of. A reply from before the customer's last sentence is not waiting for an answer.
        known, said_after = fin.speech_id in self.speech_of, self.speech_of.pop(fin.speech_id, 0)
        last, ending = self.last_speech
        if last != (fin.speech_id if known else None):
            return  # she has said something else since
        if fin.interrupted and said_after == self.sentences:
            self._cut_off()
        if ending in TAKES_YES and heard_the_total(fin.heard, fin.generated):  # people say "haan" as soon as they hear the price
            self.may_confirm_at = time.monotonic()

    def _cut_off(self) -> None:
        """Somebody talked over her, or it was only noise. If no sentence follows soon, on_user_idle asks again."""
        self.cut = True
        if self.reminders < MAX_REMINDERS:
            self._tune(CUT_IDLE_MS)

    # ---------- the page ----------

    async def on_rtvi(self, session, msg) -> None:
        if (tapped := CALL_EVENTS.parse(msg)) is None:
            return
        if isinstance(tapped, Typed):
            self.typed = tapped.text.strip()
            return
        for event in await apply_tap(self.engine, self.counter, tapped):  # no speech here, so "only 5 left" is shown
            if isinstance(event, Say):
                session.dispatch(Caption(who="agent", text=event.screen))

    def _on_show(self, show: Show) -> None:
        self.session.dispatch(ACTIONS[show.action](**show.payload))
        if show.action == "tool_called":
            self._report(TurnStep(kind="mcp", name=f"{show.payload['server']}.{show.payload['tool']}", duration_ms=show.payload["ms"]))

    def _on_parse(self, parsed: ParseResult) -> None:
        counts = {f"{k}_tokens": parsed.tokens[v] for k, v in (("input", "prompt"), ("output", "completion")) if parsed.tokens.get(v)}
        self._report(TurnStep(kind="model" if parsed.model else "parser", name=parsed.model or parsed.source,
                              duration_ms=parsed.ms, counts=counts))

    def _report(self, step: TurnStep) -> None:
        try:
            self.session.report_step(step)
        except (ValueError, Unsupported):  # a button tap belongs to no turn
            pass


def _patience() -> int | None:
    """STT_PATIENCE, 0 to 10, or None: then it changes during the call."""
    value = (os.getenv("STT_PATIENCE") or "").strip()
    if value.isdigit() and int(value) <= 10:
        return int(value)
    if value:
        logger.error("STT_PATIENCE must be a whole number from 0 to 10; not used")
    return None


def _ack() -> bool:
    """Voqalize's own "let me check" before a reply. Off: our replies start quickly, and she would say two things."""
    return (os.getenv("VOICE_ACK") or "").strip().lower() in ("1", "true", "yes", "on")


def _customer_id(init: dict) -> int:
    """0 (the walk-in) for anything that is not an id."""
    try:
        return int(init.get("customer_id", DEFAULT_CUSTOMER))
    except (TypeError, ValueError):
        return 0


def brain_factory(engine: StoreEngine):
    """What serve() wants: a function without arguments that makes one brain per call."""
    return lambda: KiranaBrain(engine)
