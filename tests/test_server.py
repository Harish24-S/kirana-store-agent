"""The web server with a parser that never uses a model, real MCP servers and a temp DB. Nothing here leaves this computer."""
import asyncio
import json
import logging
import time

import httpx
import pytest
import websockets
from fastapi.testclient import TestClient
from loguru import logger as loguru_logger
from seed import seed
from test_brain import call
from test_engine import DEMO, GOOD_DAY, MAGGI, MOTHER, FakeParser, one, stock

from agent import engine as E
from server import main as M

pytestmark = pytest.mark.usefixtures("db")
SECRET = "sk_very_secret"
VOICE = {"VOQALIZE_AGENT_ID": "agent-1", "VOQALIZE_AGENT_SECRET": SECRET, "VOQALIZE_CORTEX_URL": "ws://127.0.0.1:1"}


@pytest.fixture(autouse=True)
def plain_env(monkeypatch, tmp_path):
    """The owner's .env must not change what the tests see, and no test may reach Voqalize."""
    for name in (*VOICE, "DEMO_KEY", "RESET_ON_START", "BEHIND_PROXY", "VOICE_SCRIPT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(M, "WEB", tmp_path / "dist")


@pytest.fixture
def client(plain_env):
    with TestClient(M.create_app(FakeParser()), raise_server_exceptions=False) as c:
        yield c


def start(client, customer_id=1, **kw) -> str:
    r = client.post("/api/session", json={"customer_id": customer_id, **kw})
    assert r.status_code == 200, r.text
    return r.json()["session_id"]


def say(client, sid, text) -> dict:
    r = client.post("/api/turn", json={"session_id": sid, "text": text})
    assert r.status_code == 200, r.text
    return r.json()


def shown(body) -> list[tuple[str, dict]]:
    return [(a["command"], a["payload"]) for a in body["actions"] if a["command"] != "tool_called"]


def failed(r, status, code):
    assert (r.status_code, r.json()["error"]) == (status, code), r.text
    assert set(r.json()) == {"error", "message"} and 5 < len(r.json()["message"]) < 120
    return True


# ---------- start, bootstrap, session ----------

def test_bootstrap_without_voice_and_without_phone_numbers(client):
    assert client.get("/healthz").json() == {"ok": True, "voice": "off"}
    r = client.get("/api/bootstrap")
    data = r.json()
    rohan, walk_in = data["customers"][0], data["customers"][-1]
    assert (rohan["id"], rohan["name"], rohan["type"]) == (1, "Rohan Sharma", "regular")
    assert rohan["last_visit"] and "Maggi Noodles" in rohan["usual_items"]
    assert walk_in == {"id": 0, "name": "Walk-in", "type": "new", "last_visit": None, "usual_items": []}
    assert len(data["customers"]) == 7 and len(data["products"]) == 34 and data["voice"] is False
    assert data["products"][0] == {"id": 1, "name": MAGGI, "label": "Maggi Noodles", "category": "noodles", "price": 14, "stock": 5}
    assert "phone" not in r.text and "+91" not in r.text and "98100" not in r.text
    assert failed(client.post("/api/voice/start", json={"session_id": start(client)}), 503, "voice_off")


def test_session_greets_like_a_call(client):
    body = client.post("/api/session", json={"customer_id": 1}).json()
    assert body["say"]["voice"] == "नमस्ते रोहन जी! हमेशा वाली मैगी दूँ, या कुछ और?"
    assert shown(body) == [("caption", {"who": "agent", "text": body["say"]["screen"]})]
    assert "Hello Priya" in client.post("/api/session", json={"customer_id": 2, "lang": "en"}).json()["say"]["screen"]
    assert client.post("/api/session", json={"customer_id": 0}).json()["say"]["screen"].startswith("Namaste ji")
    assert failed(client.post("/api/session", json={"customer_id": 999}), 404, "unknown_customer")


def test_sessions_expire_and_are_limited(client, monkeypatch):
    sid = start(client)
    sessions = client.app.state.engine.sessions
    sessions[sid].last_used -= E.SESSION_TTL - 5
    say(client, sid, "namaste")  # using it starts the 30 minutes again
    sessions[sid].last_used -= E.SESSION_TTL + 1
    assert failed(client.post("/api/turn", json={"session_id": sid, "text": "haan"}), 404, "session_gone") and not sessions
    monkeypatch.setattr(E, "MAX_SESSIONS", 3)
    a, b, c = (start(client) for _ in range(3))
    say(client, a, "namaste")
    d = start(client)
    assert set(sessions) == {a, c, d}  # b was unused for longest


# ---------- the demo by typing ----------

def test_demo_order_then_confirm(client, pid, caplog):
    caplog.set_level(logging.INFO, "agent.engine")
    sid = start(client)
    body = say(client, sid, DEMO)
    assert set(body) == {"say", "actions", "ms"} and isinstance(body["ms"], int)
    assert body["say"]["voice"] == "अमूल दूध खत्म है, मदर डेयरी दूध डाल दिया। कुल पचासी रुपये, पक्का कर दूँ?"
    bill = shown(body)[-2][1]["bill"]
    assert bill["total"] == 85 and [(l["name"], l["qty"], l["tag"]) for l in bill["lines"]] == [
        (MAGGI, 2, "usual"), (MOTHER, 1, "substitute"), (GOOD_DAY, 1, "last_time")]
    assert caplog.messages[-1].startswith(f"turn session={sid[:8]} intent=order parse_ms=")
    assert "total_ms=" in caplog.messages[-1] and sid not in caplog.text and "Bhaiya" not in caplog.text

    body = say(client, sid, "haan, kar do")
    assert [a for a, _ in shown(body)] == ["caption", "order_confirmed", "caption"]
    assert {r["supplier"] for r in shown(body)[1][1]["reorders"]} == {"Gupta Distributors", "Sharma Dairy"}
    text = json.dumps(body)
    assert "phone" not in text and "98110" not in text and "https://wa.me/?text=Namaste" in text
    assert stock(MAGGI) == 3 and "intent=confirm" in caplog.messages[-1]


def test_typed_and_voice_give_the_same_actions(pid):
    """The demo, a change, a closing word and the confirm: same order, same payloads, same words."""
    sentences = [DEMO, "ek aur maggi", "bas", "haan, kar do", "haan"]

    async def story(c, _):
        out = []
        for text in sentences:
            before = len(c.d.ui_commands)
            words, _ = await c.say(text)
            out.append((words, [(x["command"], x["payload"]) for x in c.d.ui_commands[before:]]))
        return out

    def comparable(turns):
        """Times and ids differ, and tools that run side by side may finish in any order."""
        out = []
        for words, actions in turns:
            tools = sorted((p["server"], p["tool"], p["ok"]) for a, p in actions if a == "tool_called")
            out.append((words, tools, [x for x in actions if x[0] != "tool_called"]))
        return json.loads(json.dumps(out))

    voice = comparable(call(story, {"customer_id": 1}))
    seed(reset=True)
    with TestClient(M.create_app(FakeParser())) as client:
        sid = start(client)
        typed = comparable([(b["say"]["voice"], [(a["command"], a["payload"]) for a in b["actions"]])
                            for b in (say(client, sid, text) for text in sentences)])
    assert typed == voice and "order_confirmed" in json.dumps(typed)


def test_taps(client, pid):
    sid = start(client)
    bill_id = shown(say(client, sid, DEMO))[-2][1]["bill"]["bill_id"]

    def tap(event, **payload):
        r = client.post("/api/tap", json={"session_id": sid, "event": event, "payload": {"bill_id": bill_id, **payload}})
        assert r.status_code == 200 and set(r.json()) == {"actions"}, r.text
        return shown(r.json())

    (update,) = tap("qty_set", product_id=pid(MAGGI), qty=3)
    assert update[0] == "bill_updated" and update[1]["bill"]["total"] == 99
    limited = tap("qty_set", product_id=pid(MAGGI), qty=9)
    assert [a for a, _ in limited] == ["bill_updated", "caption"] and "sirf 5" in limited[1][1]["text"]
    assert len(tap("item_removed", product_id=pid(MAGGI))[0][1]["bill"]["lines"]) == 2
    assert tap("bill_cancelled") == [("bill_updated", {"bill": None})]
    for event, payload in [("confirm", {}), ("qty_set", {"bill_id": bill_id}), ("qty_set", {"bill_id": "x", "product_id": 1, "qty": 1})]:
        assert failed(client.post("/api/tap", json={"session_id": sid, "event": event, "payload": payload}), 422, "bad_request")


def test_a_tap_on_the_shelf_adds_a_product(client, pid):
    """bill_id 0 = the open bill, or a new one."""
    sid = start(client)

    def tap(product, qty, bill_id=0):
        r = client.post("/api/tap", json={"session_id": sid, "event": "qty_set", "payload": {"bill_id": bill_id, "product_id": product, "qty": qty}})
        assert r.status_code == 200, r.text
        return [(a, p) for a, p in shown(r.json()) if a != "item_focus"]

    first = tap(pid(MAGGI), 1)[-1][1]["bill"]
    assert first["total"] == 14
    both = tap(pid(GOOD_DAY), 1)[-1][1]["bill"]
    assert both["bill_id"] == first["bill_id"] and both["total"] == 44
    limited = tap(pid(MAGGI), 9)
    assert [a for a, _ in limited] == ["bill_updated", "caption"] and "sirf 5" in limited[1][1]["text"]
    assert tap(99999, 1)[-1][1]["bill"]["total"] == 100  # a product that does not exist changes nothing
    assert shown(say(client, sid, "haan, kar do"))[-2][0] == "order_confirmed"


def test_typing_works_while_a_call_has_the_session(client, pid):
    """Also when a call was cut off and never said goodbye: the page gets the actions from the answer to its own request."""
    sid, on_voice_page = start(client), []
    client.app.state.engine.sessions[sid].on_show = lambda show: on_voice_page.append(show.action)
    names = [a for a, _ in shown(say(client, sid, "do maggi dena"))]
    assert names == ["caption", "item_focus", "bill_updated", "caption"]
    assert [a for a in on_voice_page if a != "tool_called"] == ["item_focus", "bill_updated"]


def test_a_question_then_yes_then_the_confirm_button(client):
    sid = start(client)
    say(client, sid, "do maggi dena")
    body = say(client, sid, "how much is the bread")
    assert [a for a, _ in shown(body)] == ["caption", "item_focus", "caption"]
    assert shown(say(client, sid, "haan"))[-2][1]["bill"]["total"] == 68
    say(client, sid, "bread hai kya")  # with an offer open, the button still confirms the bill
    assert "order_confirmed" in [a for a, _ in shown(say(client, sid, "haan, confirm kar do"))]


def test_a_request_that_was_dropped_can_be_sent_again(client):
    sid = start(client)
    body = json.dumps({"session_id": sid, "text": "do maggi dena"}).encode()

    async def send_and_hang_up():
        messages = [{"type": "http.request", "body": body, "more_body": False}]

        async def receive():
            return messages.pop() if messages else {"type": "http.disconnect"}

        async def send(message):
            pass

        await client.app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "path": "/api/turn",
                          "raw_path": b"/api/turn", "query_string": b"", "root_path": "", "scheme": "http", "client": ("test", 1),
                          "server": ("test", 80), "state": {}, "headers": [(b"content-type", b"application/json"),
                                                                          (b"content-length", str(len(body)).encode())]}, receive, send)

    client.portal.call(send_and_hang_up)
    assert client.app.state.engine.sessions[sid].qtys() == {1: 2}
    assert shown(say(client, sid, "do maggi dena"))[-2][1]["bill"]["lines"][0]["qty"] == 2


