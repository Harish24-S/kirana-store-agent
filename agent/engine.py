"""The turn engine: one sentence in, speech and screen actions out. Voice and typed mode both use it.

    engine = StoreEngine()
    await engine.start()
    session = CounterSession({"id": 1, "name": "Rohan Sharma"})
    async for event in engine.handle(session, "do maggi aur ek doodh"):     # Say(voice, screen) | Show(action, payload)
        ...
    await engine.close()

A model only parses the sentence (agent/parser.py). Everything after that is code, and every price, total and stock
number comes from an MCP tool.

STOPPING HALFWAY (the customer talks over the agent). handle() can be dropped at any point:
- While parsing, the turn is cancelled. Nothing has happened yet.
- After that, the turn finishes by itself in the background, so a bill write is never cut in half.
- If the reply was not heard to the end and the next sentence is the same one (or continues it), the turn starts again from
  the bill as it was before, so nothing is added twice. Any other sentence builds on what is on the screen.
- Confirming runs once per bill in its own task; asking again waits for that same task.
- With session.on_show set (the voice brain does this), every Show goes straight to that callback, also after the turn was
  cut off, and handle() yields only Say. So the page always ends up with what really happened.
- handle(..., copy=True) yields the Shows as well, even if on_show is set. Typing uses it, so it works while a call is open
  or was cut off without a goodbye. The page may then get a Show twice, which is safe.
"""
import asyncio
import hashlib
import json
import logging
import math
import os
import re
import sys
import time
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent import listening, names  # noqa: E402
from agent.mcp_client import SERVER_FILES, connect, result_text  # noqa: E402
from agent.parser import (ALL_ITEM_WORDS, Item, NOISE, ORDINARY, Parser, ParseResult, Turn, _number, _tokens, choice, declines, quick_parse, names_the_menu, detect_lang, offer_answer, romanise, says_confirm,  # noqa: E402
                          spoken_word, without_chatter)
from agent.phrases import Called, Count, FullName, Heard, Kinds, N, Name, Names, P, People, Rs, Say, Sold, Wali, Words, compose, first_name, short_name  # noqa: E402
from agent.shop_words import ABSENT, DESCRIBING, KINDS, NEEDS, find_absent, find_rival, last_kind  # noqa: E402
from common.text import norm, sound, sound_hi  # noqa: E402

log = logging.getLogger(__name__)
MAX_SESSIONS = 200  # remembered for switching between voice and typing; the one unused for longest is forgotten first
SESSION_TTL = 30 * 60  # seconds without a sentence or a tap until a session is forgotten
CALL_TIMEOUT = 10.0  # seconds for one MCP call
CARD_ROWS = 8  # a store_card goes through the voice channel; the page reads the whole list from /api/store
NOT_ABOUT_THE_COUNTER = ("store", "repeat", "wait", "greeting", "other")  # after these the store page stays open
READS = {"search_products", "check_stock", "suggest_alternatives", "get_low_stock", "get_top_seller", "list_products", "list_catalog",
         "get_bill", "list_customers", "find_by_name",
         "sales_summary", "stock_outlook", "missed_demand", "top_requests", "due_today",
         "find_customer", "get_customer", "get_purchase_history", "get_last_purchased", "get_supplier_for_products", "list_reorder_drafts"}
NEW_CUSTOMERS = ("shared", "private")
SERVERS = dict(zip(["inventory", "billing", "customer_memory", "supplier"], SERVER_FILES))


@dataclass(frozen=True)
class Show:
    """A screen action. Names and payloads are the contract in docs/VOICE_SPEC.md."""
    action: str
    payload: dict


Event = Say | Show


@dataclass
class CounterSession:
    """One customer at the counter."""
    customer: dict  # {"id", "name", "walk_in": bool, "spoken_hi"}
    language: str = "hi"
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    on_show: Callable[[Show], None] | None = None  # see STOPPING HALFWAY
    on_parse: Callable[[ParseResult], None] | None = None  # told about every parse, for timing
    switch_after: int = 1  # sentences in a row in the other language before replies switch to it
    other_language: int = 0  # how many there have been
    bill: dict | None = None  # the open draft, as the billing server returned it
    usual: list[dict] | None = None  # the customer's usual items; None = not loaded yet
    visits: list[dict] = field(default_factory=list)
    trace: list[dict] = field(default_factory=list)  # every MCP call: {server, tool, args, ms, ok, result_preview}
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    tags: dict[int, tuple[str, str | None]] = field(default_factory=dict)  # product_id -> (tag, note)
    swaps: dict[int, int] = field(default_factory=dict)  # out-of-stock product asked for -> product on the bill
    last_product: int | None = None  # what "make it two" refers to
    this: int | None = None  # what "yeh" refers to: the product touched or mentioned last, also if it is not on the bill
    # What the last reply offered; the next "haan" takes it. Each is {product_id, name} and maybe: tag; qty (packs they usually
    # take); swap_for (the out-of-stock product it stands in for); replaces (the product on the bill it takes the place of);
    # keep (it is on the bill already: "no" removes it); choose (one of several: "haan" is not an answer); action ("set": make it qty);
    # kind (with choose: stands for its whole category, "Doodh, bread ya biscuit chahiye?", so a name is an ordinary order).
    offer: list[dict] = field(default_factory=list)
    question: Say | None = None  # what she asked last, if it was not "shall I confirm?"
    last_say: Say | None = None  # for "phir se bolo"
    weekly: dict | None = None  # {product_id, name, qty, weekday}: what they buy on the same day every week
    refused: set[int] = field(default_factory=set)  # products turned down for another one; never suggested again for this bill
    noes: int = 0  # replies in a row that were only "we don't have that"
    noted: set[str] = field(default_factory=set)  # groceries we do not keep that are written down already for this session
    menu: bool | None = None  # she knows that the whole menu is open on the page. None = nothing was said about it yet
    device: str = ""  # which browser this is (see device_id); "" = unknown
    name: dict | None = None  # the name a new customer has told her and nobody has saved yet: {name, spoken}
    # Her open question about the name: {stage, bill_id (None before the order), nos (how often a name was wrong), known (the
    # customer she asks about), quiet (she has asked something else since: "haan" and "nahi" are not about the name)}.
    # stage: ask, check ("Suresh ji, sahi hai?"), known ("Aap wahi hain?"), full (the full name, please), type (only the field is left)
    naming: dict | None = None
    asked_name: int | None = None  # the bill after which she asked; she asks only once
    unsaved: list[int] = field(default_factory=list)  # confirmed bills of this session that are still the walk-in's
    not_them: set[int] = field(default_factory=set)  # known customers of that name who they are not
    last_bill: list[dict] = field(default_factory=list)  # [{product_id, name, qty}] of their latest order, for the greeting
    view: str = "counter"  # which page is open: counter or store
    aside: str | None = None  # the store topic she has just answered: a "haan" after it is not about the bill
    order_ref: str = field(default_factory=lambda: uuid.uuid4().hex)  # one per order, so a lost sale is written down once
    missed: set[int] = field(default_factory=set)  # out-of-stock products written down for this order
    added_here: bool = False  # they gave their name at this counter
    last_order: dict | None = None  # payload of the last order_confirmed
    last_parse: ParseResult | None = None
    last_turn: dict | None = None  # {text, kind, before, heard}: see STOPPING HALFWAY
    last_used: float = field(default_factory=time.monotonic)

    @property
    def walk_in(self) -> bool:
        return bool(self.customer.get("walk_in")) or self.customer.get("name") == "Walk-in"

    def qtys(self) -> dict[int, int]:
        return {l["product_id"]: l["qty"] for l in self.bill["lines"]} if self.bill else {}

    def snapshot(self) -> dict:
        return {"qtys": self.qtys(), "tags": dict(self.tags), "swaps": dict(self.swaps), "last_product": self.last_product,
                "this": self.this, "offer": self.offer, "question": self.question, "refused": set(self.refused), "noes": self.noes,
                "naming": self.naming, "name": self.name, "aside": self.aside}

    def heard_language(self, lang: str) -> None:
        self.other_language = self.other_language + 1 if lang != self.language else 0
        if self.other_language >= self.switch_after:
            self.language, self.other_language = lang, 0

    def clear_bill(self) -> None:
        self.bill, self.last_product = None, None
        self.tags, self.swaps = {}, {}

    def next_order(self) -> None:
        self.order_ref, self.missed = uuid.uuid4().hex, set()


def device_id(token: str | None) -> str:
    """What is stored about the browser that added a name: a hash, so the database never holds the token itself."""
    return hashlib.sha256(token.encode()).hexdigest()[:32] if token and re.fullmatch(r"[\w-]{16,64}", token, re.A) else ""


def seen_by(device: str) -> str:
    """Whose new names this browser may see, for the customer_memory tools; "" = everybody's. Env NEW_CUSTOMERS: shared (the
    default: a shop's own device) or private (a public link: only the names that this browser added)."""
    mode = (os.getenv("NEW_CUSTOMERS") or "shared").strip().lower()
    if mode not in NEW_CUSTOMERS:
        log.error("NEW_CUSTOMERS must be shared or private; taking private")
    return "" if mode == "shared" else device or "nobody"


def _deliver(session: CounterSession, event: Event, otherwise: Callable[[Event], None], copy: bool = False) -> None:
    """A Show goes to session.on_show if there is one; everything else goes the normal way. copy=True: a Show goes both ways."""
    to_page = session.on_show is not None and isinstance(event, Show)
    if copy or not to_page:
        otherwise(event)
    if not to_page:
        return
    try:
        session.on_show(event)
    except Exception:  # noqa: BLE001  a screen problem must never stop a bill
        log.exception("on_show failed for %s", event.action)


@dataclass
class _Turn:
    """Where the events and MCP calls of the running turn go (gather and the confirm task inherit it)."""
    session: CounterSession
    emit: Callable[[Event], None]
    redo: bool = False  # the same sentence again, because its reply was cut off


_turn: ContextVar[_Turn | None] = ContextVar("turn", default=None)


class ToolFailed(Exception):
    """An MCP call that the turn cannot go on without returned an error."""


# ---------- packs ----------

SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(kg|g|ml|l|pcs)\b", re.I)
BASE = {"kg": 1000, "l": 1000, "g": 1, "ml": 1, "pcs": 1, "dozen": 12}


def packs(qty: float, unit: str | None, name: str) -> tuple[int, N | None]:
    """How many whole packs of this product the customer's amount means, always rounded up.
    Returns (packs, pack size) with a size only if they get more than they asked for, so the agent can say so.
    A plain number of something sold by the piece means pieces: 8 eggs (6 pcs) -> (2, 6 pcs). unit "pack" means packs.
    0.5 kg of "Sugar Loose 1kg" -> (1, 1 kg); 5 kg of a 5 kg bag -> (1, None); 1 dozen of eggs (6 pcs) -> (2, None)."""
    m = SIZE.search(name)
    size = float(m[1]) * BASE[m[2].lower()] if m else None
    by_piece = bool(m) and m[2].lower() == "pcs"
    if by_piece and unit is None:
        unit = "pcs"
    if unit in (None, "pack") or size is None or (unit in ("dozen", "pcs")) != by_piece:
        # No measure, or one that says nothing about this pack: a dozen Maggi is 12 packets
        return max(1, math.ceil(qty * (12 if unit == "dozen" else 1))), None
    asked = qty * BASE[unit]  # people say "ek kilo doodh", so grams and millilitres count the same
    count = max(1, math.ceil(asked / size - 1e-9))
    return count, N(round(float(m[1])), m[2].lower()) if count * size > asked + 1e-9 else None


PACK_WORDS = {romanise(w) for w in "packet packets pack packs pouch box boxes carton dibba dibbe पैकेट पैकिट पैक पाउच डिब्बा डिब्बे".split()}
LINK_WORDS = {romanise(w) for w in "of the ka ke ki का के की".split()}


def said_packs(item: Item, text: str) -> bool:
    """True if the customer counted this item in packs: "do packet ande", "ande ke do packet", "ek tray ande".
    Parsers drop the word "packet", so this looks at the sentence, next to the item."""
    say = item.say.split()
    if "tray" in say or "trays" in say:
        return True
    raw = _tokens(text)
    words = [romanise(w) for w in raw]
    numbers = [_number(w) for w in raw]
    for i, w in enumerate(words):
        if w not in PACK_WORDS:
            continue
        counted = i > 0 and numbers[i - 1] is not None
        if (numbers[i - 1] if counted else 1) != item.qty:
            continue
        after = next((x for x in words[i + 1 :] if x not in LINK_WORDS), None)
        before = next((x for x in reversed(words[: i - counted]) if x not in LINK_WORDS), None)
        if say and (after == say[0] or before == say[-1]):
            return True
    return False


# ---------- MCP connections ----------

