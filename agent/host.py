"""Kirana Saathi agent host: MCP client for the 4 servers + LLM tool loop.

    async with KiranaAgent() as agent:
        reply, trace, pending_bill_id = await agent.run_turn(messages, context)

messages = [{"role": "user"|"assistant", "content": str}, ...] (last one = current user message)
context  = {"customer": {"id", "name"}, "weekday": "Sunday", "pending_bill_id": int | None}
trace    = [{server, tool, args, result_preview, ms, mode: "agent"|"workflow"|"prefetch", model}]
After each turn, agent.last_stats = {provider, model, models_used, llm_calls, mcp_calls, rounds,
fallback_used, tokens: {prompt, completion, total}, mode, errors, llm_log}.

LLM routing: GROQ_MODELS are tried in order; on 429/5xx/timeout/tool-call error the turn switches to
the next Groq model at once (each Groq model has its own rate-limit bucket), then to the Gemini fallback.
A confirmation with a pending bill skips the LLM: the host runs the confirm workflow itself.
"""
import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

import openai
from dotenv import load_dotenv
from mcp import ClientSession

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent import llm_budget  # noqa: E402
from agent.mcp_client import McpServers, result_text  # noqa: E402
from agent.prompts import SYSTEM_PROMPT, context_block  # noqa: E402
from common.db import get_conn  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

MAX_ROUNDS = 12
TURN_TIMEOUT = 60  # seconds per turn, then a friendly error
HISTORY = 8
PREVIEW = 300
# Tools sent to the LLM (free-tier token budgets are tight). The registry still holds every server tool.
HIDDEN_TOOLS = {"customer_memory__find_customer", "customer_memory__create_customer", "customer_memory__get_customer", "inventory__check_stock",
                "customer_memory__find_by_name", "customer_memory__assign_bill",
                "supplier__get_supplier_for_products", "supplier__list_reorder_drafts", "supplier__mark_draft_sent",
                "inventory__get_top_seller", "inventory__list_products", "inventory__list_catalog", "inventory__note_request",
                "inventory__note_missed_demand", "inventory__stock_outlook", "inventory__missed_demand", "inventory__top_requests",
                "billing__sales_summary", "customer_memory__due_today",
                "customer_memory__list_customers", "billing__cancel_draft_bill"}

CONFIRM_RE = re.compile(r"\b(haan|haa|ha|han|ok|okay|theek hai|thik hai|confirm|kar do|kardo|yes|chalega|done)\b", re.I)
# A "confirm" word plus one of these is a change, not a confirmation ("ok, ek aur doodh", "haan par biscuit hata do").
CHANGE_RE = re.compile(r"\d|\b(aur|hata|hatao|nikal|nikalo|nahi|mat|badal|instead|ek|teen|char|paanch|aadha)\b", re.I)
ORDER_RE = re.compile(r"\d|\b(ek|do|teen|char|chaar|paanch|aadha|aur|dena|de do|chahiye|wala|packet)\b", re.I)
MEMORY_RE = re.compile(r"usual|pichli baar|last time", re.I)  # the host writes memory lines, not the LLM
DEVANAGARI_RE = re.compile(r"[ऀ-ॿ]")
# Short tool descriptions sent to the LLM (server docstrings are long; tokens per call matter on free tiers).
SHORT_DESC = {
    "inventory__search_products": "Find products for the customer's item words (Hinglish/typos ok). One call per item, no qty. "
                                  "Returns matches [{product_id, name, price, stock, in_stock, category, score}], best first.",
    "inventory__suggest_alternatives": "In-stock substitutes for a product (same category, closest price). Returns alternatives[].",
    "inventory__deduct_stock": "Reduce stock after confirm, once per bill_id. items=[{product_id, qty}]. Returns ok, low_stock_after.",
    "inventory__get_low_stock": "All products at/below reorder level. Returns items [{product_id, name, stock, supplier_id}].",
    "billing__create_draft_bill": "Create a draft bill; prices come from the store. items=[{product_id, qty}]. "
                                  "Returns {bill_id, lines, total, bill_text, adjusted}. qty is capped at stock: tell the customer about adjusted.",
    "billing__update_draft_bill": "Replace ALL items of a draft bill with the full new list. Returns same as create_draft_bill.",
    "billing__confirm_bill": "Confirm a draft bill after the customer says yes. Returns total and items=[{product_id, qty, price}] "
                             "for deduct_stock and record_purchase.",
    "billing__get_bill": "Fetch a bill with its lines (product_ids), total and bill_text.",
    "customer_memory__get_purchase_history": "Customer's recent visits, usual_items and weekly pattern.",
    "customer_memory__get_last_purchased": "Product this customer last bought in a category (customer's word ok, e.g. 'biscuit', "
                                           "'chai'). Returns {found, product_id, name}.",
    "customer_memory__record_purchase": "Save a confirmed bill's items=[{product_id, qty, price}] to customer history.",
    "supplier__draft_reorder_message": "Draft (never send) WhatsApp reorder messages per supplier for product_ids. Returns drafts[].",
}



