"""The web server: one process for the page, the API and the voice brain. Typing does everything a call can do.

    uv run python server/main.py [--reload]      # env HOST (127.0.0.1) and PORT (8000)

Run ONE process only: sessions, rate limits and the voice connection live in its memory.
Errors are {"error": "<code>", "message": "<one sentence the page can show>"}. Details go to the log, never into a response.
"""
import asyncio
import hmac
import logging
import os
import sys
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

import httpx
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from loguru import logger as voqalize_log
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from voqalize.sdk import serve

ROOT = Path(__file__).resolve().parent.parent
for folder in (ROOT, ROOT / "scripts"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
from agent.engine import CounterSession, Show, StoreEngine, device_id, seen_by  # noqa: E402
from agent.phrases import Say, compose, short_name  # noqa: E402
from common import report  # noqa: E402
from common.db import get_conn, init_schema  # noqa: E402  (loads .env)
from seed import seed  # noqa: E402
from voice.brain import EVENTS, apply_tap, brain_factory  # noqa: E402

log = logging.getLogger("server")
VOICE_ENV = ("VOQALIZE_AGENT_ID", "VOQALIZE_AGENT_SECRET", "VOQALIZE_CORTEX_URL")
CONNECT_URL = "https://signal.voqalize.com/api/v1/sessions.connect"
CONNECT_TIMEOUT = 12.0  # seconds
VOICE_RETRY_SECONDS = 5.0
WEB = ROOT / "web" / "dist"
MAX_BODY = 10_000  # bytes
LIMITS = {  # kind: (requests, seconds) per IP
    "turn": (30, 60), "voice": (20, 600), "tap": (120, 60), "session": (30, 60), "bootstrap": (60, 60), "store": (60, 60), "reset": (10, 60)}
TAPS = {e.__voqal_event__: e for e in EVENTS}
MESSAGES = {  # error code: (status, what the page can show)
    "bad_request": (422, "That request was not understood."),
    "text_too_long": (422, "Please keep it under 300 characters."),
    "too_large": (413, "That request is too large."),
    "too_many": (429, "Too many requests. Please wait a moment."),
    "unknown_customer": (404, "We don't know this customer."),
    "unknown_draft": (404, "We don't know this message."),
    "session_gone": (404, "This session has ended. Please start again."),
    "not_found": (404, "Not found."),
    "not_allowed": (405, "Not allowed."),
    "forbidden": (403, "Wrong or missing key."),
    "unavailable": (503, "The shop is not answering. Please try again."),
    "server_error": (500, "Something went wrong. Please try again."),
    "busy": (409, "Someone else is talking to the shop right now. Please type, or try again in a minute."),
    "voice_off": (503, "Voice is off right now. Please type instead."),
    "failed": (502, "The call could not be started. Please type instead."),
}
NO_PAGE = ("<!doctype html><meta charset=utf-8><title>Kirana Saathi</title><h1>Kirana Saathi</h1>"
           "<p>The web page is not built yet. The API is running.</p>")


class ApiError(Exception):
    def __init__(self, code: str, retry_after: int | None = None):
        self.code, self.retry_after = code, retry_after


def error_response(code: str, retry_after: int | None = None) -> JSONResponse:
    status, message = MESSAGES[code]
    return JSONResponse({"error": code, "message": message}, status, {"Retry-After": str(retry_after)} if retry_after else None)


# ---------- logs ----------

def setup_logging() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for name in ("server", "agent"):
        logging.getLogger(name).setLevel(logging.INFO)
    voqalize_log.remove()
    # diagnose=False: otherwise loguru prints the values of local variables in a traceback, and the key is one of them
    voqalize_log.add(sys.stderr, level="INFO", diagnose=False, backtrace=False,
                     format="{time:YYYY-MM-DD HH:mm:ss} {level} {name}: {message}\n{exception}")


# ---------- voice ----------

class Voice:
    """Keeps the brain connected to Voqalize. Whatever happens here, the website stays up."""

    def __init__(self, engine: StoreEngine):
        self.engine = engine
        self.enabled = all(os.getenv(name) for name in VOICE_ENV)
        self.status = "retrying" if self.enabled else "off"

    def _watch(self, message) -> None:
        """serve() reconnects by itself and does not tell, except in its log (a test checks these words)."""
        text = message.record["message"]
        if text.startswith("wire: connected"):
            self.status = "connected"
        elif text.startswith("wire: connection closed"):
            self.status = "retrying"

    async def run(self) -> None:
        if not self.enabled:
            log.info("voice is off: a VOQALIZE_ value is missing")
            return
        sink = voqalize_log.add(self._watch, level="INFO", filter="voqalize.sdk.wire.transport")
        try:
            while True:
                try:
                    await serve(brain_factory(self.engine), version="1.0.0", cortex_url=os.environ["VOQALIZE_CORTEX_URL"],
                                api_key=os.environ["VOQALIZE_AGENT_SECRET"])
                    log.warning("voice stopped; starting it again in %s s", VOICE_RETRY_SECONDS)
                except Exception as e:  # noqa: BLE001
                    log.error("voice failed (%s: %s); starting it again in %s s", type(e).__name__, e, VOICE_RETRY_SECONDS)
                self.status = "retrying"
                await asyncio.sleep(VOICE_RETRY_SECONDS)
        finally:
            self.status = "off"
            voqalize_log.remove(sink)


def refusal(r: httpx.Response, call_open: bool) -> str:
    """"busy" or "failed". Voqalize's docs name no code for a plan's limit on calls at a time, so besides 429 this looks for
    words about it, and takes any other refusal while a call is open here as that limit."""
    try:
        error = r.json()["error"]
        words = f"{error.get('code')} {error.get('message')}".lower()
    except (ValueError, KeyError, TypeError, AttributeError):
        words = ""
    log.warning("voice start refused: status=%s %s", r.status_code, words[:200])
    if r.status_code == 429 or any(w in words for w in ("concurren", "busy", "in progress", "simultaneous")):
        return "busy"
    return "busy" if call_open and r.status_code in (402, 403, 409) else "failed"


# ---------- limits ----------

class RateLimiter:
    def __init__(self):
        self.seen: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, kind: str, ip: str) -> None:
        count, seconds = LIMITS[kind]
        now = time.monotonic()
        if len(self.seen) > 5000:  # forget addresses that have been quiet
            for key in [k for k, times in self.seen.items() if not times or times[-1] < now - LIMITS[k[0]][1]]:
                del self.seen[key]
        times = self.seen[kind, ip]
        while times and times[0] <= now - seconds:
            times.popleft()
        if len(times) >= count:
            raise ApiError("too_many", retry_after=int(times[0] + seconds - now) + 1)
        times.append(now)

    def refund(self, kind: str, ip: str) -> None:
        """The last request did not get what it asked for, so it does not count."""
        if times := self.seen.get((kind, ip)):
            times.pop()