class _Server:
    """One server process. Its connection is opened and closed inside one task of its own, as anyio requires,
    so it can be restarted from any turn."""

    def __init__(self, name: str):
        self.name, self.file = name, SERVERS[name]
        self.session = None
        self.task: asyncio.Task | None = None
        self.lock = asyncio.Lock()

    async def start(self) -> None:
        ready, self.stop = asyncio.get_running_loop().create_future(), asyncio.Event()

        async def run():
            try:
                async with connect(self.file) as (_, session):
                    if not ready.done():
                        ready.set_result(session)
                    await self.stop.wait()
            except BaseException as e:
                if not ready.done():
                    ready.set_exception(e if isinstance(e, Exception) else RuntimeError("server start was cancelled"))
                    return
                if isinstance(e, asyncio.CancelledError):
                    raise
                # Otherwise the process died: call() notices that this task has ended.

        self.task = asyncio.create_task(run(), name=f"mcp-{self.name}")
        self.session = await ready

    async def close(self) -> None:
        if self.task:
            self.stop.set()
            _, pending = await asyncio.wait({self.task}, timeout=5)
            for t in pending:
                t.cancel()
            self.task = None
        self.session = None

    async def restart(self, dead_session) -> None:
        async with self.lock:
            if self.session is dead_session:  # not already restarted by another call
                await self.close()
                await self.start()

    async def call(self, tool: str, args: dict):
        """The tool result. Raises ConnectionError if the process is gone or does not answer."""
        if self.session is None or self.task is None or self.task.done():
            raise ConnectionError(f"{self.name} server is not running")
        call = asyncio.ensure_future(self.session.call_tool(tool, args))
        try:
            # A call into a dead process may never return, so also watch the connection itself
            await asyncio.wait({call, self.task}, timeout=CALL_TIMEOUT, return_when=asyncio.FIRST_COMPLETED)
            if call.done():
                return call.result()
            raise ConnectionError(f"{self.name} server {'stopped' if self.task.done() else 'did not answer'}")
        except ConnectionError:
            raise
        except Exception as e:  # McpError "Connection closed", a closed pipe...
            raise ConnectionError(f"{self.name} server: {type(e).__name__}: {e}") from e
        finally:
            if not call.done():
                call.cancel()