# ---------- LLM providers ----------

def _providers() -> list[dict]:
    """Ordered candidates: every Groq model in GROQ_MODELS (own rate-limit bucket each), then Gemini."""
    groq_models = [m.strip() for m in os.getenv("GROQ_MODELS", "").split(",") if m.strip()]
    if not groq_models:  # older .env: single model picked by APP_MODE
        dev = os.getenv("APP_MODE", "dev").lower() == "dev"
        groq_models = [m for m in [(os.getenv("DEV_MODEL") if dev else None) or os.getenv("MODEL")] if m]
    groq = openai.AsyncOpenAI(base_url=os.getenv("OPENAI_BASE_URL"), api_key=os.getenv("OPENAI_API_KEY") or "none",
                              max_retries=0, timeout=30)
    out = [{"name": "groq", "model": m, "client": groq} for m in groq_models]
    if os.getenv("FALLBACK_API_KEY") and os.getenv("FALLBACK_MODEL"):
        out.append({"name": "gemini", "model": os.getenv("FALLBACK_MODEL"), "fallback": True,
                    "client": openai.AsyncOpenAI(base_url=os.getenv("FALLBACK_BASE_URL"),
                                                 api_key=os.getenv("FALLBACK_API_KEY"), max_retries=0, timeout=15)})
    return out


def _model_kwargs(p: dict) -> dict:
    if p.get("fallback"):  # Gemma writes visible <thought> text, so 700 tokens would cut it off mid-thought
        return {"max_tokens": 2048}
    kw = {"max_tokens": 700, "parallel_tool_calls": True}
    if "gpt-oss" in p["model"]:  # reasoning_effort=low made qwen call a made-up tool, so gpt-oss only
        kw["extra_body"] = {"reasoning_effort": "low"}
    return kw


def _transient(e: Exception) -> bool:
    if isinstance(e, (openai.APITimeoutError, openai.APIConnectionError, openai.RateLimitError)):
        return True
    return isinstance(e, openai.APIStatusError) and e.status_code >= 500


def _retry_after(e: Exception, cap: float = 5.0) -> float:
    """Seconds to wait: the retry-after header or Groq's "try again in 10.59s" text, whichever is longer."""
    wait = 2.0
    try:
        wait = float(e.response.headers.get("retry-after", wait))
    except Exception:
        pass
    m = re.search(r"try again in ([\d.]+)s", str(e))
    if m:
        wait = max(wait, float(m.group(1)) + 0.5)
    return min(wait, cap)


def q_top_seller(category: str) -> dict | None:
    """Best-selling in-stock product of a category (all customers), for a vague reference with no history."""
    with get_conn() as conn:
        r = conn.execute("""SELECT pr.id AS product_id, pr.name, pr.price, pr.stock FROM products pr
                            LEFT JOIN purchases p ON p.product_id = pr.id
                            WHERE pr.category = ? AND pr.stock > 0 GROUP BY pr.id
                            ORDER BY COALESCE(SUM(p.qty), 0) DESC, pr.id LIMIT 1""", (category,)).fetchone()
    return dict(r) if r else None


def _first_name(name: str | None) -> str:
    return (name or "").split()[0] if (name or "").strip() else "aap"

# ---------- schema + parsing helpers ----------