# ---------- voice ----------

def voqalize(client, answer):
    """Voice is connected, and answer(request) is Voqalize."""
    client.app.state.voice.status = "connected"
    client.app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(answer))


def test_voice_start_ok(client, monkeypatch):
    for name, value in VOICE.items():
        monkeypatch.setenv(name, value)
    seen, reply = [], b'{"webrtc_request_params": {"endpoint": "https://x/webrtc",  "headers": {"Authorization": "Bearer t"}}, "session_id": "v1"}'

    def answer(request):
        seen.append(request)
        return httpx.Response(201, content=reply, headers={"content-type": "application/json"})

    voqalize(client, answer)
    sid = start(client, 2, lang="en")
    r = client.post("/api/voice/start", json={"session_id": sid})
    assert r.status_code == 201 and r.content == reply  # unchanged, to the byte
    assert str(seen[0].url) == M.CONNECT_URL and seen[0].headers["authorization"] == f"Bearer {SECRET}"
    assert json.loads(seen[0].content) == {"agent_id": "agent-1", "init": {"session_id": sid, "customer_id": 2, "lang": "en"}}
    assert client.get("/api/bootstrap").json()["voice"] is True
    assert failed(client.post("/api/voice/start", json={"session_id": "nope"}), 404, "session_gone")
    client.post("/api/voice/start", json={"session_id": sid, "lang": "hi"})  # the switch on the page was changed
    assert json.loads(seen[-1].content)["init"] == {"session_id": sid, "customer_id": 2, "lang": "hi"}
    for _ in range(18):
        client.post("/api/voice/start", json={"session_id": sid})
    r = client.post("/api/voice/start", json={"session_id": sid})
    assert failed(r, 429, "too_many") and 500 < int(r.headers["retry-after"]) <= 601