class StoreEngine:
    """One per app. start() and close() must run in the same task."""

    def __init__(self, parser=None):
        self.parser = parser or Parser()
        self.servers = {name: _Server(name) for name in SERVERS}
        self.products: dict[int, dict] = {}  # id -> {name, category, spoken_hi}; names only, never prices or stock
        self.sessions: dict[str, CounterSession] = {}  # by id, so voice and typing can share one
        self._confirms: dict[int, asyncio.Task] = {}
        self._stock_lock = asyncio.Lock()  # one confirm at a time checks and takes stock
        self._tasks: set[asyncio.Task] = set()  # turns still finishing
        self._working = 0  # turns, taps and reads that use the database now
        self._quiet = asyncio.Event()  # set when that number drops to 0
        self._reset_done: asyncio.Event | None = None  # there while the database is being reset

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, *exc):
        await self.close()

    async def start(self) -> None:
        try:
            await asyncio.gather(*(s.start() for s in self.servers.values()))
            listed = (await self._need("inventory", "list_products", {}))["products"]
        except BaseException:
            await self.close()
            raise
        self.products = {p["product_id"]: p for p in listed}

    async def close(self) -> None:
        running = {t for t in {*self._tasks, *self._confirms.values()} if not t.done()}
        if running:
            _, pending = await asyncio.wait(running, timeout=CALL_TIMEOUT)  # let a confirm finish
            for t in pending:
                t.cancel()
        await asyncio.gather(*(s.close() for s in self.servers.values()))

    async def call(self, server: str, tool: str, args: dict) -> dict:
        """One MCP call, timed and traced. Returns the tool's dict, or {"error": ...}; it does not raise.
        A dead server is restarted once. Then a read is tried again; a write is not, because it may have happened."""
        t0, conn = time.perf_counter(), self.servers[server]
        used = conn.session
        try:
            try:
                res = await conn.call(tool, args)
            except ConnectionError:
                await conn.restart(used)
                if tool not in READS:
                    raise
                res = await conn.call(tool, args)
            text = result_text(res)
            out = {"error": text[:300]} if res.isError else json.loads(text)
        except Exception as e:  # noqa: BLE001
            out = {"error": f"{type(e).__name__}: {e}"[:300]}
        ms, ok = round((time.perf_counter() - t0) * 1000), "error" not in out
        if turn := _turn.get():
            turn.session.trace.append({"server": server, "tool": tool, "args": args, "ms": ms, "ok": ok,
                                       "result_preview": json.dumps(out, ensure_ascii=False)[:300]})
            turn.emit(Show("tool_called", {"server": server, "tool": tool, "ms": ms, "ok": ok}))
        return out

    async def _need(self, server: str, tool: str, args: dict) -> dict:
        out = await self.call(server, tool, args)
        if "error" in out:
            raise ToolFailed(f"{tool}: {out['error']}")
        return out

    async def open_session(self, customer_id: int, language: str = "hi", device: str = "") -> CounterSession:
        """A new counter session with the customer's name and history loaded. An unknown id, or a name that this browser may
        not see, becomes a walk-in."""
        async with self.working():
            return await self._open_session(customer_id, language, device)

    async def _open_session(self, customer_id: int, language: str, device: str) -> CounterSession:
        s = CounterSession({"id": None, "name": "Walk-in", "walk_in": True}, language, device=device)
        before = _turn.set(_Turn(s, lambda event: None))  # so these calls are in the trace too
        try:
            for cid in dict.fromkeys((customer_id, 0)):  # 0 = the shared walk-in customer
                c = await self.call("customer_memory", "get_customer", {"customer_id": cid, "seen_by": seen_by(device)})
                if c.get("found"):
                    s.customer = {"id": c["customer_id"], "name": c["name"], "spoken_hi": c["spoken_hi"],
                                  "walk_in": c["name"] == "Walk-in"}
                    break
            await self._load_history(s)
        finally:
            _turn.reset(before)
        self._forget_old()
        while len(self.sessions) >= MAX_SESSIONS:
            del self.sessions[min(self.sessions.values(), key=lambda x: x.last_used).id]
        self.sessions[s.id] = s
        return s

    def _forget_old(self) -> None:
        oldest = time.monotonic() - SESSION_TTL
        for s in [s for s in self.sessions.values() if s.last_used < oldest]:
            del self.sessions[s.id]

    def find_session(self, session_id: str) -> CounterSession | None:
        """The session with this id, unless it has expired. Looking it up counts as using it."""
        self._forget_old()
        if s := self.sessions.get(session_id):
            s.last_used = time.monotonic()
        return s

    async def greeting(self, s: CounterSession) -> Say:
        """The first thing the agent says. An open bill came over from the other mode. Someone who buys the same thing every week
        is offered that, if it is in stock. Someone who gave their name here and has been once is offered the same order again."""
        async with self.working():
            return await self._hello(s)

    async def _hello(self, s: CounterSession) -> Say:
        s.offer, s.question = [], None
        self._name_can_wait(s)
        if s.bill:
            s.last_say = compose(s.language, [], ("other_open", {"total": Rs(s.bill["total"])}))
            return s.last_say
        if s.view == "store":
            s.last_say = compose(s.language, [], "welcome_owner")
            return s.last_say
        known = bool(s.visits) and not s.walk_in
        ending: tuple[str, dict] | str = ("welcome_back", {"name": Name(s.customer)}) if known else "welcome_new"
        if known and s.weekly and not s.last_order:
            pid = s.weekly["product_id"]
            found = (await self.call("inventory", "check_stock", {"product_ids": [pid]})).get("items")
            if found and found[0]["in_stock"]:
                product = self._product(pid, s.weekly["name"])
                usual = {"w": Wali(product), "a": P(product)}
                ending = ("welcome_usual", {"name": Name(s.customer), **usual})
                s.this = pid
                s.offer = [{"product_id": pid, "name": s.weekly["name"], "qty": s.weekly["qty"], "tag": "usual"}]
                s.question = compose(s.language, [], ("offer_usual", usual))
        elif known and s.added_here and len(s.visits) == 1 and s.last_bill and not s.last_order:
            found = (await self.call("inventory", "check_stock", {"product_ids": [i["product_id"] for i in s.last_bill]})).get("items")
            if found and any(i["in_stock"] for i in found):  # if one of them is gone, "haan" brings the next best and says so
                first = Names([self._product(i["product_id"], i["name"]) for i in s.last_bill[:3]], called=True)
                ending = ("welcome_last_many" if len(s.last_bill) > 3 else "welcome_last", {"name": Name(s.customer), "last": first})
                s.offer = [{**i, "tag": "last_time"} for i in s.last_bill]
                s.question = compose(s.language, [], "offer_same")
        s.last_say = compose(s.language, [], ending)
        return s.last_say

    def reminder(self, s: CounterSession) -> Say:
        """Her open question again, after a silence or when noise cut her off. Changes nothing."""
        if s.question:
            s.last_say = s.question
        elif s.bill:
            s.last_say = compose(s.language, [], ("total_ask", {"total": Rs(s.bill["total"])}))
        else:
            s.last_say = compose(s.language, [], "anything_else" if s.last_order else "idle")
            self._name_can_wait(s)
        return s.last_say

    def what_else(self, s: CounterSession) -> Say:
        """People talk, but not to her: a new question. It takes the place of the old one, so "haan" no longer means that."""
        s.offer, s.question = [], compose(s.language, [], "what_else")
        s.last_say = s.question
        self._name_can_wait(s)
        return s.question

    @staticmethod
    def _name_can_wait(s: CounterSession) -> None:
        """She has asked something else since "Naam bata dijiye": a "haan" is the answer to that. A name is still a name."""
        if s.naming:
            s.naming = {**s.naming, "quiet": True}

    # ---------- resetting the demo while the app runs ----------

    @asynccontextmanager
    async def working(self):
        """Around everything that uses the database: waits while it is being reset, and a reset waits for it.
        Not inside another working() block, because a reset in between would wait for the outer one for ever."""
        while self._reset_done:
            await self._reset_done.wait()
        self._working += 1
        try:
            yield
        finally:
            self._working -= 1
            if not self._working:
                self._quiet.set()

    async def reset(self, reseed: Callable[[], None]) -> None:
        """Run reseed() (in a thread) while no turn is running, and forget every open bill: bill ids start again, so an old
        one would point at somebody else's bill. Sessions stay, with their customer; one who was added at the counter is gone,
        and the id may soon be somebody else's, so that session goes on as a walk-in."""
        while self._reset_done:
            await self._reset_done.wait()
        self._reset_done = asyncio.Event()
        try:
            while self._working:
                self._quiet.clear()
                await self._quiet.wait()
            try:
                await asyncio.to_thread(reseed)
            finally:
                self._confirms.clear()
                for s in self.sessions.values():
                    s.clear_bill()
                    s.this = None
                    s.usual, s.weekly, s.last_order, s.last_turn = None, None, None, None
                    s.offer, s.question, s.last_say, s.refused = [], None, None, set()
                    s.noes, s.noted = 0, set()
                    s.aside = None
                    s.next_order()
                    s.name, s.naming, s.asked_name, s.unsaved, s.not_them, s.last_bill = None, None, None, [], set(), []
                    _deliver(s, Show("bill_updated", {"bill": None}), lambda event: None)
            self.products = {p["product_id"]: p for p in (await self._need("inventory", "list_products", {}))["products"]}
            walk_in = (await self._need("customer_memory", "get_customer", {"customer_id": 0}))["customer_id"]
            there = {c["customer_id"] for c in (await self._need("customer_memory", "list_customers", {}))["customers"]}
            for s in self.sessions.values():
                if s.walk_in or s.customer["id"] not in there:
                    s.customer, s.visits = {"id": walk_in, "name": "Walk-in", "spoken_hi": None, "walk_in": True}, []
        finally:
            self._reset_done.set()
            self._reset_done = None

    # ---------- one turn ----------

    async def meant_for_her(self, s: CounterSession, text: str) -> bool:
        """Voice only: False for what people in the shop say to each other. Rules and the product search; changes nothing and
        shows nothing. In doubt it is True: a missed order is worse than an answer to chatter."""
        before = _turn.set(_Turn(s, lambda event: None))
        try:
            async with self.working():
                if await self._read_name(s, text):
                    return True
        finally:
            _turn.reset(before)
        if s.offer and offer_answer(text):
            return True
        if (turn := quick_parse(text)) and turn.intent == "menu_move":  # "neeche jao" can be for somebody else, "neeche dikhao" is for her
            return names_the_menu(text) or (s.walk_in if s.menu is None else s.menu)
        if s.offer and s.offer[0].get("choose") and (picked := choice(text)) and picked[0] is not None:  # "doosra wala"
            return True
        answer = listening.judge(text, [l["name"] for l in s.bill["lines"]] if s.bill else [])
        if isinstance(answer, bool):
            return answer
        before = _turn.set(_Turn(s, lambda event: None))  # in the trace, but not on the page
        try:
            async with self.working():
                for query in answer.products:
                    found = await self._need("inventory", "search_products", {"query": query, "limit": 1})
                    if found["matches"] or found.get("near") and query in answer.misheard:
                        return answer.if_sold
        finally:
            _turn.reset(before)
        return answer.if_not_sold

    async def handle(self, session: CounterSession, text: str, copy: bool = False, may_confirm: bool = True):
        """Yields Say and Show in order; only Say if session.on_show is set (unless copy). Every turn has at least one Say.
        may_confirm=False: a plain "haan" or "theek hai" does not confirm, she asks again. "confirm kar do" always does."""
        session.last_used = time.monotonic()
        events: asyncio.Queue = asyncio.Queue()
        state = {"parsing": True, "turn": None}
        task = asyncio.create_task(self._run(session, text, events, state, copy, may_confirm))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        try:
            while (event := await events.get()) is not None:
                yield event
            if state["turn"]:
                state["turn"]["heard"] = True
        finally:
            if state["parsing"]:
                task.cancel()

    async def _run(self, session: CounterSession, text: str, events: asyncio.Queue, state: dict, copy: bool,
                   may_confirm: bool) -> None:
        said, tool_ms = False, 0

        def emit(event: Event) -> None:
            nonlocal said, tool_ms
            if isinstance(event, Say):
                said, session.last_say = True, event
            if isinstance(event, Show) and event.action == "tool_called":
                tool_ms += event.payload["ms"]
            _deliver(session, event, events.put_nowait, copy)

        try:
            async with session.lock, self.working():  # turns never overlap
                t0 = time.perf_counter()
                on_bill = [l["name"] for l in session.bill["lines"]] if session.bill else []
                told, full_text = await self._read_name(session, text), text
                if told:
                    text = told.get("rest") or text
                only_name = told and not told.get("rest")
                offer = [] if told else self._open_offer(session, text)
                answer = offer_answer(text) if offer else None
                if offer and not answer and offer[0].get("choose"):
                    answer, offer = await self._choice(session, text, offer)
                if only_name:
                    parsed = ParseResult(Turn(intent="other", lang=detect_lang(text) if told.get("told") else session.language), "rules")
                elif answer:
                    parsed = ParseResult(Turn(intent="order" if answer.qty else "other", lang=session.language), "rules")
                else:
                    parsed = await self.parser.parse(text, on_bill)
                state["parsing"] = False  # from here on the turn finishes even if nobody listens
                session.last_parse = parsed
                if session.on_parse:
                    session.on_parse(parsed)
                kind = "name" if only_name else "answer" if answer else "order" if parsed.turn.intent == "change" else parsed.turn.intent
                redo = self._is_repeat(session, full_text, kind)
                before = session.last_turn["before"] if redo else session.snapshot()
                may_confirm = may_confirm or says_confirm(text) or redo and session.last_turn["may_confirm"]
                session.last_turn = state["turn"] = {"text": full_text, "kind": kind, "before": before, "heard": False, "may_confirm": may_confirm}
                session.offer, session.question, session.aside = [], None, None  # any other sentence ends it
                if parsed.turn.intent not in ("repeat", "wait"):
                    session.naming = None
                if told and told.get("name") and not only_name and session.walk_in:  # the order first; she asks about the name after it
                    session.name = told["name"]
                session.noes = before["noes"] if parsed.turn.intent in ("repeat", "wait") and not answer else 0
                _turn.set(_Turn(session, emit, redo))
                if only_name or answer or parsed.turn.intent not in NOT_ABOUT_THE_COUNTER and (
                        session.bill or not self._about_the_answer(session, text, parsed.turn, before)):
                    self._open_view(session, "counter", emit)
                try:
                    if only_name:
                        session.heard_language(parsed.turn.lang)
                        await self._name_turn(session, told, before, emit)
                    elif answer and not (session.bill and session.bill["status"] == "confirmed"):
                        await self._answer_offer(session, text, offer, answer, before, emit)
                    else:
                        await self._act(session, text, parsed.turn, before, redo, emit)
                except Exception as e:  # noqa: BLE001  a failed turn still answers
                    log.exception("turn failed")
                    session.trace.append({"server": "engine", "tool": "turn", "args": {"text": text}, "ms": 0, "ok": False,
                                          "result_preview": f"{type(e).__name__}: {e}"[:300]})
                    if only_name:  # the same answer again tries again
                        session.naming, session.name = before["naming"], before["name"]
                    emit(compose(session.language, [], "error"))
                if not said:
                    emit(compose(session.language, [], "other"))
                # Tools that ran side by side are added up, so tool_ms can be more than total_ms. Only the start of the
                # session id: whoever has all of it can use the session.
                log.info("turn session=%s intent=%s parse_ms=%d tool_ms=%d total_ms=%d model=%s", session.id[:8], parsed.turn.intent,
                         parsed.ms, tool_ms, (time.perf_counter() - t0) * 1000, parsed.model or parsed.source)
        except Exception:  # noqa: BLE001  the parser itself broke
            log.exception("parsing failed")
            emit(compose(session.language, [], "error"))
        finally:
            events.put_nowait(None)

    @staticmethod
    def _is_repeat(session: CounterSession, text: str, kind: str) -> bool:
        """kind matters: "haan" cut off and then "haan, ek aur doodh" is a new order, not the confirm again."""
        last = session.last_turn
        if not last or last["heard"] or last["kind"] != kind:
            return False
        old, new = norm(last["text"]).split(), norm(text).split()
        return bool(old) and new[: len(old)] == old

    def _open_offer(self, s: CounterSession, text: str) -> list[dict]:
        """What the customer may be saying yes to. If the reply to their "haan" was cut off and they say it again, it is
        still the yes to the offer: it must not confirm the bill."""
        return s.last_turn["before"]["offer"] if self._is_repeat(s, text, "answer") else s.offer

    async def _act(self, s: CounterSession, text: str, turn, before: dict, redo: bool, emit) -> None:
        # Whatever the parser made of "nahi nahi" or "ruko", chatter is not an item and is never "not sold here"
        items = [i.model_copy(update={"say": say}) for i in turn.items if (say := without_chatter(i.say)) or not i.say or i.ref]
        if turn.intent not in ("confirm", "cancel", "done", "repeat", "wait"):  # "ok" says nothing about the language
            s.heard_language(turn.lang)
        if self._about_the_answer(s, text, turn, before) and not s.bill:  # "Rakhna shuru karein?" - "haan"
            emit(compose(s.language, [], "store_listed" if before["aside"] == "requests" else "as_you_like"))
            return
        half_done = s.bill is not None and s.bill["status"] == "confirmed"  # a confirm stopped by an error: finish it first
        if turn.intent == "confirm" and s.bill and not half_done and (not s.last_turn["may_confirm"] or self._about_the_answer(s, text, turn, before)):
            emit(compose(s.language, [], self._total_ask(s)))
        elif turn.intent == "confirm" or (half_done and turn.intent in (
                "order", "change", "cancel", "another", "insist", "replace")):
            await self._confirm_turn(s, redo, emit)
        elif turn.intent in ("order", "change") and items:
            await self._order(s, text, items, before, emit)
        elif turn.intent == "cancel":
            had_bill = s.bill is not None or (redo and bool(before["qtys"]))
            await self._cancel(s, emit)
            s.refused, s.this = set(), None
            emit(compose(s.language, [], "cancelled" if had_bill else "as_you_like" if declines(text) else "no_bill"))
        elif turn.intent == "ask" and items:
            await self._ask(s, items, emit)
        elif turn.intent == "price":  # "iska daam kya hai"
            if (pid := self._this(s)) is None:
                self._which_item(s, emit)
            else:
                await self._ask(s, [Item(say=norm(self._product(pid)["name"]))], emit)
        elif turn.intent == "repeat":
            s.offer, s.question, s.naming = before["offer"], before["question"], before["naming"]  # she asks the same again, so "haan" answers it
            emit(s.last_say or self.reminder(s))
        elif turn.intent == "wait":
            emit(compose(s.language, [], "go_on"))
        elif turn.intent == "done" and not s.bill:
            emit(compose(s.language, [], "goodbye"))
        elif turn.intent in ("done", "discount", "pay"):
            notes = {"discount": [("fixed_price", {})], "pay": [("pay_counter", {})]}.get(turn.intent, [])
            emit(compose(s.language, notes, self._total_ask(s)))
        elif turn.intent == "recall":
            await self._recall(s, emit)
        elif turn.intent == "list":
            s.menu = True
            emit(Show("menu_opened", {"category": None}))
            emit(compose(s.language, [], self._list(s, await self._in_stock(s))))
        elif turn.intent == "menu_move":
            s.menu = turn.move != "closed"
            emit(Show("menu_moved", {"to": turn.move}))
            emit(compose(s.language, [], self._total_ask(s) if turn.move == "closed" else "look_here"))
        elif turn.intent == "need" and turn.items:
            await self._need_something(s, turn.items[0].say, emit)
        elif turn.intent == "browse" and items:
            await self._browse(s, items[0], emit)
        elif turn.intent == "another":
            await self._another(s, items[0].say if items else "", turn.how, before, emit)
        elif turn.intent == "insist" and items:
            await self._insist(s, text, items[0], before, emit)
        elif turn.intent == "replace" and items:
            await self._replace_last(s, text, items[0], before, emit)
        elif turn.intent == "store":
            await self._store(s, turn.store_topic, text, emit)
        elif s.bill:
            emit(compose(s.language, [], ("other_open", {"total": Rs(s.bill["total"])})))
        elif declines(text):  # "aur kuch chahiye?" - "nahi"
            emit(compose(s.language, [], "as_you_like"))
        else:
            emit(compose(s.language, [], "greeting" if turn.intent == "greeting" else "other"))

    # ---------- questions of the owner ----------

    @staticmethod
    def _open_view(s: CounterSession, view: str, emit) -> None:
        """The store page is shown again on every question, also if it is open: the page may have been switched by hand."""
        if view == "store" or s.view != view:
            emit(Show("view_changed", {"view": view}))
        s.view = view

    @staticmethod
    def _about_the_answer(s: CounterSession, text: str, turn, before: dict) -> bool:
        """A plain "haan" right after an answer about the shop is not a yes to the bill. "confirm kar do" is."""
        return turn.intent == "confirm" and bool(before["aside"]) and not says_confirm(text)

    async def _store(self, s: CounterSession, topic: str, text: str, emit) -> None:
        """One number in words; the page shows the rest. The open bill, if there is one, is not touched."""
        title, rows, ending = await {"sales": self._store_sales, "low_stock": self._store_low, "reorders": self._store_reorders, "due_today": self._store_due,
                                     "missed": self._store_missed, "requests": self._store_requests}[topic](s, text)
        self._open_view(s, "store", emit)
        emit(Show("store_card", {"kind": topic, "title": title, "rows": rows[:CARD_ROWS]}))
        s.aside = topic
        emit(compose(s.language, [], ending))

    async def _store_sales(self, s: CounterSession, text: str):
        d = await self._need("billing", "sales_summary", {"day": "today"})
        if not d["bills"]:
            return "Today's sales", [d], "store_no_sales"
        top = self._product(d["top_products"][0]["product_id"], d["top_products"][0]["name"]) if d["top_products"] else None
        if not top:  # a bill whose purchases are not saved yet
            return "Today's sales", [d], ("store_sales_only", {"bills": Count(d["bills"], "bills"), "total": Rs(d["total"])})
        return "Today's sales", [d], ("store_sales", {"bills": Count(d["bills"], "bills"), "total": Rs(d["total"]), "a": Called(top), "sold": Sold(top)})

    async def _store_low(self, s: CounterSession, text: str):
        items = (await self._need("inventory", "stock_outlook", {}))["items"]
        if not items:
            return "Order these today", [], "store_low_none"
        first = Called(self._product(items[0]["product_id"], items[0]["name"]))
        return "Order these today", items, ("store_low_one", {"a": first}) if len(items) == 1 else ("store_low", {"things": Count(len(items), "things"), "a": first})

    async def _store_reorders(self, s: CounterSession, text: str):
        d = await self._need("supplier", "list_reorder_drafts", {"limit": CARD_ROWS})
        title, waiting = "Reorder messages", [x for x in d["drafts"] if x["status"] == "draft"]
        if who := next((x for x in d["suppliers"] if self._names_supplier(text, x)), None):
            n, name = who["to_send"], {"s": Heard(first_name(who["supplier"]), who["spoken_hi"] or first_name(who["supplier"]))}
            waiting = [x for x in waiting if x["supplier"] == who["supplier"]]
            return title, waiting, ("store_drafts_of", {**name, "messages": Count(n, "messages")}) if n > 1 else ("store_draft_one_of" if n else "store_draft_none_of", name)
        if n := d["to_send"]:
            return title, waiting, ("store_drafts", {"messages": Count(n, "messages")}) if n > 1 else "store_draft_one"
        low = len((await self._need("inventory", "stock_outlook", {}))["items"])
        return title, [], ("store_draft_none", {"things": Count(low, "things")}) if low > 1 else "store_draft_nothing"

    @staticmethod
    def _names_supplier(text: str, supplier: dict) -> bool:
        """"Gupta ji ka order", in any script: people say the first word of the supplier's name."""
        first, hindi = norm(supplier["supplier"]).split()[0], norm(supplier["spoken_hi"])
        return any(w in (first, hindi) or len(w) > 3 and sound(w) == sound(first) or bool(hindi) and sound_hi(w) == sound_hi(hindi) for w in _tokens(text))

    async def _store_due(self, s: CounterSession, text: str):
        who = (await self._need("customer_memory", "due_today", {"seen_by": seen_by(s.device)}))["customers"]
        if not who:
            return "Customers due today", [], "store_due_none"
        return "Customers due today", who, ("store_due", {"customers": Count(len(who), "customers"), "people": People(who[:3])})

    async def _store_missed(self, s: CounterSession, text: str):
        d = await self._need("inventory", "missed_demand", {"days": 7})
        if not d["requests"]:
            return "Lost sales this week", [], "store_missed_none"
        top = self._product(d["products"][0]["product_id"], d["products"][0]["name"])
        return "Lost sales this week", d["products"], ("store_missed", {"times": Count(d["requests"], "times"), "total": Rs(d["value"]), "a": Called(top)})

    async def _store_requests(self, s: CounterSession, text: str):
        items = (await self._need("inventory", "top_requests", {"days": 7}))["items"]
        if not items:
            return "Customers asked for", [], "store_requests_none"
        name = items[0]["name"]
        known = ABSENT.get(tuple(name.split()))
        return "Customers asked for", items, ("store_requests", {"w": Heard(name.capitalize(), known[2] if known else name), "times": Count(items[0]["times"], "times")})

    async def mark_sent(self, draft_id: int, session: CounterSession | None = None) -> tuple[dict, list[Event]]:
        """The owner has sent a reorder message. Returns the tool's answer and, with a session, its tool_called."""
        events: list[Event] = []
        before = _turn.set(_Turn(session, events.append) if session else None)
        try:
            async with self.working():
                return await self.call("supplier", "mark_draft_sent", {"draft_id": draft_id}), events
        finally:
            _turn.reset(before)

    async def _out_of_stock(self, s: CounterSession, product_id: int) -> None:
        """A customer asked for something that is out of stock: one row per product and order, for "Lost sales". Asking "amul doodh hai?"
        counts too: that is how people order. The order goes on, also if this fails."""
        if product_id not in s.missed:
            out = await self.call("inventory", "note_missed_demand", {"order_ref": s.order_ref, "product_id": product_id, "customer_id": s.customer.get("id")})
            if out.get("ok"):
                s.missed.add(product_id)

    async def _took_instead(self, s: CounterSession, sold: set[int], swaps: dict[int, int]) -> None:
        """The order is confirmed: now it is clear which substitutes they took."""
        for pid in s.missed:
            if swaps.get(pid) in sold:
                await self.call("inventory", "note_missed_demand", {"order_ref": s.order_ref, "product_id": pid, "substitute_id": swaps[pid],
                                                                    "customer_id": s.customer.get("id")})
        s.next_order()

    @staticmethod
    def _this(s: CounterSession) -> int | None:
        """What "yeh" means: the product touched or mentioned last, or the only one on the bill."""
        return s.this or (next(iter(s.qtys())) if len(s.qtys()) == 1 else None)

    @staticmethod
    def _which_item(s: CounterSession, emit) -> None:
        s.question = compose(s.language, [], "which_item")
        emit(s.question)

    @staticmethod
    def _total_ask(s: CounterSession) -> tuple[str, dict] | str:
        return ("total_ask", {"total": Rs(s.bill["total"])}) if s.bill else "anything_else"

    # ---------- questions about a product, and the answer to an offer ----------

    async def _ask(self, s: CounterSession, items: list[Item], emit) -> None:
        """"maggi hai kya", "bread kitne ki hai": price and stock of one or two products. Never touches the bill."""
        await self._load_history(s)
        found = await asyncio.gather(*(self._find(s, i, {}) for i in items))
        notes: list[tuple[str, dict]] = []
        offer: dict[int, dict] = {}
        ending: tuple[str, dict] | str = "offer_these"
        unclear: list[dict] = []
        absent: list[dict] = []
        brands: list[tuple[Item, dict]] = []
        for item, f in zip(items, found):
            if f.get("absent"):
                absent.append(f["absent"])
                continue
            if f.get("brand"):
                brands.append((self._said(item, s.last_turn["text"]), f["brand"]))
                continue
            if near := f.get("near"):
                unclear.append(self._near_offer(near, item, self._said(item, s.last_turn["text"])))
                continue
            product = P(self._product(f["product_id"], f["name"]))
            s.this = f["product_id"]
            old = f.get("instead_of")
            if gone := old or (self._product(f["product_id"], f["name"]) if f.get("gone") else None):
                await self._out_of_stock(s, gone["product_id"])
                emit(Show("item_focus", {"product_id": gone["product_id"], "state": "out_of_stock"}))
            if f.get("gone"):
                notes.append(("no_stock", {"a": product}))
                continue
            emit(Show("item_focus", {"product_id": f["product_id"], "state": "found"}))
            price = Rs(round(f["price"]))
            if s.bill and any(line["product_id"] == f["product_id"] for line in s.bill["lines"]):
                # already on the bill: say the price, offer nothing, so the next "haan" confirms and doesn't add one more
                notes += [("no_stock", {"a": P(old)})] if old else []
                notes.append(("have", {"a": product, "price": price}))
                continue
            if len(items) == 1:
                ending = ("offer_instead", {"a": P(old), "b": product, "price": price}) if old else ("offer", {"a": product, "price": price})
            else:
                notes += [("no_stock", {"a": P(old)})] if old else []
                if f["product_id"] not in offer:
                    notes.append(("have", {"a": product, "price": price}))
            offer[f["product_id"]] = {k: f[k] for k in ("product_id", "name", "tag") if k in f} | (
                {"swap_for": old["product_id"]} if old else {})
        gone_notes, gone_ending = await self._absent(s, absent, alone=len(absent) == len(items))
        notes += gone_notes
        if brands:
            notes, other = await self._other_brands(s, brands, notes, emit, asked=True, also=list(offer.values()), unclear=bool(unclear))
            if other:
                say = compose(s.language, notes, other)
                s.question = say if s.offer else None
                emit(say)
                return
        if unclear:  # ask about that one first; the price of the other has been said
            emit(compose(s.language, notes, self._did_you_mean(s, unclear)))
            return
        s.offer = list(offer.values())
        if not offer and gone_ending:
            s.offer = gone_ending[2]
            say = compose(s.language, notes, gone_ending[:2])
            s.question = say if s.offer else None
            emit(say)
            return
        say = compose(s.language, notes, ending if offer else self._total_ask(s))
        s.question = say if offer else None
        emit(say)

    async def _browse(self, s: CounterSession, item: Item, emit) -> None:
        """"kaun sa biscuit hai": up to 3 that are in stock. Never touches the bill."""
        matches = (await self._need("inventory", "search_products", {"query": item.say, "limit": 10}))["matches"]
        kinds = [m for m in matches if m["score"] == matches[0]["score"] and m["in_stock"]][:3]
        words = item.say.split()
        if kind := last_kind(words, words):
            s.menu = True
            emit(Show("menu_opened", {"category": kind[2]}))
        if len(kinds) < 2:  # one, none, or not sold: the same answer as "biscuit hai kya"
            await self._ask(s, [item.model_copy(update={"say": norm(kinds[0]["name"])}) if kinds else item], emit)
            return
        for m in kinds:
            emit(Show("item_focus", {"product_id": m["product_id"], "state": "found"}))
        s.offer = [{"product_id": m["product_id"], "name": m["name"], "choose": True} for m in kinds]
        s.question = compose(s.language, [], ("which_one", {"items": Names([self._product(m["product_id"], m["name"]) for m in kinds])}))
        emit(s.question)

    async def _recall(self, s: CounterSession, emit) -> None:
        """"pichli baar kya liya tha": names the last visit's items and offers those that are not on the bill."""
        await self._load_history(s)
        if not s.visits or s.walk_in:
            emit(compose(s.language, [], "no_usual"))
            return
        merged: dict[int, dict] = {}  # a visit is a day, so it can have two bills
        for i in s.visits[0]["items"]:
            merged[i["product_id"]] = {**i, "qty": i["qty"] + merged.get(i["product_id"], {"qty": 0})["qty"]}
        last, on_bill = list(merged.values()), s.qtys()
        s.offer = [{"product_id": i["product_id"], "name": i["name"], "qty": i["qty"], "tag": "last_time"} for i in last
                   if i["product_id"] not in on_bill and s.swaps.get(i["product_id"]) not in on_bill]
        names = ("last_visit", {"items": Names([self._product(i["product_id"], i["name"]) for i in last])})
        say = compose(s.language, [names], "offer_same" if s.offer else self._total_ask(s))
        s.question = say if s.offer else None
        emit(say)

    # ---------- what we have, and what we do not ----------

    async def _in_stock(self, s: CounterSession) -> dict[str, list[dict]]:
        """Category -> its products in stock, this customer's usual one first."""
        await self._load_history(s)
        out: dict[str, list[dict]] = {}
        for p in (await self._need("inventory", "list_catalog", {}))["products"]:
            if p["stock"] > 0:
                out.setdefault(p["category"], []).append(p)
        for kind in out.values():
            kind.sort(key=lambda p: -sum(any(x["product_id"] == p["product_id"] for x in v["items"]) for v in s.visits))
        return out

    @staticmethod
    def _by_kind(stock: dict[str, list[dict]], kinds: list[str]) -> list[dict]:
        """Offers that stand for a whole category, so that "haan" gets "which one?" and never confirms the bill."""
        return [{"product_id": stock[k][0]["product_id"], "name": stock[k][0]["name"], "choose": True, "kind": True} for k in kinds]

    def _list(self, s: CounterSession, stock: dict[str, list[dict]]) -> tuple[str, dict] | str:
        """"Doodh, bread, ande ... hai. Kya doon?": up to 9 categories that are in stock."""
        kinds = [k for k in KINDS if k in stock][:9]
        if not kinds:
            return "what_else"
        s.offer, ending = self._by_kind(stock, kinds), ("we_have", {"kinds": Kinds(kinds)})
        s.question = compose(s.language, [], ending)
        return ending

    def _focus(self, offers: list[dict], emit) -> None:
        for o in offers:
            emit(Show("item_focus", {"product_id": o["product_id"], "state": "found"}))

    async def _need_something(self, s: CounterSession, name: str, emit) -> None:
        """"kuch meetha", "nashte ke liye kuch": up to 3 by name. Never touches the bill."""
        _, kinds, each, *_ = next(n for n in NEEDS if n[0] == name)
        stock = await self._in_stock(s)
        there = [p for k in kinds for p in stock.get(k, [])[:each]][:3]
        if not there:
            emit(compose(s.language, [], self._list(s, stock)))
            return
        s.offer = [{"product_id": p["product_id"], "name": p["name"], "choose": len(there) > 1} for p in there]
        self._focus(s.offer, emit)
        if len(there) == 1:
            ending = ("offer", {"a": P(self._product(there[0]["product_id"])), "price": Rs(round(there[0]["price"]))})
        else:
            ending = ("which_called", {"called": Names([self._product(p["product_id"]) for p in there], called=True)})
        s.question = compose(s.language, [], ending)
        emit(s.question)

    async def _other_brands(self, s: CounterSession, wanted: list[tuple[Item, dict]], notes: list, emit, asked: bool = False,
                            also: list[dict] = (), unclear: bool = False, replaces: int | None = None) -> tuple[list, tuple[str, dict] | None]:
        """"Monaco nahi hai. Parle-G, Good Day aur Marie Gold hain. Kaun sa doon?" Offers up to 3, in the quantity they asked for.
        Returns (notes, ending); no ending if there is nothing to offer, or something else is asked first. also = products that
        are offered anyway."""
        stock = await self._in_stock(s)
        names = list({b["heard"].roman: b["heard"] for _, b in wanted}.values())
        many = len(names) > 1
        gone = ("none_of", {"many": Words(names)}) if many else ("brand_gone", {"a": names[0]})
        here = [[p for p in stock.get(b["kind"], []) if p["product_id"] != replaces] for _, b in wanted]
        places = sorted((place, i) for i, products in enumerate(here) for place in range(len(products)))[:3]  # a first one of each, then the second
        chosen = {}
        for place, i in sorted(places, key=lambda x: (x[1], x[0])):
            chosen.setdefault(here[i][place]["product_id"], (here[i][place], wanted[i][0]))
        if unclear or not chosen:
            return [*notes, gone], None
        single = len(chosen) + len(also) == 1
        more = {"replaces": replaces} if replaces is not None else {}
        s.offer = [self._near_offer(p, item, item, choose=not single, **more) for p, item in chosen.values()] + [{**o, "choose": True} for o in also]
        self._focus(s.offer[: len(chosen)], emit)
        products = [self._product(pid) for pid in chosen]
        values = {"many": Words(names)} if many else {"a": names[0]}
        if len(chosen) == 1 and single and not notes:
            return notes, ("one_brands" if many else "one_brand", {**values, "one": Called(products[0]), "price": Rs(round(next(iter(chosen.values()))[0]["price"]))})
        if len(chosen) == 1 and single:
            return [*notes, gone], ("offer_next", {"b": P(products[0]), "price": Rs(round(next(iter(chosen.values()))[0]["price"]))})
        if notes:  # the first sentence is taken
            return [*notes, gone], ("pick_one", {"called": Names([*products, *(self._product(o["product_id"]) for o in also)], called=True)})
        key = ("brands_asked" if many else "brand_asked") if asked else "other_brands" if many else "other_brand"
        return notes, (key, {**values, "called": Names(products, called=True)})

    async def _absent(self, s: CounterSession, things: list[dict], alone: bool) -> tuple[list, tuple[str, dict, list[dict]] | None]:
        """What to say about things we do not sell, and the groceries among them written down for the owner. alone = the sentence
        was about nothing else. Returns (notes, None) or ([], (key, values, offers)) for a whole reply."""
        if not things:
            return [], None
        saved = [t["sort"] == "grocery" and await self._write_down(s, t["name"]) for t in things]
        names = list({t["heard"].roman: t["heard"] for t in things}.values())
        sort, heard = things[0]["sort"], names[0]
        if alone:
            s.noes = s.last_turn["before"]["noes"] + 1
        if all(t["sort"] == "private" for t in things):
            return ([], ("not_kept_private", {}, [])) if alone else ([("this_not_kept", {})], None)
        if alone and s.noes > 1:  # the same line again helps nobody
            s.noes = 0
            ending = self._list(s, await self._in_stock(s))
            return [], (*((ending, {}) if isinstance(ending, str) else ending), s.offer)
        if len(names) > 1:
            return ([], ("none_of_them", {"many": Words(names)}, [])) if alone and not s.bill else ([("none_of", {"many": Words(names)})], None)
        if sort == "never" and alone:
            stock = await self._in_stock(s)
            kinds = [k for k in ("milk", "bread", "biscuit", *KINDS) if k in stock]
            kinds = list(dict.fromkeys(kinds))[:3]
            if kinds:
                return [], ("only_grocery", {"kinds": Kinds(kinds, either=True)}, self._by_kind(stock, kinds))
        return [("noted" if saved[0] else "not_kept" if sort == "grocery" else "not_sold", {"a": heard})], None

    async def _write_down(self, s: CounterSession, name: str) -> bool:
        """True if the request is saved, now or earlier in this session. She says so only then."""
        if name not in s.noted:
            out = await self.call("inventory", "note_request", {"name": name, "customer_id": s.customer.get("id")})
            if not out.get("ok"):
                return False
            s.noted.add(name)
        return True

    async def _choice(self, s: CounterSession, text: str, offer: list[dict]) -> tuple[Item | None, list[dict]]:
        """"Kaun sa doon?" - "good day", "doosra", "pehla wala do de do": (the answer, the one they chose). (None, offer) if the
        sentence is about something else."""
        picked = choice(text)
        if not picked or offer[0].get("kind"):
            return None, offer
        place, name, answer = picked
        here = offer
        if name:
            before = _turn.set(_Turn(s, lambda event: None))  # in the trace, but not on the page
            try:
                found = await self._need("inventory", "search_products", {"query": name, "limit": 10})
            finally:
                _turn.reset(before)
            best = [m["product_id"] for m in found["matches"] if m["score"] == found["matches"][0]["score"]] if not found.get("unknown") else []
            here = [o for o in offer if o["product_id"] in best]
        if place is None:
            one = here[0] if len(here) == 1 else None
        elif name and not here:  # "doosra doodh" when biscuits were offered
            return None, offer
        elif place >= len(offer):  # there is no third one: "which one?" again
            return answer, offer
        else:
            one = offer[place]
        return (answer, [{k: v for k, v in one.items() if k != "choose"}]) if one else (None, offer)

    # ---------- a misheard name ----------

    @staticmethod
    def _said(item: Item, text: str) -> Item:
        """"make it two" and "packet" count packs; "teen ande" counts eggs."""
        return item.model_copy(update={"unit": "pack"}) if item.unit is None and (not item.say or said_packs(item, text)) else item

    @staticmethod
    def _near_offer(near: dict, item: Item, counted: Item, **more) -> dict:
        """"एक नैगी": what the next "haan" adds, in the quantity of the misheard sentence."""
        return {"product_id": near["product_id"], "name": near["name"], "qty": packs(item.qty or 1, counted.unit, near["name"])[0],
                "action": "set" if item.action == "set" else "add", **more}

    def _did_you_mean(self, s: CounterSession, offers: list[dict]) -> tuple[str, dict]:
        """Offers these products; returns the ending that asks "Maggi chahiye?"."""
        s.offer = offers
        s.this = offers[-1]["product_id"]
        ending = ("did_you_mean", {"items": Names([self._product(o["product_id"], o["name"]) for o in {o["product_id"]: o for o in offers}.values()])})
        s.question = compose(s.language, [], ending)
        return ending

    # ---------- another one instead ----------

    @staticmethod
    def _rewind(s: CounterSession, before: dict) -> dict[int, int]:
        """The bill as it was before this turn: the same, unless the turn is a repeat (see STOPPING HALFWAY)."""
        s.tags, s.swaps, s.last_product = dict(before["tags"]), dict(before["swaps"]), before["last_product"]
        s.this = before["this"]
        s.refused = set(before["refused"])
        return dict(before["qtys"])

    async def _next(self, s: CounterSession, product_id: int, skip) -> dict | None:
        """The closest product of the same kind that is in stock and was not turned down."""
        found = (await self._need("inventory", "suggest_alternatives", {"product_id": product_id, "limit": 20}))["alternatives"]
        return next((a for a in found if a["product_id"] not in s.refused and a["product_id"] not in skip), None)

    @staticmethod
    def _stands_in_for(s: CounterSession, product_id: int) -> int | None:
        return next((old for old, new in s.swaps.items() if new == product_id), None)

    def _offer_next(self, s: CounterSession, a: dict, **more) -> tuple[str, dict]:
        """Offers this product; returns the ending that asks."""
        s.offer = [{"product_id": a["product_id"], "name": a["name"], **{k: v for k, v in more.items() if v is not None}}]
        s.this = a["product_id"]
        ending = ("offer_next", {"b": P(self._product(a["product_id"], a["name"])), "price": Rs(round(a["price"]))})
        s.question = compose(s.language, [], ending)
        return ending

    async def _another(self, s: CounterSession, say: str, how: str | None, before: dict, emit) -> None:
        """"koi aur doodh dikhao": the next one of the same kind takes the place of the one on the bill, in the same quantity."""
        target = self._rewind(s, before)
        best = []
        if say:
            matches = (await self._need("inventory", "search_products", {"query": say, "limit": 10}))["matches"]
            best = [m["product_id"] for m in matches if m["score"] == matches[0]["score"]]
        offered = before["offer"][0] if before["offer"] and not before["offer"][0].get("choose") else None
        if offered and not offered.get("keep") and (not say or offered["product_id"] in best):  # "Mother Dairy hai, doon?" - "koi aur?"
            pid, swap_for = offered["product_id"], offered.get("swap_for")
            s.refused.add(pid)
            if a := await self._next(s, swap_for or pid, target):
                emit(Show("item_focus", {"product_id": a["product_id"], "state": "found"}))
                emit(compose(s.language, [], self._offer_next(s, a, swap_for=swap_for, qty=offered.get("qty"), replaces=offered.get("replaces"))))
            else:
                emit(compose(s.language, [("no_other", {})], self._total_ask(s)))
            return
        if say:
            line = next((p for p in reversed(target) if p in best or self._stands_in_for(s, p) in best), None)
        else:  # the one she put in for something else, otherwise the last one
            swapped = [p for p in target if self._stands_in_for(s, p)]
            line = s.last_product if s.last_product in swapped or not swapped else swapped[-1]
            line = line if line in target else None
        if line is None:
            if say:
                await self._browse(s, Item(say=say), emit)
            else:
                self._which_item(s, emit)
            return
        swap_for = self._stands_in_for(s, line)
        a = await self._next(s, swap_for or line, target)
        if not a:
            await self._save(s, target, emit)
            emit(compose(s.language, [("no_other", {})], self._total_ask(s)))
        elif how == "give" or how == "show" and swap_for:
            await self._replace(s, line, a, target, emit)
        else:  # only a question, or the one on the bill is what they asked for: ask first
            emit(Show("item_focus", {"product_id": a["product_id"], "state": "found"}))
            emit(compose(s.language, [], self._offer_next(s, a, replaces=line)))

    async def _replace(self, s: CounterSession, line: int, new: dict, target: dict[int, int], emit, qty: int | None = None) -> None:
        """`new` takes the place of `line` on the bill. qty None = as many as there were."""
        pid, old, product = new["product_id"], self._product(line), self._product(new["product_id"], new["name"])
        count = qty or target[line]
        if pid in target:  # both were on the bill: one line with all of them
            target[pid] += count
            del target[line]
        else:
            target = {pid if p == line else p: count if p == line else q for p, q in target.items()}
        s.tags.pop(line, None)
        if swap_for := self._stands_in_for(s, line):
            self._mark_swap(s, swap_for, pid)
        s.refused.add(line)
        s.refused.discard(pid)
        s.last_product = s.this = pid
        emit(Show("item_swapped", {"from_id": line, "from_name": old["name"], "to_id": pid, "to_name": product["name"]}))
        limited = await self._save(s, target, emit)
        emit(compose(s.language, [("replaced", {"a": P(old), "b": P(product)}), *self._limit_notes(limited)], self._total_ask(s)))

    def _mark_swap(self, s: CounterSession, old: int, new: int) -> None:
        s.swaps[old] = new
        s.tags[new] = ("substitute", f"{short_name(self._product(old)['name'])} ki jagah")

    async def _insist(self, s: CounterSession, text: str, item: Item, before: dict, emit) -> None:
        """"amul hi chahiye": if it is out of stock say so, and never put the other one in again."""
        matches = (await self._need("inventory", "search_products", {"query": item.say, "limit": 10}))["matches"]
        best = [m for m in matches if m["score"] == matches[0]["score"]]
        if len(best) == 1 and not best[0]["in_stock"]:
            gone, on_bill = best[0]["product_id"], s.swaps.get(best[0]["product_id"])
            if on_bill not in s.qtys():
                await self._ask(s, [item], emit)  # offers what there is
                return
            sub = self._product(on_bill)
            s.offer = [{"product_id": on_bill, "name": sub["name"], "keep": True}]
            s.question = compose(s.language, [], ("keep_it", {"a": P(self._product(gone)), "b": P(sub)}))
            emit(Show("item_focus", {"product_id": gone, "state": "out_of_stock"}))
            await self._out_of_stock(s, gone)
            emit(s.question)
        elif any(m["product_id"] in s.qtys() for m in best):  # they have it already
            emit(compose(s.language, [], self._total_ask(s)))
        else:
            await self._order(s, text, [item], before, emit)

    async def _replace_last(self, s: CounterSession, text: str, item: Item, before: dict, emit) -> None:
        """"yeh nahi, nandini de do". "This" is the last item, or the one of the same kind if the last is something else."""
        target = self._rewind(s, before)
        line = s.last_product if s.last_product in target else next(reversed(target)) if target else None
        if line is None:
            await self._order(s, text, [item.model_copy(update={"qty": item.qty or 1})], before, emit)
            return
        f = await self._find(s, item, {})
        if f["product_id"] is None:
            await self._save(s, target, emit)
            if near := f.get("near"):
                more = {"replaces": line} if near["stock"] > 0 and near["product_id"] != line else {}
                offer = self._near_offer(near, item.model_copy(update={"qty": item.qty or target[line]}), self._said(item, text), **more)
                emit(compose(s.language, [], self._did_you_mean(s, [offer])))
                return
            if f.get("brand"):  # "yeh nahi, monaco biscuit de do": the one they choose takes its place
                line = next((p for p in reversed(target) if self._product(p).get("category") == f["brand"]["kind"]), line)
                counted = self._said(item.model_copy(update={"qty": item.qty or target[line], "unit": item.unit if item.qty else "pack"}), text)
                notes, ending = await self._other_brands(s, [(counted, f["brand"])], [], emit, replaces=line)
                say = compose(s.language, notes, ending or self._total_ask(s))
                s.question = say if s.offer else None
                emit(say)
                return
            notes, _ = await self._absent(s, [f["absent"]], alone=False)
            emit(compose(s.language, notes, self._total_ask(s)))
            return
        kind = self._product(f["product_id"]).get("category")
        if self._product(line).get("category") != kind:
            line = next((p for p in reversed(target) if self._product(p).get("category") == kind), line)
        old = f.get("instead_of")
        if old or f.get("gone"):  # the one they want is out of stock: keep what there is
            gone = old or self._product(f["product_id"], f["name"])
            emit(Show("item_focus", {"product_id": gone["product_id"], "state": "out_of_stock"}))
            await self._out_of_stock(s, gone["product_id"])
            await self._save(s, target, emit)
            emit(compose(s.language, [("no_stock", {"a": P(gone)})], self._total_ask(s)))
        elif f["product_id"] == line:
            await self._save(s, target, emit)
            emit(compose(s.language, [], self._total_ask(s)))
        else:
            qty = packs(item.qty, item.unit or ("pack" if said_packs(item, text) else None), f["name"])[0] if item.qty else None
            await self._replace(s, line, f, target, emit, qty)

    async def _answer_offer(self, s: CounterSession, text: str, offer: list[dict], answer: Item, before: dict, emit) -> None:
        first, said_number = offer[0], answer.ref is None
        answer = answer.model_copy(update={"ref": None})
        if first.get("keep"):  # "Mother Dairy rakhoon?": it is on the bill
            if answer.qty:
                emit(compose(s.language, [], self._total_ask(s)))
            else:
                await self._order(s, text, [Item(qty=0, action="remove")], before, emit, [{**first, "named": True}])
        elif not answer.qty:  # "nahi chahiye" turns down the offer, not the bill
            emit(compose(s.language, [], ("other_open", {"total": Rs(s.bill["total"])}) if s.bill else "anything_else"))
        elif first.get("choose") or len(offer) > 1 and answer.qty != 1:  # two of which one?
            s.offer = offer
            self._which_item(s, emit)
        elif first.get("replaces") in before["qtys"]:
            qty = packs(answer.qty, answer.unit or "pack", first["name"])[0] if said_number else first.get("qty")
            await self._replace(s, first["replaces"], first, self._rewind(s, before), emit, qty)
        elif first.get("qty") and not first.get("swap_for"):  # what they usually take, or took last time: as if they had ordered it again
            await self._order(s, text, [Item(say=norm(o["name"]), qty=answer.qty if said_number else o["qty"], unit=answer.unit or "pack",
                                             action=o.get("action", "add"), ref=o.get("tag")) for o in offer], before, emit)
        else:
            if not said_number and first.get("qty"):
                answer = answer.model_copy(update={"qty": first["qty"]})
            await self._order(s, text, [answer.model_copy(update={"unit": answer.unit or "pack"})] * len(offer), before, emit, offer)

    # ---------- orders and changes ----------

    async def _load_history(self, s: CounterSession) -> None:
        if s.usual is not None:
            return
        if s.walk_in or not s.customer.get("id"):  # walk-ins share one customer row: its history is nobody's
            s.usual = []
            return
        h = await self.call("customer_memory", "get_purchase_history", {"customer_id": s.customer["id"], "limit": 50})
        if "error" not in h:
            s.usual, s.visits, s.weekly, s.last_bill = h["usual_items"], h["visits"], h["weekly"], h["last_bill"]
            s.added_here = h["added_here"]

    def _product(self, product_id: int, name: str = "") -> dict:
        return self.products.get(product_id) or {"product_id": product_id, "name": name, "spoken_hi": None}

    async def _order(self, s: CounterSession, text: str, items: list[Item], before: dict, emit,
                     offered: list[dict] | None = None) -> None:
        """Adds, removals and new quantities in one go: work out the new list, save it, then speak.
        offered: the products the items mean, if that is known already."""
        await self._load_history(s)
        target = self._rewind(s, before)
        changing = bool(target)
        notes: list[tuple[str, dict]] = []
        ask = None  # a question that replaces "shall I confirm?"
        unclear: list[dict] = []  # misheard names: asked about, never added
        absent: list[dict] = []
        brands: list[tuple[Item, dict]] = []  # a brand we do not have, of a kind we do
        turned_down = None  # (product, how many, what it stood in for) if all they said is "mother dairy nahi chahiye"

        items = [self._said(i, text) for i in items]
        items, no_usual = self._expand(s, items)
        found = offered or await asyncio.gather(*(self._find(s, i, target) for i in items))
        for item, f in zip(items, found):
            if f.get("ask"):
                ask = "which_item"
                continue
            if item.ref == "this" and not item.qty and item.action == "add":  # "yeh de do": one, if it is not there already
                if f["product_id"] in target:
                    continue
                item = item.model_copy(update={"qty": 1})
            if near := f.get("near"):
                unclear.append(self._near_offer(near, item, item))
                continue
            if f.get("absent"):
                absent.append(f["absent"])
                continue
            if f.get("brand"):
                brands.append((item, f["brand"]))
                continue
            heard = Heard(item.say, spoken_word(item.say, text))
            if f["product_id"] is None:
                notes.append(("not_on_bill", {"a": heard}))
                continue
            pid = s.this = f["product_id"]
            product = self._product(pid, f.get("name", ""))
            if item.action == "remove" or (item.action == "set" and item.qty == 0):
                if pid not in target:
                    notes.append(("not_on_bill", {"a": P(product)}))
                    continue
                keep = target[pid] - packs(item.qty, item.unit, product["name"])[0] if item.qty else 0
                if keep > 0:
                    target[pid] = keep
                    notes.append(("set", {"a": P(product), "n": N(keep)}))
                else:
                    if len(items) == 1 and f.get("named") and (stood_for := self._stands_in_for(s, pid)):
                        turned_down = pid, target[pid], stood_for
                    del target[pid]
                    s.tags.pop(pid, None)
                    notes.append(("removed", {"a": P(product)}))
                emit(Show("item_focus", {"product_id": pid, "state": "removed"}))
                s.last_product = pid if pid in target else None
                continue
            if f.get("gone"):  # out of stock and nothing to replace it
                notes.append(("no_stock", {"a": P(product)}))
                emit(Show("item_focus", {"product_id": pid, "state": "out_of_stock"}))
                await self._out_of_stock(s, pid)
                continue
            count, size = packs(item.qty, item.unit, product["name"])
            if size:
                # "अंडे का पैकेट छह पीस का है": the product's own spoken name already has the six in it
                notes.append(("pack", {"a": heard if size.unit == "pcs" and item.say else P(product), "size": size}))
            if f.get("no_record"):
                notes.append(("no_record", {"b": P(product)}))
            if old := f.get("instead_of"):
                notes.append(("swap", {"a": P(old), "b": P(product)}))
                s.swaps[old["product_id"]] = pid
                s.tags[pid] = ("substitute", f"{short_name(old['name'])} ki jagah")
                emit(Show("item_swapped", {"from_id": old["product_id"], "from_name": old["name"],
                                           "to_id": pid, "to_name": product["name"]}))
                await self._out_of_stock(s, old["product_id"])
            else:
                if f.get("swap_for"):  # they said yes to the one that stands in for it
                    self._mark_swap(s, f["swap_for"], pid)
                if f.get("tag") and pid not in target:
                    s.tags[pid] = (f["tag"], {"last_time": "pichli baar wala", "usual": "aapka usual"}[f["tag"]])
                emit(Show("item_focus", {"product_id": pid, "state": "added" if changing else "found"}))
            if item.action == "set" and pid in target:
                notes.append(("set", {"a": P(product), "n": N(count)}))
            target[pid] = count if item.action == "set" else target.get(pid, 0) + count
            s.last_product = pid
            s.refused.discard(pid)  # they want it after all

        limited = await self._save(s, target, emit)
        gone_notes, gone_ending = await self._absent(s, absent, alone=len(absent) == len(items))
        notes += gone_notes
        given = {a["product_id"]: a["given"] for a in limited}
        notes = [n for n in notes if not (n[0] == "set" and given.get(n[1]["a"].product["product_id"]) is not None)]
        notes += self._limit_notes(limited)
        if s.bill:
            ending = ask or ("total_ask", {"total": Rs(s.bill["total"])})
        else:
            ending = ask or ("no_usual" if no_usual and not notes else "bill_empty" if changing else
                             "no_bill" if notes and notes[0][0] == "not_on_bill" else "anything_else" if notes else "other")
        if gone_ending:
            ending, s.offer = gone_ending[:2], gone_ending[2]
            s.question = compose(s.language, [], ending) if s.offer else None
        if brands:
            notes, other = await self._other_brands(s, brands, notes, emit, unclear=bool(unclear))
            ending = other or ("anything_else" if ending == "other" else ending)
            s.question = compose(s.language, [], ending) if s.offer else None
        if unclear:
            ending = self._did_you_mean(s, unclear)
        if ending == "no_bill":
            notes = []  # "nothing is open" already says it
        if turned_down:
            pid, qty, stood_for = turned_down
            s.refused.add(pid)
            if a := await self._next(s, stood_for, target):
                emit(Show("item_focus", {"product_id": a["product_id"], "state": "found"}))
                ending = self._offer_next(s, a, swap_for=stood_for, qty=qty)
            else:
                notes.append(("no_other", {}))
        elif ending == "which_item":
            s.question = compose(s.language, [], ending)
        emit(compose(s.language, notes, ending))

    def _limit_notes(self, limited: list[dict]) -> list[tuple[str, dict]]:
        out = []
        for a in limited:
            product = P(self._product(a["product_id"], a["name"]))
            out.append(("limited", {"a": product, "n": N(a["given"])}) if a["given"] else ("no_stock", {"a": product}))
        return out

    def _expand(self, s: CounterSession, items: list[Item]) -> tuple[list[Item], bool]:
        """"usual de do" / "same as last time" with no item: one item per remembered product.
        Returns (items, True if there was nothing to remember)."""
        out, nothing = [], False
        for i in items:
            if i.say or i.ref in (None, "this") or i.action == "remove":
                out.append(i)
                continue
            last = s.visits[0]["items"] if s.visits else []
            if i.ref == "last_time":
                remembered = [(x["name"], x["qty"]) for x in last]
            elif i.ref == "weekly" and s.weekly:
                remembered = [(s.weekly["name"], s.weekly["qty"])]
            else:
                latest = {x["product_id"]: x["qty"] for v in reversed(s.visits) for x in v["items"]}
                remembered = [(u["name"], latest.get(u["product_id"], 1)) for u in s.usual or []]
            nothing = nothing or not remembered
            out += [Item(say=norm(name), qty=qty, unit="pack", ref="last_time" if i.ref == "last_time" else "usual") for name, qty in remembered]
        return out, nothing

    async def _find(self, s: CounterSession, item: Item, on_bill: dict[int, int]) -> dict:
        """Which product an item means. Returns {product_id, name} (None = not on the bill, or with one of absent, brand, near, ask) plus
        price (if the product was searched for),
        instead_of (the out-of-stock product it replaces), gone, no_record, tag, ask, near (not found, but it sounds like this one),
        absent ({sort, name, heard}: we do not sell it) or brand ({heard, kind}: a brand we do not have, of a category we do)."""
        if item.ref == "this":  # "yeh do de do"
            pid = self._this(s)
            if pid is None:
                return {"product_id": None, "ask": True}
            if pid not in on_bill and s.swaps.get(pid) in on_bill:  # the out-of-stock one was touched
                pid = s.swaps[pid]
            if pid in on_bill or item.action == "remove":
                return {"product_id": pid, "named": True}
            return await self._find(s, item.model_copy(update={"say": norm(self._product(pid)["name"]), "ref": None}), {})
        if not item.say:  # "make it two"
            pid = s.last_product if s.last_product in on_bill else next(iter(on_bill)) if len(on_bill) == 1 else None
            return {"product_id": pid, "ask": pid is None, "named": True}
        history = item.ref == "last_time" and bool(s.customer.get("id"))
        search, last = await asyncio.gather(
            self._need("inventory", "search_products", {"query": item.say, "limit": 10}),
            self.call("customer_memory", "get_last_purchased", {"customer_id": s.customer["id"], "category": item.say})
            if history else asyncio.sleep(0, {}),
        )
        original = spoken_word(item.say, s.last_turn["text"]) if s.last_turn else item.say
        want = self._read(item.say, original)
        matches, near, kind = search["matches"], search.get("near"), want["kind"]
        if matches and any(w in want["named"] for w in search.get("unknown", ())):  # "mother dairy ghee" is not its milk
            again = await self._need("inventory", "search_products", {"query": original, "limit": 10}) if original != item.say else {"matches": []}
            if again["matches"] and not again.get("unknown"):  # as heard, it is our product with one wrong sound
                matches = again["matches"]
            else:
                kind, matches = kind or matches[0]["category"], []
        elif want["absent"] and want["only_absent"]:  # "chocolate" is not a chocolate biscuit
            matches, near = [], None
        elif not matches and original != item.say:  # the parser's spelling is unknown: search what was really heard
            again = await self._need("inventory", "search_products", {"query": original, "limit": 10})
            near = again.get("near") or near
            if not any(w in want["named"] for w in again.get("unknown", ())):
                matches = again["matches"]
        if not matches and want["say"] and want["say"] != item.say:  # "sasta sabun"
            again = await self._need("inventory", "search_products", {"query": want["say"], "limit": 10})
            matches = [] if any(w in want["named"] for w in again.get("unknown", ())) else again["matches"]
        best = [m for m in matches if m["score"] == matches[0]["score"]] if matches else []  # a tie = a generic word

        if item.action != "add" or (on_bill and not item.ref):  # first look at what is already on the bill
            for group in (best, matches) if item.action == "remove" else (best,):
                ids = [s.swaps.get(m["product_id"], m["product_id"]) if m["product_id"] not in on_bill else m["product_id"] for m in group]
                here = [pid for pid in on_bill if pid in ids]
                if here:
                    # the latest one, if there are several. named = they said this product, not only "doodh"
                    return {"product_id": here[-1], "named": len(best) == 1 and best[0]["product_id"] == here[-1]}
            if item.action == "remove":
                return {"product_id": None}

        if kind and (want["brand_known"] or want["rival"]):  # "amul biscuit" sounds like "kaju biscuit", but nobody misheard it
            near = None
        if not best and not (near and not want["absent"]):
            sure = want["absent"] and not (want["kind"] and want["kind_last"])  # "surf excel sabun" is about soap
            if not sure and kind and want["brand"]:
                return {"product_id": None, "brand": {"heard": want["brand"], "kind": kind}}
            hit = want["absent"] or want["close"]
            if hit or not (item.ref == "last_time" and last.get("found")):
                sort, name, heard = hit or ("unknown", "", Heard(want["say"] or item.say, want["hindi"] or original))
                return {"product_id": None, "absent": {"sort": sort, "name": name, "heard": heard}}

        pick, out = None, {}
        if item.ref == "last_time" and len(best) != 1:  # one clear match = they named the product
            if last.get("found") and not s.walk_in:
                pid = last["product_id"]
                stock = (await self._need("inventory", "check_stock", {"product_ids": [pid]}))["items"][0]["stock"]
                pick, out = {"product_id": pid, "name": last["name"], "stock": stock}, {"tag": "last_time"}
            elif category := last.get("category") or (best[0]["category"] if best else None):
                top = await self._need("inventory", "get_top_seller", {"category": category})
                if top["found"]:
                    return {"product_id": top["product_id"], "name": top["name"], "no_record": True}
        if pick is None:
            if not best:
                return {"product_id": None, "near": self._choose(s, near, item) if near else None}
            pick = self._choose(s, best, item)
            if item.ref == "last_time" and any(x["product_id"] == pick["product_id"] for v in s.visits for x in v["items"]):
                out = {"tag": "last_time"}
            elif any(u["product_id"] == pick["product_id"] for u in s.usual or []):
                out = {"tag": "usual"}
        if pick["stock"] > 0:
            return {"product_id": pick["product_id"], "name": pick["name"], "price": pick.get("price"), **out}

        alternatives = (await self._need("inventory", "suggest_alternatives", {"product_id": pick["product_id"], "limit": 20}))["alternatives"]
        alternatives.sort(key=lambda a: a["product_id"] in s.refused)  # not the one they have just turned down
        if not alternatives:
            return {"product_id": pick["product_id"], "name": pick["name"], "gone": True}
        old = {**self._product(pick["product_id"], pick["name"]), "product_id": pick["product_id"]}
        return {"product_id": alternatives[0]["product_id"], "name": alternatives[0]["name"], "price": alternatives[0]["price"],
                "instead_of": old}

    def _read(self, say: str, original: str) -> dict:
        """What the words of an item say besides a product's name. `named` = the words that name something, without "accha",
        "chhota", "bachchon ke liye"; `brand` = those next to a general word ("monaco" in "monaco biscuit")."""
        words, heard = say.split(), original.split()
        if len(heard) != len(words):
            heard = words
        ours = self._vocabulary()

        def plain(x: str) -> bool:
            small = x in ORDINARY or x in NOISE or x in listening.DOING or x in listening.DOING_ROMAN
            return x in DESCRIBING or small and x not in ours  # "aata" is both "comes" and flour

        named = [i for i, (w, h) in enumerate(zip(words, heard)) if not plain(w) and not plain(norm(h))]
        absent = find_absent(words, heard)
        kind = last_kind(words, heard)
        if absent and kind and kind[0] >= absent[0] and kind[1] <= absent[1]:
            kind = None  # the "sabun" of "bartan sabun"
        if absent and not (set(range(absent[0], absent[1])) & set(named)) and absent[2][0] != "private" and len(named) > 0:
            absent = None
        keep = sorted({*named, *(range(absent[0], absent[1]) if absent else ()), *(range(kind[0], kind[1]) if kind else ())})
        pair = lambda at: (" ".join(words[i] for i in at), " ".join(heard[i] for i in at))  # noqa: E731

        def known(i: int) -> bool:  # the shop has this word on something else: "amul biscuit", "atta noodles"
            return words[i] in ours or norm(heard[i]) in ours or find_absent([words[i]], [heard[i]]) is not None

        brand, rest = None, [i for i in named if not kind or not kind[0] <= i < kind[1]]
        brand_known = any(known(i) for i in rest)
        if rest:
            roman, hindi = pair(keep if brand_known else rest)
            brand = Heard(roman[:1].upper() + roman[1:], hindi)

        def entry(hit):
            """(sort, name to save, how to say it). In captions a Devanagari word gets its usual Roman spelling."""
            at, to, (sort, name, hindi) = hit
            spelled = (find_absent(words[at:to], words[at:to]) or (0, 0))[:2] == (0, to - at)
            roman = [*(words[i] for i in keep if i < at), " ".join(words[at:to]) if spelled else name, *(words[i] for i in keep if i >= to)]
            typed = norm(" ".join(heard[at:to])) if any(c > "\u08ff" for c in "".join(heard[at:to])) and not any("a" <= c <= "z" for c in "".join(heard[at:to])) else hindi
            return sort, name, Heard(" ".join(roman), " ".join([*(heard[i] for i in keep if i < at), typed, *(heard[i] for i in keep if i >= to)]))

        rival = None if absent else find_rival(words, heard)
        close = None if absent or kind or rival else find_absent(words, heard, close=True)
        return {"say": pair(keep)[0], "hindi": pair(keep)[1], "named": {words[i] for i in named} | {norm(heard[i]) for i in named},
                "kind": kind[2] if kind else rival[2] if rival else None, "rival": rival is not None, "kind_last": bool(kind) and (not absent or kind[1] > absent[0]), "brand": brand, "brand_known": brand_known,
                "absent": entry(absent) if absent else None, "only_absent": bool(absent) and set(named) <= set(range(absent[0], absent[1])),
                "close": entry(close) if close else None}

    def _vocabulary(self) -> set[str]:
        """Every word in the names of our products and in the general words."""
        return {w for p in self.products.values() for n in (p["name"], p.get("spoken_hi")) for w in norm(n).split()} | {
            w for words in KINDS.values() for w in norm(words).split()}

    def _choose(self, s: CounterSession, tied: list[dict], item: Item) -> dict:
        """Among products that fit the words equally well ("doodh"): the one this customer buys most often, even if it is
        out of stock. Otherwise one in stock, the pack size that fits the amount best, then the server's order."""
        visits = {m["product_id"]: sum(any(x["product_id"] == m["product_id"] for x in v["items"]) for v in s.visits) for m in tied}
        usual = max(tied, key=lambda m: visits[m["product_id"]])
        if visits[usual["product_id"]]:
            return usual

        def fit(m):
            count, too_big = packs(item.qty, item.unit, m["name"])
            size = SIZE.search(m["name"])
            pieces = int(size[1]) if size and size[2].lower() == "pcs" else 0  # eggs: get the fewest, 2 x 6 for eight
            return m["stock"] <= 0, too_big is not None, count * pieces if too_big or item.unit == "pack" else 0, count

        return min(tied, key=fit)

    # ---------- the bill ----------

    def view(self, s: CounterSession) -> dict | None:
        """The open bill in the shape the page expects."""
        return self._view(s, s.bill) if s.bill else None

    def _view(self, s: CounterSession, bill: dict) -> dict:
        lines = []
        for l in bill["lines"]:
            tag, note = s.tags.get(l["product_id"], (None, None))
            lines.append({**{k: l[k] for k in ("product_id", "name", "qty", "unit_price", "line_total")}, "tag": tag, "note": note})
        return {"bill_id": bill["bill_id"], "status": bill["status"], "customer_name": s.customer.get("name"),
                "total": bill["total"], "lines": lines}

    async def _save(self, s: CounterSession, target: dict[int, int], emit, recheck: bool = False) -> list[dict]:
        """Make the open bill equal to target. Never leaves a second draft. Returns what stock limits changed.
        recheck=True saves the same quantities again, so the billing server limits them to the stock there is now."""
        if not target:
            if s.bill:
                await self._cancel(s, emit)
            return []
        if target == s.qtys() and not recheck:
            emit(Show("bill_updated", {"bill": self.view(s)}))
            return []
        items = [{"product_id": pid, "qty": q} for pid, q in target.items()]
        if s.bill:
            out = await self.call("billing", "update_draft_bill", {"bill_id": s.bill["bill_id"], "items": items})
        else:
            out = await self.call("billing", "create_draft_bill", {"customer_id": s.customer["id"], "items": items})
        if "error" in out:
            if not out.get("adjusted"):
                raise ToolFailed(out["error"])
            await self._cancel(s, emit)  # everything on it sold out meanwhile
            return out["adjusted"]
        s.bill = out
        s.tags = {pid: t for pid, t in s.tags.items() if pid in s.qtys()}
        emit(Show("bill_updated", {"bill": self.view(s)}))
        return out["adjusted"]

    async def _cancel(self, s: CounterSession, emit) -> None:
        if s.bill:
            await self._need("billing", "cancel_draft_bill", {"bill_id": s.bill["bill_id"]})
        s.clear_bill()
        emit(Show("bill_updated", {"bill": None}))

    async def resume(self, session: CounterSession, bill_id: int) -> bool:
        """Put an earlier bill of this customer back on the counter, e.g. after the app restarted. A bill that was confirmed
        but not finished can be resumed too: the next "haan" does what is missing."""
        bill = await self.call("billing", "get_bill", {"bill_id": bill_id})
        if "error" in bill or bill["customer_id"] != session.customer["id"] or not bill["lines"]:
            return False
        session.bill = bill
        return True

    # ---------- confirming ----------

    async def _confirm_turn(self, s: CounterSession, redo: bool, emit) -> None:
        if not s.bill:
            if redo and s.last_order:  # it went through, but the customer did not hear the end
                await self._say_confirmed(s, emit)
            else:
                emit(compose(s.language, [], "already_confirmed" if s.last_order else "no_bill"))
            return
        bill_id = s.bill["bill_id"]
        done = await self._confirm(bill_id)
        if done.get("short"):  # someone else bought it meanwhile: fix the bill and ask again
            limited = await self._save(s, s.qtys(), emit, recheck=True)
            ending = ("total_ask", {"total": Rs(s.bill["total"])}) if s.bill else "anything_else"
            emit(compose(s.language, self._limit_notes(limited), ending))
            return
        if not done.get("ok"):  # the bill stays open: the next "haan" goes on from here
            now = await self.call("billing", "get_bill", {"bill_id": bill_id})
            s.bill = s.bill if "error" in now else now
            emit(compose(s.language, [], "confirm_failed"))
            return
        await self._took_instead(s, {l["product_id"] for l in done["bill"]["lines"]}, dict(s.swaps))
        s.last_order = {"bill": self._view(s, done["bill"]), **{k: done[k] for k in ("stock", "low", "reorders")}}
        s.clear_bill()
        s.usual, s.refused, s.this = None, set(), None  # the history has a new visit
        if s.walk_in and bill_id not in s.unsaved:
            s.unsaved.append(bill_id)
        await self._say_confirmed(s, emit)

    async def _say_confirmed(self, s: CounterSession, emit) -> None:
        s.menu = False
        emit(Show("order_confirmed", s.last_order))
        bill_id, ending = s.last_order["bill"]["bill_id"], ("confirmed", {"total": Rs(s.last_order["bill"]["total"])})
        if s.walk_in and s.customer.get("id") and bill_id in s.unsaved:
            if s.name:
                try:
                    ending = await self._ask_about(s, s.name, bill_id, 0, emit, after="confirmed")
                except ToolFailed:  # the order is confirmed: that is what the customer has to hear
                    log.exception("could not look up a name")
            elif s.asked_name in (None, bill_id):
                s.asked_name = bill_id
                self._name_step(s, "ask", bill_id, emit)
                s.question = None  # a silence does not bring it back
                ending = "name_ask"
        emit(compose(s.language, [], ending))

    # ---------- the name of a new customer ----------

    def _thing(self, word: str) -> bool:
        """Something to buy, sold here or not: "chini", "पेप्सी"."""
        roman = romanise(word)
        if {word, roman} & (ALL_ITEM_WORDS | self._vocabulary()):
            return True
        if names.is_common(word):  # "Sona" is gold too, but not here
            return False
        return find_absent([roman], [word]) is not None or find_rival([roman], [word]) is not None

    async def _read_name(self, s: CounterSession, text: str) -> dict | None:
        """What a sentence says about the customer's name: {yes}, {no}, {name, rest, told (they said that it is their name)},
        {name, no} for "nahi, Ramesh", or {ask} for "naam likh lo". None = nothing. Changes nothing."""
        repeat = self._is_repeat(s, text, "name")
        naming = s.last_turn["before"]["naming"] if repeat else s.naming
        if naming and self._is_repeat(s, text, "confirm"):
            naming = None  # the "haan" that confirmed the order again: its reply was cut off
        stage = naming["stage"] if naming else None
        found = names.told(text, self._thing)
        if stage in ("check", "known") and not naming.get("quiet"):
            if found and not found.rest.strip() or found and names.says_yes(found.rest):  # "haan, mera naam Suresh hai"
                if stage == "check" and names.same(found.name, s.name or found.name):
                    return {"yes": True}
            if names.says_yes(text):
                return {"yes": True}
            if names.says_no(text):
                return {"no": True}
            if name := found.name if found and names.says_no(found.rest) else names.corrected(text, self._thing):
                return {"no": True, "name": name}
        elif stage in ("ask", "full", "type") and not naming.get("quiet"):
            if stage == "ask" and names.plain_yes(text):
                return {"yes": True}
            if names.says_no(text):
                return {"no": True}
        if found:
            return {"name": found.name, "rest": found.rest, "told": True}
        if names.about_the_name(text):
            return {"ask": True}
        if stage in ("ask", "check", "known", "full") and (bare := names.alone(text, self._thing)):
            name, doubtful = bare
            if doubtful:  # "chini lal", or something to buy after all
                hit = await self._need("inventory", "search_products", {"query": text, "limit": 1})
                words = norm(text).split()
                roman = [romanise(w) for w in words]
                if hit["matches"] and not hit.get("unknown") or find_absent(roman, words) or find_rival(roman, words):
                    return None
            return {"yes": True} if stage == "check" and s.name and names.same(name, s.name) else {"name": name}
        return None

    def _name_step(self, s: CounterSession, stage: str, bill_id: int | None, emit, name: dict | None = None, nos: int = 0, known: dict | None = None) -> None:
        """Her next question about the name. The page has a field for it, but only after an order."""
        s.naming = {"stage": stage, "bill_id": bill_id, "nos": nos, "known": known}
        if bill_id is not None:
            self._show_name(stage, bill_id, emit, first_name(known["name"]) if known else name["name"] if name else "")

    @staticmethod
    def _show_name(state: str, bill_id: int, emit, name: str = "", customer: dict | None = None) -> None:
        emit(Show("name_step", {"state": state, "bill_id": bill_id, "name": name, "customer": customer}))

    async def _ask_about(self, s: CounterSession, name: dict, bill_id: int | None, nos: int, emit, after: str = "name") -> tuple[str, dict]:
        """"Suresh ji, sahi hai?", or "Ek Suresh pehle aa chuke hain. Aap wahi hain?". Returns the ending. Before the order
        (bill_id None) a name that nobody has is just kept."""
        s.name = name
        found = await self._need("customer_memory", "find_by_name",
                                 {"name": name["name"], "spoken_hi": name["spoken"] or "", "seen_by": seen_by(s.device)})
        known = next((c for c in found["customers"] if c["customer_id"] not in s.not_them), None)
        if known:
            self._name_step(s, "known", bill_id, emit, known=known, nos=nos)
            values = {"name": Name(known)}
            s.question = compose(s.language, [], ("name_known", values))
            return ("confirmed_known" if after == "confirmed" else "name_known"), values
        if bill_id is None:
            return "name_kept", {"name": self._called(name)}
        self._name_step(s, "check", bill_id, emit, name=name, nos=nos)
        s.question = compose(s.language, [], ("name_check", {"name": FullName(name)}))
        return ("confirmed_name" if after == "confirmed" else "name_check"), {"name": FullName(name)}

    @staticmethod
    def _called(name: dict) -> Name:
        """The first name of somebody who is not saved."""
        return Name({"name": name["name"], "spoken_hi": StoreEngine._spoken_first(name)})

    @staticmethod
    def _spoken_first(name: dict) -> str | None:
        """The first name in Devanagari, as customers.spoken_hi keeps it."""
        if not name.get("spoken"):
            return None
        return name["spoken"].split()[0] if first_name(name["name"]) != name["name"] else name["spoken"]

    async def _name_turn(self, s: CounterSession, told: dict, before: dict, emit) -> None:
        """A sentence that is only about the name."""
        naming = before["naming"] or {"stage": None, "bill_id": None, "nos": 0, "known": None}
        s.name = before["name"]  # a repeat starts from here
        stage, bill_id, nos = naming["stage"], naming["bill_id"], naming["nos"]
        name = told.get("name")
        if told.get("no") and stage in ("check", "known"):
            if stage == "known":
                s.not_them.add(naming["known"]["customer_id"])
            else:
                nos += 1
            if stage == "check" and nos > 1:  # wrong twice: speech does not get this name
                s.name = name
                ending = "name_type"
                self._name_step(s, "type", bill_id, emit, name=name, nos=nos)
            elif name:
                ending = await self._ask_about(s, name, bill_id, nos, emit)
            else:
                ending = "name_full" if stage == "known" else "name_again"
                s.name = s.name if stage == "known" else None
                self._name_step(s, "full" if stage == "known" else "ask", bill_id, emit, nos=nos)
                s.question = compose(s.language, [], ending)
        elif told.get("no"):
            ending = self._no_name(s, bill_id, emit)
        elif told.get("yes") and stage == "ask":
            s.naming, ending = {**naming, "quiet": False}, "name_please"
        elif told.get("ask"):  # "naam likh lo"
            if s.walk_in:
                self._name_step(s, "ask", s.unsaved[-1] if s.unsaved and not s.bill else None, emit)
            ending = "name_please" if s.walk_in else ("name_kept", {"name": Name(s.customer)})
        elif told.get("yes") and stage == "known":
            ending = await self._become(s, naming["known"], emit)
        elif told.get("yes"):
            ending = await self._save_name(s, s.name, emit, bill_id)
        elif not s.walk_in and before["naming"] is None:  # we know who they are: a name is still not a product
            ending = "name_kept", {"name": Name(s.customer) if names.same({"name": first_name(name["name"])}, {"name": first_name(s.customer["name"])}) else self._called(name)}
        elif stage == "type":
            s.name, ending = name, "name_look"
            self._name_step(s, "type", bill_id, emit, name=name, nos=nos)
        else:
            after_order = bill_id or (s.unsaved[-1] if s.unsaved and not s.bill else None)
            ending = await self._ask_about(s, name, after_order, nos, emit)
        emit(ending if isinstance(ending, Say) else compose(s.language, [], ending))

    def _no_name(self, s: CounterSession, bill_id: int | None, emit) -> tuple[str, dict] | str:
        """"nahi", "No thanks": fine, and she does not ask again. Before the order the name they said is still kept."""
        s.naming = None
        if bill_id is None:
            return ("name_kept", {"name": self._called(s.name)}) if s.name else "as_you_like"
        s.name, s.asked_name = None, bill_id
        self._show_name("closed", bill_id, emit)
        return "as_you_like"

    async def _save_name(self, s: CounterSession, name: dict, emit, bill_id: int) -> tuple[str, dict] | str:
        """A new customer. Once per bill and name, so the same Save twice is one customer."""
        made = await self._need("customer_memory", "create_customer", {
            "name": name["name"], "spoken_hi": self._spoken_first(name) or "", "bill_id": bill_id, "added_by": s.device or "nobody"})
        return await self._become(s, made, emit)

    async def _become(self, s: CounterSession, customer: dict, emit) -> tuple[str, dict] | str | Say:
        """This session is that customer's from now on, with every order made in it. Safe to repeat."""
        for bill_id in [*s.unsaved, *([s.bill["bill_id"]] if s.bill else [])]:
            await self._need("customer_memory", "assign_bill", {"bill_id": bill_id, "customer_id": customer["customer_id"]})
        last = s.unsaved[-1] if s.unsaved else s.last_order["bill"]["bill_id"] if s.last_order else None
        s.customer = {"id": customer["customer_id"], "name": customer["name"], "spoken_hi": customer.get("spoken_hi"), "walk_in": False}
        s.unsaved, s.name, s.naming, s.question = [], None, None, None
        if s.last_order:
            s.last_order = {**s.last_order, "bill": {**s.last_order["bill"], "customer_name": customer["name"]}}
        s.usual = None
        await self._load_history(s)
        self._show_name("saved", last or 0, emit, customer["name"], {"id": customer["customer_id"], "name": customer["name"]})
        if s.bill:
            emit(Show("bill_updated", {"bill": self.view(s)}))
            return "welcome_open", {"name": Name(s.customer), "total": Rs(s.bill["total"])}
        if s.last_order:
            return "name_saved", {"name": Name(s.customer)}
        return await self._hello(s)

    async def _confirm(self, bill_id: int) -> dict:
        """One task per bill. A repeated confirm awaits the same task; only a failed one is started again."""
        task = self._confirms.get(bill_id)
        if task is None or (task.done() and (task.cancelled() or task.exception() or not task.result().get("ok"))):
            task = self._confirms[bill_id] = asyncio.create_task(self._run_confirm(bill_id))
        return await asyncio.shield(task)

    async def _run_confirm(self, bill_id: int) -> dict:
        """Every step happens once per bill on the server side, so running this again finishes what is missing.
        Returns {ok, bill, stock, low, reorders}, {short: true} or {error}."""
        try:
            async with self._stock_lock:
                bill = await self._need("billing", "get_bill", {"bill_id": bill_id})
                if bill["status"] == "draft":
                    ids = [l["product_id"] for l in bill["lines"]]
                    stock = {i["product_id"]: i["stock"] for i in
                             (await self._need("inventory", "check_stock", {"product_ids": ids}))["items"]}
                    if any(l["qty"] > stock.get(l["product_id"], 0) for l in bill["lines"]):
                        return {"short": True}
                bill = await self._need("billing", "confirm_bill", {"bill_id": bill_id})
                items = bill["items"]
                taken = await self._need("inventory", "deduct_stock", {
                    "bill_id": bill_id, "items": [{"product_id": i["product_id"], "qty": i["qty"]} for i in items]})
            await self._need("customer_memory", "record_purchase",
                             {"customer_id": bill["customer_id"], "bill_id": bill_id, "items": items})
            sold = {i["product_id"] for i in items}
            low = [r for r in (await self._need("inventory", "get_low_stock", {}))["items"]
                   if r["product_id"] in sold or r["stock"] == 0]
            drafts = []
            if low:
                drafts = (await self._need("supplier", "draft_reorder_message",
                                           {"bill_id": bill_id, "product_ids": [r["product_id"] for r in low]}))["drafts"]
            return {"ok": True, "bill": bill, "stock": taken["updated"], "low": low, "reorders": drafts}
        except ToolFailed as e:
            return {"error": str(e)}

    # ---------- buttons on the page: no model, no parsing ----------

    async def _button(self, s: CounterSession, bill_id: int, work, copy: bool) -> list[Event]:
        """work(emit, offer): offer = what she had offered when the button was pressed."""
        events: list[Event] = []
        s.last_used = time.monotonic()

        def emit(event: Event) -> None:
            _deliver(s, event, events.append, copy)

        async def run():
            async with s.lock, self.working():
                _turn.set(_Turn(s, emit))
                if bill_id != 0 and (not s.bill or s.bill["bill_id"] != bill_id):  # an old page: just show it the current bill
                    emit(Show("bill_updated", {"bill": self.view(s)}))
                    return
                offer = s.offer
                s.noes = 0
                s.last_turn = None  # the customer saw the bill and changed it: nothing to redo
                s.offer, s.question, s.last_say, s.naming = [], None, None, None  # the next "haan" is about the bill again
                try:
                    await work(emit, offer)
                except ToolFailed:
                    emit(Show("bill_updated", {"bill": self.view(s)}))
                    emit(compose(s.language, [], "error"))

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        await asyncio.shield(task)
        return events

    async def set_qty(self, session: CounterSession, bill_id: int, product_id: int, qty: int, copy: bool = False) -> list[Event]:
        """Returns the events to show; a Say only if stock limited the quantity or the change failed.
        A product that is not on the bill is added. bill_id 0 = the bill that is open now, or a new one: a tap on the shelf."""
        async def work(emit, offer):
            target = session.qtys()
            asked = next((o for o in offer if o.get("choose") and o["product_id"] == product_id), {})
            new = target if bill_id == 0 and product_id not in target and qty == 1 else None
            if product_id in self.products:
                session.this = product_id
            if product_id in target or (product_id in self.products and qty > 0):
                if qty > 0:
                    replaced = asked.get("replaces") if new is not None else None
                    if replaced in target:  # "yeh nahi, monaco biscuit de do", and then a tap on another one
                        del target[replaced]
                        session.tags.pop(replaced, None)
                    target[product_id] = asked.get("qty") or qty if new is not None else qty  # a tap is also an answer to "Kaun sa doon?"
                    session.last_product = product_id
                else:
                    del target[product_id]
            limited = await self._save(session, target, emit)
            if limited:
                ending = ("total_ask", {"total": Rs(session.bill["total"])}) if session.bill else "bill_empty"
                emit(compose(session.language, self._limit_notes(limited), ending))

        return await self._button(session, bill_id, work, copy)

    async def remove_item(self, session: CounterSession, bill_id: int, product_id: int, copy: bool = False) -> list[Event]:
        return await self.set_qty(session, bill_id, product_id, 0, copy)

    async def cancel_bill(self, session: CounterSession, bill_id: int, copy: bool = False) -> list[Event]:
        async def work(emit, offer):
            await self._cancel(session, emit)
            session.this = None

        return await self._button(session, bill_id, work, copy)

    async def set_name(self, session: CounterSession, bill_id: int, name: str, copy: bool = False) -> list[Event]:
        """Save, under "What just happened". A name we know is asked about first."""
        async def work(emit, naming):
            typed = names.typed(name)
            if not typed:
                session.naming = naming
                emit(compose(session.language, [], "name_bad"))
                return
            if session.name and names.same(typed, session.name):  # as she heard it: she knows how to say it too
                typed = session.name
            ending = await self._ask_about(session, typed, None, naming["nos"] if naming else 0, emit)
            if ending[0] == "name_known":  # the page has to show the question
                self._name_step(session, "known", bill_id, emit, known=session.naming["known"])
            else:
                ending = await self._save_name(session, typed, emit, bill_id)
            emit(compose(session.language, [], ending))

        return await self._name_button(session, bill_id, work, copy)

    async def known_name(self, session: CounterSession, bill_id: int, yes: bool, copy: bool = False) -> list[Event]:
        """The two buttons under "Ek Suresh pehle aa chuke hain. Aap wahi hain?"."""
        async def work(emit, naming):
            if naming and naming["stage"] == "known":
                session.naming = naming
                await self._name_turn(session, {"yes": True} if yes else {"no": True}, session.snapshot(), emit)
            else:  # an old page
                self._name_step(session, "ask", bill_id, emit, name=session.name)

        return await self._name_button(session, bill_id, work, copy)

    async def skip_name(self, session: CounterSession, bill_id: int, copy: bool = False) -> list[Event]:
        async def work(emit, naming):
            emit(compose(session.language, [], self._no_name(session, bill_id, emit)))

        return await self._name_button(session, bill_id, work, copy)

    async def _name_button(self, s: CounterSession, bill_id: int, work, copy: bool) -> list[Event]:
        """work(emit, naming) for a bill of this session that is still nobody's. Otherwise only what is true now is shown."""
        async def check(emit, offer):
            if bill_id in s.unsaved and s.walk_in:
                try:
                    await work(emit, naming)
                except ToolFailed:
                    s.naming = naming  # Save or "haan" can try again
                    raise
            elif s.walk_in:
                self._show_name("closed", bill_id, emit)
            else:  # Save twice
                self._show_name("saved", bill_id, emit, s.customer["name"], {"id": s.customer["id"], "name": s.customer["name"]})

        naming = s.naming
        return await self._button(s, 0, check, copy)