def _clean_schema(schema: dict) -> dict:
    """Inline $ref/$defs and drop 'title' so every OpenAI-compatible endpoint (incl. Gemini) accepts it."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs.get(node["$ref"].split("/")[-1], {}))
            return {k: walk(v) for k, v in node.items() if k not in ("title", "$defs")}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    out = walk(schema)
    out.setdefault("type", "object")
    out.setdefault("properties", {})
    return out


def _parse_args(raw: str | None) -> dict:
    """Parse tool-call arguments, repairing code fences / surrounding junk."""
    s = (raw or "").strip()
    if not s:
        return {}
    for cand in (s, re.sub(r"^```(?:json)?\s*|\s*```$", "", s)):
        try:
            v = json.loads(cand)
            return v if isinstance(v, dict) else {}
        except json.JSONDecodeError:
            pass
    m = re.search(r"\{.*\}", s, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass
    raise ValueError(f"could not parse tool arguments: {s[:120]}")


def _clean_reply(text: str | None) -> str:
    t = text or ""
    t = re.sub(r"<(think|thought|reasoning)>.*?</\1>", "", t, flags=re.S | re.I)
    t = re.sub(r"^.*?</(think|thought|reasoning)>", "", t, flags=re.S | re.I)  # dangling close tag
    return t.strip()


def _clean_tool_name(name: str) -> str:
    return re.split(r"[<\s]", (name or "").strip(), maxsplit=1)[0]  # gpt-oss sometimes appends "<|channel|>..."



# ---------- agent ----------

class KiranaAgent:
    def __init__(self):
        self.servers = McpServers()
        self.sessions: dict[str, ClientSession] = {}
        self.route: dict[str, tuple[str, str]] = {}  # openai tool name -> (server, tool)
        self.tools: list[dict] = []
        self.providers = _providers()
        self.last_429_model: str | None = None  # next turn starts on a different Groq model
        self.last_stats: dict = {}

    async def __aenter__(self):
        await self.start()
        return self

    async def __aexit__(self, *exc):
        await self.close()

    async def start(self):
        # Fresh sessions and HTTP clients each start: the Streamlit UI runs every turn in its own event loop.
        # Rotation state (last_429_model) lives on the instance and survives.
        self.route, self.tools = {}, []
        self.providers = _providers()
        self.sessions = await self.servers.start()
        for server, session in self.sessions.items():
            for t in (await session.list_tools()).tools:
                name = f"{server}__{t.name}"
                self.route[name] = (server, t.name)
                if name in HIDDEN_TOOLS:
                    continue
                self.tools.append({"type": "function", "function": {
                    "name": name, "description": SHORT_DESC.get(name) or (t.description or "").strip(),
                    "parameters": _clean_schema(t.inputSchema or {})}})

    async def close(self):
        await self.servers.close()
        self.sessions = {}

    # ----- LLM call with model rotation + fallback -----

    def _turn_order(self) -> list[dict]:
        """Groq models in .env order, but the one that last hit a 429 goes last; Gemini always at the end.
        Models at their daily cap are left out."""
        usable = [p for p in self.providers if llm_budget.available(p["model"])]
        groq = [p for p in usable if not p.get("fallback")]
        groq.sort(key=lambda p: p["model"] == self.last_429_model)  # stable: keeps .env order otherwise
        return groq + [p for p in usable if p.get("fallback")]

    async def _llm(self, msgs: list[dict], st: dict, tools: bool = True):
        """Try st["order"][st["idx"]]; on any API error move on to the next candidate for the rest of the
        turn, without waiting. If every candidate failed, wait the first Groq error's retry-after (<=20s)
        and retry the first Groq model once."""
        order, last_resort = st["order"], False
        if not order:
            raise RuntimeError("every model is at its daily request cap")
        while True:
            p = order[st["idx"]]
            kwargs = dict(model=p["model"], messages=msgs, temperature=0, **_model_kwargs(p))
            if tools:
                kwargs["tools"] = self.tools
            else:
                kwargs.pop("parallel_tool_calls", None)
            try:
                st["llm_calls"] += 1
                llm_budget.record(p["model"])
                resp = await p["client"].chat.completions.create(**kwargs)
            except Exception as e:  # noqa: BLE001
                st["errors"].append(f"{p['model']}: {type(e).__name__}: {str(e)[:160]}")
                if isinstance(e, openai.RateLimitError) and not p.get("fallback"):
                    self.last_429_model = p["model"]
                if not p.get("fallback") and st.get("groq_err") is None:
                    st["groq_err"] = e
                if not isinstance(e, (openai.APIError, openai.APIConnectionError)):
                    raise
                if st["idx"] + 1 < len(order):
                    st["idx"] += 1
                    st["fallback_used"] = st["fallback_used"] or bool(order[st["idx"]].get("fallback"))
                    continue
                if not last_resort and st.get("groq_err") is not None and _transient(st["groq_err"]):
                    last_resort, st["idx"] = True, 0
                    await asyncio.sleep(_retry_after(st["groq_err"], cap=20.0))
                    continue
                raise
            ch = resp.choices[0]
            u = resp.usage
            pt, ct = (getattr(u, "prompt_tokens", 0) or 0), (getattr(u, "completion_tokens", 0) or 0)
            st["tokens"]["prompt"] += pt
            st["tokens"]["completion"] += ct
            st["provider"], st["model"] = p["name"], p["model"]
            if p["model"] not in st["models_used"]:
                st["models_used"].append(p["model"])
            st["llm_log"].append({"provider": p["name"], "model": p["model"], "prompt_tokens": pt,
                                  "completion_tokens": ct, "finish": ch.finish_reason,
                                  "tool_calls": len(ch.message.tool_calls or []),
                                  "content": (ch.message.content or "")[:80]})
            return ch.message

    # ----- MCP call -----

    async def _call_tool(self, name: str, raw_args, trace: list, st: dict, mode: str = "agent") -> str:
        """raw_args: JSON string from the LLM, or a dict from the host's own workflow."""
        name = _clean_tool_name(name)
        t0 = time.perf_counter()
        server, tool = self.route.get(name, ("?", name))
        args: dict = {}
        try:
            if name not in self.route:
                raise ValueError(f"unknown tool '{name}'")
            args = raw_args if isinstance(raw_args, dict) else _parse_args(raw_args)
            if name == "billing__create_draft_bill" and st.get("pending"):  # one draft per conversation:
                name, tool = "billing__update_draft_bill", "update_draft_bill"  # a second create would orphan it
                args = {"bill_id": st["pending"], "items": args.get("items", [])}
            st["mcp_calls"] += 1
            res = await self.sessions[server].call_tool(tool, args)
            text = result_text(res)
            if res.isError:
                text = json.dumps({"error": text[:500]}, ensure_ascii=False)
            else:
                try:  # compact JSON: FastMCP pretty-prints, which wastes tokens
                    text = json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":"))
                except json.JSONDecodeError:
                    pass
        except Exception as e:  # noqa: BLE001
            text = json.dumps({"error": f"{type(e).__name__}: {e}"[:500]}, ensure_ascii=False)
        if tool == "get_last_purchased":
            text = self._no_history_pick(text, st)
        trace.append({"server": server, "tool": tool, "args": args, "result_preview": text[:PREVIEW],
                      "ms": round((time.perf_counter() - t0) * 1000), "mode": mode,
                      "model": st["model"] if mode == "agent" else None})
        self._track_bill(tool, text, st)
        return text

    @staticmethod
    def _no_history_pick(text: str, st: dict) -> str:
        """No record of "woh wala X jo pichli baar liya" (new customer / walk-in): add the category's top seller
        to the tool result so the LLM doesn't guess, and remember it for the host-written line."""
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return text
        if not isinstance(data, dict) or (data.get("found") and not st.get("walk_in")) or not data.get("category"):
            return text
        top = q_top_seller(data["category"])
        if not top:
            return text
        st["no_history_pick"] = top
        out = {"found": False, "category": data["category"], "reason": "no purchase record", "use_instead": top}
        return json.dumps(out, ensure_ascii=False, separators=(",", ":"))

    @staticmethod
    def _track_bill(tool: str, text: str, st: dict):
        """pending_bill_id comes from tool results, never from the LLM's memory."""
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict):
            return
        if tool in ("create_draft_bill", "update_draft_bill") and data.get("status") == "draft":
            st["pending"] = data["bill_id"]
            st["last_bill"] = data
        elif tool == "get_last_purchased" and data.get("found"):
            st["last_pick"] = data
        elif tool == "suggest_alternatives" and data.get("for", {}).get("stock") == 0 and data.get("alternatives"):
            st.setdefault("subs", []).append(data)
        elif tool == "confirm_bill" and "bill_id" in data:
            st["pending"] = None
            st["confirmed"] = True

    async def _memory(self, customer_id, trace: list, st: dict) -> str:
        """Prefetch purchase history into the context (saves an LLM round on every order)."""
        text = await self._call_tool("customer_memory__get_purchase_history",
                                     {"customer_id": customer_id, "limit": 3}, trace, st, mode="prefetch")
        try:
            h = json.loads(text)
            st["usual"] = h.get("usual_items", [])
            usual = ", ".join(f"{u['name']} ({u['times']}x)" for u in h.get("usual_items", []))
            last = h["visits"][0] if h.get("visits") else None
            last_s = f"{last['date']}: " + ", ".join(f"{i['name']} x{i['qty']}" for i in last["items"]) if last else "none"
            return f"usual: {usual or 'none'} | last visit {last_s} | pattern: {h.get('pattern') or 'none'}"
        except (json.JSONDecodeError, KeyError, TypeError):
            return "unavailable"

    # ----- deterministic confirm workflow (no LLM) -----

    async def _confirm_workflow(self, bill_id: int, customer: dict, trace: list, st: dict) -> str:
        async def call(name, args):
            r = json.loads(await self._call_tool(name, args, trace, st, mode="workflow"))
            if "error" in r and "ok" not in r and name != "billing__confirm_bill":  # the call itself failed: stop here,
                raise RuntimeError(f"{name}: {r['error']}")  # the bill stays pending and the next "haan" resumes
            return r

        bill = await call("billing__confirm_bill", {"bill_id": bill_id})
        if "error" in bill:
            return f"Bill #{bill_id} confirm nahi ho paya: {bill['error']}"
        st["pending"] = bill_id  # stays open until every step is done: a second "haan" then finishes the rest (each runs once)
        items = bill["items"]
        notes = []
        ded = await call("inventory__deduct_stock", {"bill_id": bill_id, "items": [{"product_id": i["product_id"], "qty": i["qty"]} for i in items]})
        if not ded.get("ok"):
            notes.append(f"stock update fail hua: {ded.get('error')}")
        rec = await call("customer_memory__record_purchase",
                         {"customer_id": bill["customer_id"], "bill_id": bill_id, "items": items})
        if not rec.get("ok"):
            notes.append(f"purchase history save nahi hui: {rec.get('error')}")
        low = (await call("inventory__get_low_stock", {})).get("items", [])
        in_bill = {i["product_id"] for i in items}
        reorder = [r for r in low if r["product_id"] in in_bill or r["stock"] == 0]
        if reorder:
            drafts = await call("supplier__draft_reorder_message", {"product_ids": [r["product_id"] for r in reorder], "bill_id": bill_id})
            suppliers = ", ".join(d["supplier"] for d in drafts.get("drafts", [])) or "koi supplier nahi mila"
            low_s = ", ".join(f"{r['name']} ({r['stock']} left)" for r in reorder)
            notes.append(f"low stock: {low_s}. Reorder draft ready for {suppliers}.")
        else:
            notes.append("stock theek hai, koi reorder nahi chahiye.")
        st["pending"] = None
        return (f"Shukriya {_first_name(customer.get('name'))} ji! Order confirm ho gaya 🙏\n\n"
                f"{bill['bill_text']}\n\nKul ₹{bill['total']} dena hai. Phir aaiyega!\n\n"
                + "\n".join(f"Owner note: {n}" for n in notes))

    # ----- tool loop -----

    async def _loop(self, msgs: list[dict], trace: list, st: dict) -> str:
        while st["rounds"] < MAX_ROUNDS:
            st["rounds"] += 1
            m = await self._llm(msgs, st)
            calls = m.tool_calls or []
            if not calls:
                return _clean_reply(m.content)
            msgs.append({"role": "assistant", "content": m.content or "",
                         "tool_calls": [{"id": c.id, "type": "function",
                                         "function": {"name": c.function.name, "arguments": c.function.arguments or "{}"}}
                                        for c in calls]})
            # One round's calls run in the model's order (each takes ~10 ms), so e.g. deduct_stock
            # lands before get_low_stock in the same round.
            for c in calls:
                r = await self._call_tool(c.function.name, c.function.arguments, trace, st)
                msgs.append({"role": "tool", "tool_call_id": c.id, "content": r})
        return "Maaf kijiye, thoda time lag gaya. Ek baar phir boliye?"

    async def _roman_only(self, reply: str, msgs: list[dict], st: dict) -> str:
        """Final replies must be Roman-script Hinglish. Retry once without tools, then fall back to a template."""
        if not DEVANAGARI_RE.search(reply):
            return reply
        st["errors"].append("reply had Devanagari; retrying for Roman script")
        try:
            m = await self._llm(msgs + [{"role": "assistant", "content": reply},
                                        {"role": "user", "content": "Rewrite your last reply in Roman-script Hinglish "
                                         "(English letters only), never Devanagari. Keep the bill text exactly."}],
                                st, tools=False)
            again = _clean_reply(m.content)
            if again and not DEVANAGARI_RE.search(again):
                return again
        except Exception as e:  # noqa: BLE001
            st["errors"].append(f"roman retry failed: {type(e).__name__}")
        bill = st.get("last_bill")
        if bill:
            return f"{bill['bill_text']}\n\nChalega? Confirm karun?"
        kept = "\n".join(line for line in reply.splitlines() if not DEVANAGARI_RE.search(line)).strip()
        return kept or "Sorry, I didn't get that. Please tell me your order again."

    @staticmethod
    def _sub_note(reply: str, st: dict) -> str:
        """If the LLM swapped an out-of-stock product but didn't say so, prepend the note (names from tool results)."""
        bill_ids = {l["product_id"] for l in (st.get("last_bill") or {}).get("lines", [])}
        # Only an explanation line counts as a mention: the UI hides bill lines (they carry ₹ / "N x").
        prose = " ".join(l for l in reply.lower().split("\n") if "₹" not in l and not re.match(r"\s*[-*•]?\s*\d+\s*[x×]\s", l))
        notes = []
        for s in st.get("subs", []):
            orig = s["for"]
            used = [a for a in s["alternatives"] if a["product_id"] in bill_ids]
            if orig["product_id"] in bill_ids or not used:
                continue
            if orig["name"].split()[0].lower() in prose:  # brand/name already mentioned
                continue
            notes.append(f"{orig['name']} abhi stock mein nahi hai, uski jagah {used[0]['name']} daal diya hai.")
        return KiranaAgent._before_ask(reply, notes)

    @staticmethod
    def _before_ask(reply: str, notes: list[str]) -> str:
        """Put explanation lines on their own lines just above "Chalega? Confirm karun?" (or at the end)."""
        if not notes:
            return reply
        ask = "Chalega? Confirm karun?"
        i = reply.rfind(ask)
        if i < 0:
            return reply.rstrip() + "\n" + "\n".join(notes)
        head = reply[:i].rstrip(" ")
        return head + ("" if not head or head.endswith("\n") else "\n") + "\n".join(notes) + "\n" + reply[i:]

    @staticmethod
    def _memory_line(reply: str, st: dict) -> str:
        """Drop LLM-written memory sentences, then add one built only from tool results of this turn."""
        kept = []
        for line in reply.split("\n"):
            parts = [s for s in re.split(r"(?<=[.!?])\s+", line) if not MEMORY_RE.search(s)]
            if parts or not line.strip():
                kept.append(" ".join(parts))
        reply = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
        bill = {l["product_id"]: l["name"] for l in (st.get("last_bill") or {}).get("lines", [])}
        pick, guess, note = st.get("last_pick"), st.get("no_history_pick"), None
        if pick and pick["product_id"] in bill and not st.get("walk_in"):
            note = f"Aapka pichli baar wala {bill[pick['product_id']]} daal diya."
        elif guess and guess["product_id"] in bill:
            note = f"Pichli baar ka record nahi mila, {bill[guess['product_id']]} daal diya — badalna ho toh bolo."
        else:
            usual = next((u for u in st.get("usual", []) if u["product_id"] in bill), None)
            if usual:
                note = f"Aapka usual {bill[usual['product_id']]} bhi hai."
        return KiranaAgent._before_ask(reply, [note] if note else [])

    @staticmethod
    def _log_missed(customer: dict, st: dict):
        """One missed_demand row per out-of-stock product that suggest_alternatives was called for this turn."""
        bill_ids = {l["product_id"] for l in (st.get("last_bill") or {}).get("lines", [])}
        rows = {}
        for s in st.get("subs", []):
            alts = s["alternatives"]
            sub = next((a for a in alts if a["product_id"] in bill_ids), alts[0])
            rows[s["for"]["product_id"]] = (customer.get("id"), s["for"]["product_id"], sub["product_id"])
        if rows:
            with get_conn() as conn:
                conn.executemany("INSERT INTO missed_demand (customer_id, product_id, substitute_id) VALUES (?,?,?)",
                                 list(rows.values()))

    async def run_turn(self, messages: list, context: dict):
        if not self.sessions:
            await self.start()
        ctx = {**context}
        ctx.setdefault("weekday", datetime.now().strftime("%A"))
        st = {"order": self._turn_order(), "idx": 0, "llm_calls": 0, "mcp_calls": 0, "rounds": 0,
              "fallback_used": False, "pending": ctx.get("pending_bill_id"), "confirmed": False,
              "provider": None, "model": None, "models_used": [], "tokens": {"prompt": 0, "completion": 0},
              "llm_log": [], "errors": [], "mode": "agent"}
        trace: list = []
        history = [{"role": m["role"], "content": m["content"]} for m in messages[-HISTORY:]]
        user = history[-1]["content"] if history and history[-1]["role"] == "user" else ""
        customer = ctx.get("customer") or {}
        st["walk_in"] = bool(customer.get("walk_in"))
        is_confirm = bool(CONFIRM_RE.search(user)) and not CHANGE_RE.search(user)

        async def answer() -> str:
            if is_confirm and ctx.get("pending_bill_id"):
                st["mode"] = "workflow"
                reply = await self._confirm_workflow(ctx["pending_bill_id"], customer, trace, st)
            else:
                if customer.get("id") and not customer.get("walk_in") and not ctx.get("pending_bill_id"):  # mid-order turns don't need it
                    ctx["memory"] = await self._memory(customer["id"], trace, st)
                msgs = [{"role": "system", "content": SYSTEM_PROMPT + "\n" + context_block(ctx)}, *history]
                reply = await self._loop(msgs, trace, st)
                called = {t["tool"] for t in trace}
                if (not is_confirm and ORDER_RE.search(user)
                        and not called & {"create_draft_bill", "update_draft_bill"}):
                    msgs += [{"role": "assistant", "content": reply or "..."},
                             {"role": "user", "content": "Use the tools. Do not invent the bill."}]
                    reply = await self._loop(msgs, trace, st)
                reply = await self._roman_only(reply, msgs, st)
                reply = self._memory_line(reply, st)  # first: it may drop an LLM sentence that named a substitute
                reply = self._sub_note(reply, st)
                try:
                    if not ctx.get("pending_bill_id"):  # new orders only, not changes to a draft
                        self._log_missed(customer, st)
                except Exception as e:  # noqa: BLE001  analytics must never break a turn
                    st["errors"].append(f"missed_demand log failed: {e}")
            return reply

        try:
            reply = await asyncio.wait_for(answer(), TURN_TIMEOUT)
        except asyncio.TimeoutError:
            st["errors"].append(f"turn timed out after {TURN_TIMEOUT}s")
            reply = "Maaf kijiye, jawab dene mein bahut der ho gayi. Ek baar phir boliye?"
        except Exception as e:  # noqa: BLE001
            st["errors"].append(f"{type(e).__name__}: {str(e)[:200]}")
            reply = "Maaf kijiye, abhi system mein dikkat hai. Thodi der mein try karein."

        tok = st["tokens"]
        self.last_stats = {"provider": st["provider"], "model": st["model"], "models_used": st["models_used"],
                           "llm_calls": st["llm_calls"], "mcp_calls": st["mcp_calls"], "rounds": st["rounds"],
                           "fallback_used": st["fallback_used"], "mode": st["mode"],
                           "tokens": {**tok, "total": tok["prompt"] + tok["completion"]},
                           "errors": st["errors"], "llm_log": st["llm_log"]}
        return reply or "Ji, boliye?", trace, st["pending"]