@pytest.mark.parametrize("status,error,call_open,expected", [
    (429, {"code": "rate_limited", "message": "Too many requests"}, False, "busy"),
    (409, {"code": "x", "message": "Concurrent session limit reached"}, False, "busy"),
    (403, {"code": "plan_limit", "message": "Upgrade"}, True, "busy"),
    (409, {"code": "agent_archived", "message": "The agent is archived"}, False, "failed"),
    (422, {"code": "validation_error", "message": f"secret detail {SECRET}"}, True, "failed"),
    (500, None, False, "failed"),
    ("timeout", None, False, "failed"),
])
def test_voice_start_refused(client, monkeypatch, status, error, call_open, expected):
    for name, value in VOICE.items():
        monkeypatch.setenv(name, value)

    def answer(request):
        if status == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(status, json={"error": error}) if error else httpx.Response(status, text="<html>oops")

    voqalize(client, answer)
    sid = start(client)
    if call_open:
        client.app.state.engine.sessions[start(client, 2)].on_show = lambda show: None
    r = client.post("/api/voice/start", json={"session_id": sid})
    assert failed(r, {"busy": 409, "failed": 502}[expected], expected) and SECRET not in r.text and "oops" not in r.text
    assert say(client, sid, "ek maggi dena")["say"]["screen"]  # typing goes on