def client_ip(request: Request) -> str:
    """BEHIND_PROXY = how many proxies are in front (1 on most hosts). Each adds the address it saw at the END of
    X-Forwarded-For; everything before that was sent by the caller and may be invented."""
    proxies = os.getenv("BEHIND_PROXY") or "0"
    hops = [h.strip() for h in ",".join(request.headers.getlist("x-forwarded-for")).split(",") if h.strip()]
    if proxies.isdigit() and int(proxies) and hops:
        return hops[-min(int(proxies), len(hops))]
    return request.client.host if request.client else "?"


def limit(kind: str):
    async def check(request: Request) -> None:
        request.app.state.limiter.check(kind, client_ip(request))

    return Depends(check)


class SmallBodies:
    """Refuses a large body, or one of unknown size, before any of it is read."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            size = headers.get(b"content-length", b"0")
            if b"transfer-encoding" in headers or not size.isdigit() or int(size) > MAX_BODY:
                return await error_response("too_large")(scope, receive, send)
        await self.app(scope, receive, send)


# ---------- requests ----------

SessionId = Annotated[str, StringConstraints(min_length=1, max_length=64)]


class NewSession(BaseModel):
    customer_id: int = Field(ge=0, le=2**31)  # 0 = walk-in
    lang: Literal["hi", "en"] = "hi"


class TurnIn(BaseModel):
    session_id: SessionId
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class TapIn(BaseModel):
    session_id: SessionId
    event: str
    payload: dict


class SentIn(BaseModel):
    draft_id: int = Field(ge=1, le=2**31)
    session_id: SessionId | None = None  # only so that the tool call is in its trace


class VoiceStart(BaseModel):
    session_id: SessionId
    lang: Literal["hi", "en"] | None = None  # the language she listens in first; None = the one the session is in


def device_of(request: Request) -> str:
    """The browser, from the random token the page keeps (header X-Device); "" if it sends none."""
    return device_id(request.headers.get("x-device"))


def action(command: str, **payload) -> dict:
    return {"command": command, "payload": payload}


def as_actions(event: Say | Show) -> dict:
    """What the page gets for an engine event, the same as in a call: a reply is also an agent caption."""
    return action(event.action, **event.payload) if isinstance(event, Show) else action("caption", who="agent", text=event.screen)


def spoken(say: Say) -> dict:
    return {"voice": say.voice, "screen": say.screen}


# ---------- the app ----------

def prepare_db() -> None:
    init_schema()
    with get_conn() as conn:
        empty = not conn.execute("SELECT 1 FROM products LIMIT 1").fetchone()
    if empty or os.getenv("RESET_ON_START") == "1":
        seed(reset=True)


def create_app(parser=None) -> FastAPI:
    """parser: a fake one in tests."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        setup_logging()
        prepare_db()
        # The engine starts and closes in this task, and the voice task ends before it closes
        async with StoreEngine(parser) as engine, httpx.AsyncClient(timeout=CONNECT_TIMEOUT) as http:
            app.state.engine, app.state.http, app.state.voice = engine, http, Voice(engine)
            voice_task = asyncio.create_task(app.state.voice.run(), name="voice")
            try:
                yield
            finally:
                voice_task.cancel()
                await asyncio.gather(voice_task, return_exceptions=True)

    app = FastAPI(title="Kirana Saathi", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.limiter = RateLimiter()
    app.add_middleware(SmallBodies)

    # ---------- errors ----------

    @app.exception_handler(ApiError)
    async def _(request: Request, e: ApiError):
        return error_response(e.code, e.retry_after)

    @app.exception_handler(RequestValidationError)
    async def _(request: Request, e: RequestValidationError):
        too_long = any(x["type"] == "string_too_long" and x["loc"][-1] == "text" for x in e.errors())
        return error_response("text_too_long" if too_long else "bad_request")

    @app.exception_handler(StarletteHTTPException)
    async def _(request: Request, e: HTTPException):
        return error_response({404: "not_found", 405: "not_allowed"}.get(e.status_code, "bad_request"))

    @app.exception_handler(Exception)
    async def _(request: Request, e: Exception):  # the traceback goes to the log only
        return error_response("server_error")

    def session_of(session_id: str) -> CounterSession:
        if s := app.state.engine.find_session(session_id):
            return s
        raise ApiError("session_gone")

    # ---------- the shop ----------

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "voice": app.state.voice.status}

    @app.get("/api/bootstrap", dependencies=[limit("bootstrap")])
    async def bootstrap(request: Request):
        engine: StoreEngine = app.state.engine
        async with engine.working():
            customers, catalog = await asyncio.gather(engine.call("customer_memory", "list_customers", {"seen_by": seen_by(device_of(request))}),
                                                      engine.call("inventory", "list_catalog", {}))
        if "error" in customers or "error" in catalog:
            raise ApiError("unavailable")
        people = [{"id": c["customer_id"], "name": c["name"], "type": "regular" if c["visits"] else "new",
                   "last_visit": c["last_visit"], "usual_items": [short_name(n) for n in c["usual_items"]]} for c in customers["customers"]]
        return {
            "customers": [*people, {"id": 0, "name": "Walk-in", "type": "new", "last_visit": None, "usual_items": []}],
            "products": [{"id": p["product_id"], "name": p["name"], "label": short_name(p["name"]),
                          **{k: p[k] for k in ("category", "price", "stock")}} for p in catalog["products"]],
            "voice": app.state.voice.status == "connected",
        }

    @app.post("/api/session", dependencies=[limit("session")])
    async def new_session(body: NewSession, request: Request):
        engine: StoreEngine = app.state.engine
        device = device_of(request)
        async with engine.working():
            known = await engine.call("customer_memory", "get_customer", {"customer_id": body.customer_id, "seen_by": seen_by(device)})
        if "error" in known:
            raise ApiError("unavailable")
        if not known["found"]:
            raise ApiError("unknown_customer")
        s = await engine.open_session(body.customer_id, body.lang, device)
        hello = await engine.greeting(s)
        return {"session_id": s.id, "say": spoken(hello), "actions": [as_actions(hello)]}

    @app.post("/api/turn", dependencies=[limit("turn")])
    async def turn(body: TurnIn, request: Request):
        s, t0 = session_of(body.session_id), time.perf_counter()
        actions, say, this_turn = [action("caption", who="customer", text=body.text)], None, None
        async for event in app.state.engine.handle(s, body.text, copy=True):
            actions.append(as_actions(event))
            if isinstance(event, Say):
                say, this_turn = event, s.last_turn
        if say is None:  # does not happen: the engine answers every turn
            say = compose(s.language, [], "error")
            actions.append(as_actions(say))
        if this_turn and await request.is_disconnected():
            this_turn["heard"] = False  # nobody got the reply, so sending the same sentence again must not add it twice
        return {"say": spoken(say), "actions": actions, "ms": round((time.perf_counter() - t0) * 1000)}

    @app.post("/api/tap", dependencies=[limit("tap")])
    async def tap(body: TapIn):
        s = session_of(body.session_id)
        if body.event not in TAPS:
            raise ApiError("bad_request")
        try:
            tapped = TAPS[body.event].model_validate(body.payload)
        except ValidationError:
            raise ApiError("bad_request") from None
        return {"actions": [as_actions(e) for e in await apply_tap(app.state.engine, s, tapped, copy=True)]}

    @app.get("/api/store", dependencies=[limit("store")])
    async def store(request: Request):
        """Everything on the store page, from the functions that the voice's tools use (common/report.py)."""
        who = seen_by(device_of(request))

        def read() -> dict:
            conn = get_conn()
            try:
                return report.everything(conn, who)
            finally:
                conn.close()

        async with app.state.engine.working():
            return await asyncio.to_thread(read)

    @app.post("/api/store/sent", dependencies=[limit("tap")])
    async def sent(body: SentIn):
        """"Mark as sent" under a reorder message. It works without a session, as the store page does."""
        engine = app.state.engine
        out, events = await engine.mark_sent(body.draft_id, engine.find_session(body.session_id) if body.session_id else None)
        if not out.get("ok"):
            raise ApiError("unknown_draft" if "not found" in out.get("error", "") else "unavailable")
        return {"draft_id": body.draft_id, "status": "sent", "actions": [as_actions(e) for e in events]}

    @app.post("/api/reset", dependencies=[limit("reset")])
    async def reset(request: Request):
        key, given = os.getenv("DEMO_KEY") or "", request.headers.get("x-demo-key") or ""
        if not key or not hmac.compare_digest(key.encode(), given.encode("latin-1")):  # as the bytes that were sent
            raise ApiError("forbidden")
        await app.state.engine.reset(lambda: seed(reset=True))
        log.info("demo data was reset")
        return {"ok": True}

    # ---------- voice ----------

    @app.post("/api/voice/start")
    async def voice_start(body: VoiceStart, request: Request):
        s = session_of(body.session_id)
        if app.state.voice.status != "connected":  # a call would only hear an apology
            raise ApiError("voice_off")
        app.state.limiter.check("voice", client_ip(request))
        try:
            r = await app.state.http.post(
                CONNECT_URL, headers={"Authorization": f"Bearer {os.environ['VOQALIZE_AGENT_SECRET']}"},
                json={"agent_id": os.environ["VOQALIZE_AGENT_ID"],
                      "init": {"session_id": s.id, "customer_id": s.customer["id"], "lang": body.lang or s.language}})
        except httpx.HTTPError as e:
            log.warning("voice start failed: %s", type(e).__name__)
            raise ApiError("failed") from None
        if not r.is_success:
            app.state.limiter.refund("voice", client_ip(request))  # the page tries again quietly while the line is busy
            raise ApiError(refusal(r, any(x.on_show for x in app.state.engine.sessions.values())))
        return Response(r.content, r.status_code, media_type=r.headers.get("content-type", "application/json"))

    # ---------- the page ----------

    @app.api_route("/{path:path}", methods=["GET", "HEAD"])
    async def page(path: str):
        if path == "api" or path.startswith("api/"):
            raise ApiError("not_found")
        try:
            file = (WEB / path).resolve()
            found = file.is_file() and file.is_relative_to(WEB.resolve())
        except (OSError, ValueError):  # a name that is too long, or has a zero byte
            found = False
        if found and file.name != "index.html":
            # Vite puts a hash in the names under assets/, so those files never change
            hashed = path.startswith("assets/")
            return FileResponse(file, headers={"Cache-Control": "public, max-age=31536000, immutable" if hashed else "no-cache"})
        if path.startswith("assets/"):  # an old page asking for a file of an earlier build must not get HTML
            raise ApiError("not_found")
        if not (WEB / "index.html").is_file():
            return HTMLResponse(NO_PAGE, 503)
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()

if __name__ == "__main__":
    # proxy_headers=False: uvicorn would believe X-Forwarded-For from this computer; client_ip() decides that here
    uvicorn.run("server.main:app", host=os.getenv("HOST") or "127.0.0.1", port=int(os.getenv("PORT") or 8000), workers=1,
                proxy_headers=False, server_header=False, reload="--reload" in sys.argv,
                reload_dirs=[str(ROOT / d) for d in ("server", "agent", "voice", "common", "servers", "scripts")]
                if "--reload" in sys.argv else None)