def test_asking_again_while_the_line_is_busy_costs_nothing(client, monkeypatch):
    for name, value in VOICE.items():
        monkeypatch.setenv(name, value)
    voqalize(client, lambda request: httpx.Response(429, json={"error": {"code": "busy", "message": "x"}}))
    sid = start(client)
    for _ in range(25):
        assert failed(client.post("/api/voice/start", json={"session_id": sid}), 409, "busy")


def test_voice_connection_comes_and_goes(monkeypatch, capsys):
    """The real serve() against a WebSocket server here: it refuses the key, then accepts, then goes away, then is back."""
    monkeypatch.setattr(M, "VOICE_RETRY_SECONDS", 0.05)

    async def story():
        phase, sockets = ["refuse"], []

        async def accept(ws):
            sockets.append(ws)
            await ws.wait_closed()

        def gate(connection, request):
            return connection.respond(401, "no") if phase[0] == "refuse" else None

        async def until(status):
            for _ in range(300):
                if voice.status == status:
                    return
                await asyncio.sleep(0.01)
            raise AssertionError(f"{voice.status}, not {status}")

        async with websockets.serve(accept, "127.0.0.1", 0, process_request=gate) as server:
            for name, value in {**VOICE, "VOQALIZE_CORTEX_URL": f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"}.items():
                monkeypatch.setenv(name, value)
            M.setup_logging()
            voice = M.Voice(None)
            task = asyncio.create_task(voice.run())
            await asyncio.sleep(0.3)
            assert voice.status == "retrying" and not task.done()
            phase[0] = "accept"
            await until("connected")
            phase[0] = "refuse"
            await sockets[0].close(1011)
            await until("retrying")
            phase[0] = "accept"
            await until("connected")
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            assert voice.status == "off"

    asyncio.run(story())
    assert SECRET not in "".join(capsys.readouterr())


def test_a_voice_failure_never_takes_the_site_down(monkeypatch):
    for name, value in VOICE.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(M, "VOICE_RETRY_SECONDS", 0.01)
    starts = []

    async def broken(*a, **kw):
        starts.append(kw["api_key"])
        if len(starts) % 2:
            raise RuntimeError("boom")

    monkeypatch.setattr(M, "serve", broken)
    with TestClient(M.create_app(FakeParser())) as client:
        deadline = time.monotonic() + 5
        while len(starts) < 4 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(starts) >= 4 and client.get("/healthz").json() == {"ok": True, "voice": "retrying"}
        assert say(client, start(client), "ek maggi dena")["actions"]


def test_tracebacks_in_the_log_do_not_show_values(monkeypatch, capsys):
    M.setup_logging()
    key = "sk_" + "in_a_variable"
    try:
        raise RuntimeError("boom") if key else None
    except RuntimeError:
        loguru_logger.exception("failed")
    text = "".join(capsys.readouterr())
    assert "boom" in text and "sk_in_a_variable" not in text


# ---------- limits and bad input ----------

def test_rate_limit_per_address(client, monkeypatch):
    sid = start(client)

    def turn(**headers):
        return client.post("/api/turn", json={"session_id": "gone" if headers else sid, "text": "haan"}, headers=headers).status_code

    assert [turn() for _ in range(30)] == [200] * 30
    r = client.post("/api/turn", json={"session_id": sid, "text": "haan"})
    assert failed(r, 429, "too_many") and 1 <= int(r.headers["retry-after"]) <= 61
    assert turn(**{"X-Forwarded-For": "1.1.1.1"}) == 429  # not believed
    monkeypatch.setenv("BEHIND_PROXY", "1")
    assert turn(**{"X-Forwarded-For": "1.1.1.1"}) == 404
    codes = [turn(**{"X-Forwarded-For": f"9.9.9.{i}, 2.2.2.2"}) for i in range(31)]  # the invented part changes nothing
    assert codes == [404] * 30 + [429]


def test_bad_input(client):
    sid = start(client)
    turns = [({"session_id": sid, "text": "x" * 301}, 422, "text_too_long"), ({"session_id": sid, "text": "  "}, 422, "bad_request"),
             ({"session_id": sid}, 422, "bad_request"), ({"session_id": 5, "text": "haan"}, 422, "bad_request"),
             ({"session_id": "nope", "text": "haan"}, 404, "session_gone"), ({"session_id": sid, "text": "x" * 20000}, 413, "too_large")]
    for body, status, code in turns:
        assert failed(client.post("/api/turn", json=body), status, code)
    assert say(client, sid, "x" * 300)["say"]["screen"]
    for raw in (b"{", b"[]", b'{"session_id": "a", "text": "\\ud800"}', b"\xff"):
        assert failed(client.post("/api/turn", content=raw, headers={"content-type": "application/json"}), 422, "bad_request")
    assert failed(client.post("/api/turn", content=iter([b"{}"])), 413, "too_large")  # chunked: size unknown
    for customer in ("x", -1, None, 1.5, 10**30):
        assert failed(client.post("/api/session", json={"customer_id": customer}), 422, "bad_request")
    assert failed(client.post("/api/session", json={"customer_id": 1, "lang": "fr"}), 422, "bad_request")
    assert failed(client.get("/api/store/sales"), 404, "not_found")
    assert failed(client.get("/api/nothing"), 404, "not_found") and failed(client.get("/api/turn"), 404, "not_found")
    assert failed(client.post("/other"), 405, "not_allowed")


def test_an_unexpected_error_says_nothing_about_itself(client, monkeypatch):
    sid = start(client)
    monkeypatch.setattr(client.app.state.engine, "find_session", lambda sid: 1 / 0)
    r = client.post("/api/turn", json={"session_id": sid, "text": "haan"})
    assert failed(r, 500, "server_error") and "division" not in r.text and ".py" not in r.text


# ---------- reset ----------

def test_reset_needs_the_key_and_the_next_order_really_counts(client, monkeypatch):
    assert failed(client.post("/api/reset", headers={"X-Demo-Key": ""}), 403, "forbidden")  # no DEMO_KEY set: never
    monkeypatch.setenv("DEMO_KEY", "pässword")
    assert failed(client.post("/api/reset"), 403, "forbidden")
    assert failed(client.post("/api/reset", headers={"X-Demo-Key": "wrong"}), 403, "forbidden")
    sid, other = start(client), start(client, 2)
    for _ in range(2):  # bill ids start again after a reset, so the second round has the same ids
        say(client, sid, DEMO)
        assert "order_confirmed" in [a for a, _ in shown(say(client, sid, "haan"))]
        assert stock(MAGGI) == 3
        say(client, other, "ek bread dena")
        assert client.post("/api/reset", headers={"X-Demo-Key": "pässword".encode()}).json() == {"ok": True}
        assert stock(MAGGI) == 5 and one("SELECT COUNT(*) FROM reorder_drafts") == 0
        assert "khula nahi" in say(client, other, "haan")["say"]["screen"]  # the old bill is gone


def test_reset_waits_for_a_running_turn_and_the_next_one_waits_for_it():
    async def story():
        parser = FakeParser()
        async with E.StoreEngine(parser) as engine:
            s, log = await engine.open_session(1), []
            parser.gate = asyncio.Event()

            async def turn(name):
                assert [e async for e in engine.handle(s, "do maggi dena")]
                log.append((name, s.qtys()))

            first = asyncio.create_task(turn("first"))
            await asyncio.sleep(0.05)
            reset = asyncio.create_task(engine.reset(lambda: (log.append("reset"), seed(reset=True))))
            await asyncio.sleep(0.05)
            assert log == [] and not reset.done()
            second = asyncio.create_task(turn("second"))
            parser.gate.set()
            await asyncio.wait_for(asyncio.gather(first, reset, second), 10)
            assert log == [("first", {1: 2}), "reset", ("second", {1: 2})]

    asyncio.run(story())


def test_reset_on_start(monkeypatch):
    from common.db import get_conn

    def started_stock():
        with get_conn() as conn:
            conn.execute("UPDATE products SET stock = 1 WHERE id = 1")
        with TestClient(M.create_app(FakeParser())) as client:
            return client.get("/api/bootstrap").json()["products"][0]["stock"]

    assert started_stock() == 1
    monkeypatch.setenv("RESET_ON_START", "1")
    assert started_stock() == 5


# ---------- the page ----------

def test_page(client):
    r = client.get("/")
    assert r.status_code == 503 and "not built yet" in r.text and str(M.ROOT) not in r.text
    (M.WEB / "assets").mkdir(parents=True)
    (M.WEB / "index.html").write_text("<p>shop")
    (M.WEB / "icon.svg").write_text("<svg/>")
    (M.WEB / "assets" / "index-a1b2.js").write_text("1")
    (M.WEB.parent / "secret.txt").write_text("secret")
    for path in ("/", "/store", "/index.html", "/docs", "/..%2fsecret.txt", "/%00", "/" + "x" * 3000):
        r = client.get(path)
        assert (r.status_code, r.text, r.headers["cache-control"]) == (200, "<p>shop", "no-cache"), path
    r = client.get("/assets/index-a1b2.js")
    assert r.text == "1" and "immutable" in r.headers["cache-control"] and "max-age=31536000" in r.headers["cache-control"]
    assert client.get("/icon.svg").headers["cache-control"] == "no-cache" and client.head("/").status_code == 200
    assert failed(client.get("/assets/old-9999.js"), 404, "not_found")
