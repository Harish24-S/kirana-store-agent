"""Kirana Saathi: Streamlit app with two pages, Counter (chat agent) and Store dashboard (SQLite only).
uv run streamlit run app.py"""
import asyncio
import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from agent.host import KiranaAgent, _clean_tool_name  # noqa: E402
from common.db import get_conn, init_schema, walk_in_customer_id  # noqa: E402
from dashboard import dashboard_page  # noqa: E402
from seed import seed  # noqa: E402
from servers.customer_server import create_customer, get_purchase_history  # noqa: E402
from ui_common import apply_theme, esc, header, inr, inr_text, load_bill, nice_date, q, receipt_html  # noqa: E402

WALK_IN = "walk-in"
SAMPLES = ["Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha",
           "Bhaiya 1 Parle-G aur 2 ande",
           "Ek Tata chai patti aur 1 kilo cheeni dena"]
BILL_TOOLS = ("create_draft_bill", "update_draft_bill", "confirm_bill", "get_bill")
STEPS = ["Customer", "Order", "Check bill", "Done"]
# What the cashier sees while a tool runs (st.status steps).
FRIENDLY = {"get_purchase_history": "🧠 Customer ki yaad dekh rahe hain…", "search_products": "🔎 Samaan dhoondh rahe hain…",
            "get_last_purchased": "🧠 Pichli khareed dekh rahe hain…", "suggest_alternatives": "🔁 Substitute dekh rahe hain…",
            "create_draft_bill": "🧾 Bill bana rahe hain…", "update_draft_bill": "🧾 Bill badal rahe hain…",
            "get_bill": "🧾 Bill dekh rahe hain…", "confirm_bill": "✅ Bill confirm kar rahe hain…",
            "deduct_stock": "📦 Stock update kar rahe hain…", "record_purchase": "🧠 Purchase save kar rahe hain…",
            "get_low_stock": "⚠️ Low stock check…", "draft_reorder_message": "📨 Reorder draft bana rahe hain…"}

st.set_page_config(layout="wide", page_title="Kirana Saathi", page_icon="🛒")


class CounterAgent(KiranaAgent):
    """KiranaAgent that also records which tool is running, so the UI can show live progress. No logic change."""
    ui_steps: list

    async def _call_tool(self, name, raw_args, trace, st_, mode="agent"):
        self.ui_steps.append(_clean_tool_name(name).split("__")[-1])
        return await super()._call_tool(name, raw_args, trace, st_, mode)


def ensure_db():
    init_schema()
    if not q("SELECT 1 FROM products LIMIT 1"):
        seed()

# ---------- state ----------

ensure_db()
ss = st.session_state
if not isinstance(ss.get("agent"), CounterAgent):
    ss.agent = CounterAgent()  # one instance: model rotation state persists across turns
ss.setdefault("customer_key", None)  # customer id, WALK_IN, or None (step 1)
ss.setdefault("messages", [])  # [{role, content, trace?, stats?, bill?, error?, ui_edit?}]
ss.setdefault("pending_bill_id", None)
ss.setdefault("done", None)  # {bill_id, updates: [..]} after a confirm (step 4)
ss.setdefault("tags", {"subs": {}, "last": set(), "usual": set()})  # live-bill tags, from tool results
ss.setdefault("busy", False)
ss.setdefault("queued", None)
ss.setdefault("walkin_customer", None)  # {id, name} once a walk-in gave a name/phone


def discard_pending():
    if ss.pending_bill_id:
        with get_conn() as conn:
            conn.execute("DELETE FROM bills WHERE id = ? AND status = 'draft'", (ss.pending_bill_id,))
    ss.pending_bill_id = None


def reset_counter():
    discard_pending()
    ss.messages, ss.busy, ss.queued, ss.walkin_customer, ss.done = [], False, None, None, None
    ss.tags = {"subs": {}, "last": set(), "usual": set()}
    ss.pop("walkin_text", None)


def next_customer():
    reset_counter()
    ss.customer_key = None


def on_pick():
    if ss.get("cust_pick") is not None:
        reset_counter()
        ss.customer_key = ss.cust_pick


def submit(text: str):
    text = (text or "").strip()
    if not text or ss.busy or not ss.customer_key:  # no double submit while a turn is running
        return
    ss.messages.append({"role": "user", "content": text})
    ss.queued, ss.busy, ss.done = text, True, None


def on_chat_submit():
    submit(ss.get("chat_in"))


def on_retry():
    if ss.busy or not ss.messages or not ss.messages[-1].get("error"):
        return
    ss.messages.pop()
    last = next((m["content"] for m in reversed(ss.messages) if m["role"] == "user"), None)
    if last:
        ss.queued, ss.busy = last, True


def on_cancel_click():
    discard_pending()
    ss.messages.append({"role": "assistant", "content": "Theek hai, bill cancel kar diya.", "trace": [], "stats": {}})

# ---------- direct MCP call from the UI (bill edits: no LLM) ----------

async def _mcp(server_file: str, tool: str, args: dict) -> dict:
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "servers" / server_file)], cwd=str(ROOT))
    with open(os.devnull, "w") as errlog:
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                res = await session.call_tool(tool, args)
    text = "\n".join(c.text for c in res.content if getattr(c, "type", "") == "text")
    try:
        return {"error": text[:300]} if res.isError else json.loads(text)
    except json.JSONDecodeError:
        return {"error": text[:300]}


def set_qty(pid: int, delta: int = 0, remove: bool = False):
    """−/+/🗑 on the live bill: billing.update_draft_bill straight over MCP, then note it in the chat history."""
    b = load_bill(ss.pending_bill_id)
    if ss.busy or not b:
        return
    items = [{"product_id": i["product_id"], "qty": 0 if (remove and i["product_id"] == pid)
              else i["qty"] + (delta if i["product_id"] == pid else 0)} for i in b["items"]]
    items = [i for i in items if i["qty"] > 0]
    if not items:
        on_cancel_click()
        ss.messages[-1]["content"] = "Bill khaali ho gaya, isliye cancel kar diya."
        return
    t0 = time.perf_counter()
    args = {"bill_id": b["id"], "items": items}
    try:
        res = asyncio.run(_mcp("billing_server.py", "update_draft_bill", args))
    except Exception as e:  # noqa: BLE001
        res = {"error": f"{type(e).__name__}: {e}"}
    if "error" in res:
        ss.flash = "Bill update nahi hua, ek baar phir try kijiye."
        return
    trace = [{"server": "billing", "tool": "update_draft_bill", "args": args, "result_preview": json.dumps(res)[:300],
              "ms": round((time.perf_counter() - t0) * 1000), "mode": "ui", "model": None}]
    # The LLM reads this on the next turn, so a later "ek aur doodh" starts from the edited bill.
    msg = {"role": "assistant", "content": f"Bill updated at the counter:\n{res['bill_text']}", "ui_edit": True,
           "trace": trace, "stats": {"mcp_calls": 1}, "bill": load_bill(b["id"])}
    if ss.messages and ss.messages[-1].get("ui_edit"):
        ss.messages[-1] = msg  # several clicks in a row stay one chat line
    else:
        ss.messages.append(msg)


def turn_bill_id(trace: list) -> int | None:
    for t in reversed(trace):
        if t["tool"] in BILL_TOOLS:
            if t["args"].get("bill_id"):
                return int(t["args"]["bill_id"])
            m = re.search(r'"bill_id":\s*(\d+)', t.get("result_preview") or "")
            if m:
                return int(m.group(1))
    return None


def update_tags(trace: list):
    """Substitute / memory tags for the live bill, from this turn's tool calls."""
    for t in trace:
        if t["tool"] == "suggest_alternatives" and t["args"].get("product_id"):
            pid = int(t["args"]["product_id"])
            orig = q("SELECT name, category FROM products WHERE id = ? AND stock = 0", (pid,))
            if orig:
                alts = (t.get("result_preview") or "").partition('"alternatives"')[2]
                ids = {int(x) for x in re.findall(r'"product_id":(\d+)', alts)} - {pid}
                if not ids:  # preview cut short: tag same-category products
                    ids = {r["id"] for r in q("SELECT id FROM products WHERE category = ? AND id != ?", (orig[0]["category"], pid))}
                for i in ids:
                    ss.tags["subs"].setdefault(i, orig[0]["name"].split()[0])
        elif t["tool"] == "get_last_purchased":
            m = re.search(r'"found":true.*?"product_id":(\d+)', t.get("result_preview") or "")
            if m:
                ss.tags["last"].add(int(m.group(1)))
        elif t["tool"] == "get_purchase_history" and t["args"].get("customer_id"):
            h = get_purchase_history(int(t["args"]["customer_id"]), limit=1)
            ss.tags["usual"] |= {u["product_id"] for u in h.get("usual_items", [])}


BILL_LINE = re.compile(r"^\s*(🧾|\|.*\||\**\s*bill\s*#|[-=─_*]{3,}\s*$|\**\s*total\b|[-*•]?\s*\d+(\.\d+)?\s*[x×]\s+.*(@|=|₹))", re.I)


def split_reply(text: str, has_bill: bool) -> tuple[str, list[str]]:
    """(chat text without the plain-text bill, owner notes)."""
    keep, notes = [], []
    for line in text.split("\n"):
        if line.strip().lower().startswith("owner note:"):
            notes.append(line.split(":", 1)[1].strip())
        elif not (has_bill and BILL_LINE.match(line)):
            keep.append(line)
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip()
    return inr_text(body), notes


async def _turn(agent: KiranaAgent, history: list, context: dict):
    # Each Streamlit rerun gets a fresh event loop, so MCP sessions open and close inside it.
    try:
        await agent.start()
        return await agent.run_turn(history, context)
    finally:
        await agent.close()


def llm_history() -> list[dict]:
    """Chat history for the agent; consecutive same-role messages (UI bill edits) are merged."""
    out = []
    for m in ss.messages:
        if out and out[-1]["role"] == m["role"]:
            out[-1]["content"] += "\n\n" + m["content"]
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out

# ---------- data for the page ----------

def customer_options() -> dict:
    rows = q("""SELECT c.id, c.name, COUNT(DISTINCT p.bill_id) AS visits, MAX(p.purchased_at) AS last
                FROM customers c LEFT JOIN purchases p ON p.customer_id = c.id
                WHERE c.name != 'Walk-in' GROUP BY c.id ORDER BY c.id""")
    out = {}
    for r in rows:
        if r["last"]:
            days = (datetime.now().date() - datetime.fromisoformat(r["last"]).date()).days
            rel = "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago"
            out[r["id"]] = f"{r['name']} · {'Regular' if r['visits'] >= 2 else 'New'} · last visit {rel}"
        else:
            out[r["id"]] = f"{r['name']} · New · first visit"
    out[WALK_IN] = "➕ New walk-in"
    return out


def quick_items(customer: dict) -> list[dict]:
    """Usual items (memory) for a known customer, then the top 6 sellers of the last 30 days."""
    out = []
    if not customer.get("walk_in"):
        out = [{"name": u["name"], "usual": True} for u in get_purchase_history(customer["id"], limit=1).get("usual_items", [])]
    top = q("""SELECT pr.name FROM purchases p JOIN products pr ON pr.id = p.product_id
               WHERE p.purchased_at >= datetime('now', 'localtime', '-30 days') AND pr.stock > 0
               GROUP BY pr.id ORDER BY SUM(p.qty) DESC LIMIT 8""")
    names = {o["name"] for o in out}
    out += [{"name": r["name"], "usual": False} for r in top if r["name"] not in names][:6]
    return out


def short(name: str, words: int = 3) -> str:
    return " ".join(re.sub(r"\(.*?\)", "", name).split()[:words])


def alerts() -> tuple[list, list, int]:
    out = q("SELECT name FROM products WHERE stock = 0 ORDER BY name")
    low = q("SELECT name, stock FROM products WHERE stock > 0 AND stock <= reorder_level ORDER BY stock, name")
    n_drafts = q("SELECT COUNT(*) AS n FROM reorder_drafts WHERE status = 'draft'")[0]["n"]
    return out, low, n_drafts


def current_step() -> int:
    if not ss.customer_key:
        return 1
    if ss.pending_bill_id:
        return 3
    return 4 if ss.done else 2

# ---------- render pieces ----------

def render_internals(trace: list, stats: dict):
    servers = {t["server"] for t in trace}
    models = ", ".join(stats.get("models_used") or []) or ("no LLM (direct MCP call from the UI)" if any(t["mode"] == "ui" for t in trace)
                                                           else "no LLM (host workflow)")
    st.caption(f"{len(trace)} MCP calls across {len(servers)} servers · {stats.get('llm_calls', 0)} LLM calls · "
               f"model: {models} · {stats.get('tokens', {}).get('total', 0):,} tokens")
    if trace:
        df = pd.DataFrame([{"mode": t["mode"], "server": t["server"], "tool": t["tool"],
                            "args": json.dumps(t["args"], ensure_ascii=False), "ms": t["ms"], "model": t.get("model") or ""}
                           for t in trace])
        st.dataframe(df, hide_index=True, use_container_width=True)
    if stats.get("errors"):
        st.caption("Rotations / errors: " + " | ".join(stats["errors"]))


def bill_summary(snap: dict) -> str:
    b = load_bill(snap["id"])
    if not b:
        return f"<div class='ks-billsum muted'>🧾 Bill #{snap['id']} cancelled</div>"
    if b["status"] == "confirmed":
        return f"<div class='ks-billsum green'>🧾 Bill #{b['id']} confirmed · {inr(b['total'])}</div>"
    return f"<div class='ks-billsum'>🧾 Bill #{b['id']} ready · {inr(b['total'])} · see right →</div>"


def render_message(m: dict, last: bool):
    if m["role"] == "user":
        with st.chat_message("user", avatar="🧑"):
            st.markdown(f"<span class='ks-user'></span>{esc(m['content'])}", unsafe_allow_html=True)
        return
    with st.chat_message("assistant", avatar="🧔🏽"):
        if m.get("ui_edit"):
            b = load_bill(m["bill"]["id"]) or m["bill"]
            st.markdown(f"<div class='ks-billsum'>✏️ Bill #{b['id']} changed at the counter · {inr(b['total'])}</div>",
                        unsafe_allow_html=True)
        else:
            body, notes = split_reply(m["content"], bool(m.get("bill")))
            if body:
                st.markdown(body.replace("\n", "  \n"))
            if m.get("bill"):
                st.markdown(bill_summary(m["bill"]), unsafe_allow_html=True)
            for n in notes:
                st.markdown(f"<div class='ks-note'>📋 <b>Owner note:</b> {esc(inr_text(n))}</div>", unsafe_allow_html=True)
            if m.get("error") and last:
                st.button("🔁 Try again", key="retry", on_click=on_retry, disabled=ss.busy)
        trace, stats = m.get("trace") or [], m.get("stats") or {}
        if ss.get("internals"):
            render_internals(trace, stats)
        elif trace:
            n_srv = len({t["server"] for t in trace})
            st.markdown(f"<div class='ks-meta'>⚙️ {len(trace)} tool calls · {n_srv} systems updated</div>", unsafe_allow_html=True)


def step_bar(step: int):
    parts = []
    for i, name in enumerate(STEPS, 1):
        cls = "on" if i == step else "done" if i < step else ""
        mark = "✓" if i < step else "①②③④"[i - 1]
        parts.append(f"<span class='ks-step {cls}'>{mark} {name}</span>")
    st.markdown(f"<div class='ks-steps'>{'<i>→</i>'.join(parts)}</div>", unsafe_allow_html=True)


def alerts_popover():
    out, low, n_drafts = alerts()
    n = len(out) + len(low)
    with st.popover(f"⚠️ {n} alerts" if n else "✅ No alerts", use_container_width=True):
        st.markdown("**Stock alerts**")
        pills = "".join(f"<span class='ks-pill red'>⛔ {esc(r['name'])} · out</span>" for r in out)
        pills += "".join(f"<span class='ks-pill amber'>⚠️ {esc(r['name'])} · {r['stock']} left</span>" for r in low)
        st.markdown(pills or "<span class='ks-pill green'>✅ Sab stock theek hai</span>", unsafe_allow_html=True)
        st.markdown(f"<div class='ks-hint'>📨 Reorder drafts ready: <b>{n_drafts}</b></div>", unsafe_allow_html=True)
        st.page_link(DASH_PAGE, label="Open Store dashboard", icon="📊")


def customer_card(customer: dict):
    if customer.get("walk_in"):
        st.markdown("<div class='ks-card'><h4>Customer</h4><div class='ks-name'>👋 Walk-in</div>"
                    "<span class='ks-pill green'>New customer</span>"
                    "<div class='ks-muted' style='margin-top:8px'>Koi purani history nahi. Top sellers neeche quick-add mein hain.</div></div>",
                    unsafe_allow_html=True)
        return
    h = get_purchase_history(customer["id"], limit=50)
    span = q("SELECT MIN(purchased_at) AS first, MAX(purchased_at) AS last, COUNT(DISTINCT bill_id) AS visits "
             "FROM purchases WHERE customer_id = ?", (customer["id"],))[0]
    phone = q("SELECT phone FROM customers WHERE id = ?", (customer["id"],))[0]["phone"]
    if not span["visits"]:
        tag = "<span class='ks-pill green'>New customer</span>"
        body = "<div class='ks-muted' style='margin-top:6px'>Pehli baar aaye hain. Welcome!</div>"
    else:
        first = datetime.fromisoformat(span["first"])
        tag = f"<span class='ks-pill'>⭐ Regular · {span['visits']} visits</span>"
        pills = "".join(f"<span class='ks-pill'>{esc(u['name'])}</span>" for u in h.get("usual_items", []))
        hint = ""
        m = re.match(r"buys (.+) most (\w+?)s \(", h.get("pattern") or "")
        if m:
            hint = f"<div class='ks-hint'>💡 Usually buys {esc(m.group(1))} on {m.group(2)}s</div>"
        body = (f"<div style='margin-top:8px'><div class='ks-kv'><span>Regular since</span><span>{first:%b %Y}</span></div>"
                f"<div class='ks-kv'><span>Last visit</span><span>{nice_date(span['last'])}</span></div></div>"
                f"<div class='ks-muted' style='margin-top:8px'>Usual items</div><div>{pills or '–'}</div>{hint}")
    phone_s = f"<div class='ks-muted'>📞 {esc(phone)}</div>" if phone else ""
    st.markdown(f"<div class='ks-card'><h4>Customer</h4><div class='ks-name'>{esc(customer['name'])}</div>{phone_s}{tag}{body}</div>",
                unsafe_allow_html=True)


def live_bill_card(customer: dict | None):
    with st.container(key="bill_card"):
        st.markdown("<h4 class='ks-h4'>Live bill</h4>", unsafe_allow_html=True)
        b = load_bill(ss.pending_bill_id)
        if b:
            st.markdown(f"<div class='ks-rhead'><span>🧾 Bill #{b['id']}</span><span class='ks-badge draft'>Draft · check with customer</span></div>",
                        unsafe_allow_html=True)
            with st.container(key="bill_rows"):
                for it in b["items"]:
                    pid = it["product_id"]
                    tag = ""
                    if pid in ss.tags["subs"]:
                        tag = f"<span class='ks-tag sub'>🔁 Substitute for {esc(ss.tags['subs'][pid])}</span>"
                    elif pid in ss.tags["last"]:
                        tag = "<span class='ks-tag mem'>🧠 Last time</span>"
                    elif pid in ss.tags["usual"]:
                        tag = "<span class='ks-tag mem'>⭐ Usual</span>"
                    c = st.columns([4, 1, 0.8, 1, 1.6, 1], vertical_alignment="center", gap="small")
                    c[0].markdown(f"<div class='ks-iname'>{esc(it['name'])}<br><small>{inr(it['price'])} each</small> {tag}</div>",
                                  unsafe_allow_html=True)
                    c[1].button("➖", key=f"dec{pid}", on_click=set_qty, args=(pid, -1), disabled=ss.busy, help="Ek kam karo")
                    c[2].markdown(f"<div class='ks-qty'>{esc(it['qty'])}</div>", unsafe_allow_html=True)
                    c[3].button("➕", key=f"inc{pid}", on_click=set_qty, args=(pid, 1), disabled=ss.busy, help="Ek aur")
                    c[4].markdown(f"<div class='ks-amt'>{inr(it['amount'])}</div>", unsafe_allow_html=True)
                    c[5].button("🗑", key=f"rm{pid}", on_click=set_qty, args=(pid, 0, True), disabled=ss.busy, help="Hatao")
            st.markdown(f"<div class='ks-total big'><span>Total</span><span>{inr(b['total'])}</span></div>", unsafe_allow_html=True)
            st.button(f"✅ Confirm · {inr(b['total'])}", type="primary", use_container_width=True, key="confirm",
                      on_click=submit, args=("haan",), disabled=ss.busy)
            st.button("❌ Cancel bill", use_container_width=True, key="cancel_bill", on_click=on_cancel_click, disabled=ss.busy)
        elif ss.done and (done := load_bill(ss.done["bill_id"])):
            st.markdown(f"<div class='ks-paid'>✅ Paid · Confirmed <span>{inr(done['total'])}</span></div>", unsafe_allow_html=True)
            st.markdown(receipt_html(done), unsafe_allow_html=True)
            ups = "".join(f"<li>{esc(u)}</li>" for u in ss.done["updates"])
            st.markdown(f"<div class='ks-muted' style='margin-top:10px'>What got updated</div><ul class='ks-updates'>{ups}</ul>",
                        unsafe_allow_html=True)
            st.button("Next customer →", type="primary", icon="👋", use_container_width=True, key="next_cust",
                      on_click=next_customer, disabled=ss.busy)
        else:
            msg = ("Pehle customer chuniye, phir order boliye." if not customer
                   else "Order boliye ya neeche quick-add dabaiye. Bill yahan banega.")
            st.markdown(f"<div class='ks-empty small'><div class='big'>🧾</div><b>Abhi koi bill nahi</b>"
                        f"<div class='ks-muted'>{msg}</div></div>", unsafe_allow_html=True)


COUNTER_CSS = """<style>
.ks-steps { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; background: var(--ks-surface); border: 1px solid var(--ks-border);
  border-radius: 999px; padding: 5px 6px; box-shadow: var(--ks-shadow); }
.ks-steps i { font-style: normal; color: var(--ks-muted); }
.ks-step { padding: 6px 14px; border-radius: 999px; font-size: .95rem; font-weight: 600; color: var(--ks-muted); }
.ks-step.on { background: var(--ks-saffron); color: #fff; }
.ks-step.done { background: var(--ks-green-soft); color: var(--ks-green); }
.st-key-cust_box { background: var(--ks-surface); border: 1px solid var(--ks-border); border-left: 6px solid var(--ks-saffron);
  border-radius: 16px; padding: 16px 20px; box-shadow: var(--ks-shadow); }
.ks-pick-title { font-size: 1.15rem; font-weight: 700; color: var(--ks-text); }
.st-key-bill_card { background: var(--ks-surface); border: 1px solid var(--ks-border); border-radius: 16px; padding: 16px 18px;
  box-shadow: var(--ks-shadow); margin-bottom: 14px; gap: .5rem; }
.ks-h4 { margin: 0; font-size: .8rem; letter-spacing: .08em; text-transform: uppercase; color: var(--ks-muted); font-weight: 600; padding: 0; }
.st-key-bill_rows { border-top: 1px solid var(--ks-border); padding-top: 4px; gap: .25rem; }
.st-key-bill_rows [data-testid="stHorizontalBlock"] { gap: 4px; }
.st-key-bill_rows [data-testid="stColumn"] { min-width: 0; }
.st-key-bill_rows button { min-height: 34px; padding: 0 2px !important; font-size: .85rem; width: 100%; min-width: 0; }
.st-key-bill_rows [data-testid="stHorizontalBlock"] { border-bottom: 1px dashed var(--ks-border); padding: 6px 0; }
.st-key-bill_rows [data-testid="stMarkdownContainer"] { margin-bottom: 0; }
.ks-iname { font-size: .97rem; font-weight: 600; line-height: 1.35; color: var(--ks-text); }
.ks-iname .ks-tag { display: table; }
.ks-iname small { color: var(--ks-muted); font-weight: 500; font-size: .82rem; }
.ks-qty { text-align: center; font-size: 1.05rem; font-weight: 700; color: var(--ks-text); }
.ks-amt { text-align: right; font-size: .98rem; font-weight: 600; font-variant-numeric: tabular-nums; color: var(--ks-text); }
.ks-tag { display: inline-block; border-radius: 999px; padding: 1px 8px; font-size: .74rem; font-weight: 600; margin-top: 2px; }
.ks-tag.sub { background: var(--ks-amber-soft); color: var(--ks-amber); }
.ks-tag.mem { background: var(--ks-green-soft); color: var(--ks-green); }
.ks-total.big { font-size: 1.35rem; margin: 4px 0 6px; }
.ks-paid { display: flex; justify-content: space-between; align-items: center; background: var(--ks-green-soft); color: var(--ks-green);
  border-radius: 12px; padding: 12px 14px; font-weight: 700; font-size: 1.2rem; }
.ks-updates { margin: 4px 0 0 0; padding-left: 20px; font-size: .95rem; color: var(--ks-text); }
.ks-billsum { display: inline-block; background: var(--ks-saffron-soft); color: var(--ks-text); border-radius: 10px; padding: 6px 12px;
  font-size: .95rem; font-weight: 600; margin-top: 2px; }
.ks-billsum.green { background: var(--ks-green-soft); color: var(--ks-green); }
.ks-billsum.muted { background: var(--ks-surface2); color: var(--ks-muted); }
.ks-empty.small { padding: 14px 6px 6px; } .ks-empty.small .big { font-size: 2rem; }
.st-key-quick { gap: 6px; }
.st-key-quick .stButton > button { border-radius: 999px; min-height: 34px; padding: 2px 12px; font-size: .9rem; font-weight: 500; }
.ks-quick-label { font-size: .85rem; color: var(--ks-muted); margin: 2px 0 -4px; }
[data-testid="stChatMessage"] p, [data-testid="stChatMessage"] li { font-size: 15.5px; }
[data-testid="stChatMessage"] { max-width: 92%; }
.ks-muted { font-size: .92rem; } .ks-kv { font-size: .95rem; } .ks-pill { font-size: .85rem; } .ks-note { font-size: .92rem; }
.ks-meta { font-size: .8rem; }
</style>"""


def counter_page():
    st.markdown(COUNTER_CSS, unsafe_allow_html=True)
    if ss.get("toast"):
        st.toast(ss.pop("toast"), icon="✅")
    if ss.get("flash"):
        st.toast(ss.pop("flash"), icon="⚠️")

    labels = customer_options()
    key = ss.customer_key if ss.customer_key in labels else None
    ss.customer_key = key
    if key == WALK_IN:
        customer = ss.walkin_customer or {"id": walk_in_customer_id(), "name": "Walk-in", "walk_in": True}
    elif key is not None:
        customer = {"id": key, "name": labels[key].split(" · ")[0]}
    else:
        customer = None
    now = datetime.now()

    # ---------- header, steps, alerts ----------

    header()
    s1, s2 = st.columns([5, 1], vertical_alignment="center")
    with s1:
        step_bar(current_step())
    with s2:
        alerts_popover()

    # ---------- ① customer first ----------

    if customer is None:
        with st.container(key="cust_box"):
            st.markdown("<div class='ks-pick-title'>① Kaun aaya hai? Customer chuniye</div>"
                        "<div class='ks-muted'>Naam type karke search kijiye, ya naye customer ke liye “New walk-in”.</div>",
                        unsafe_allow_html=True)
            st.selectbox("Customer at counter", list(labels), index=None, key="cust_pick", on_change=on_pick,
                         format_func=lambda k: labels[k], placeholder="🔍 Search customer…", label_visibility="collapsed")
    else:
        c1, c2, c3 = st.columns([3.2, 3, 1.2], vertical_alignment="center")
        sub = labels[key].split(" · ", 1)[1] if key != WALK_IN else ("New customer" if ss.walkin_customer else "no history")
        name = customer["name"] if key != WALK_IN or ss.walkin_customer else "👋 Walk-in"
        c1.markdown(f"<span class='ks-chip'><i>👤</i>{esc(name)} <small>· {esc(sub)}</small></span>", unsafe_allow_html=True)
        if key == WALK_IN and not ss.walkin_customer:
            c2.text_input("Name / phone (optional)", key="walkin_text", placeholder="Name / phone (optional), e.g. Neha 98765 43210",
                          disabled=ss.busy, label_visibility="collapsed")
        c3.button("Change", icon="🔄", key="change_cust", on_click=next_customer, disabled=ss.busy, use_container_width=True,
                  help="Doosra customer chuniye (draft bill cancel ho jayega)")

    left, right = st.columns([3, 2.3], gap="large")

    # ---------- ② chat ----------

    with left:
        chat = st.container(height=460, border=False)
        with chat:
            st.markdown("<span class='ks-chat-top'></span>", unsafe_allow_html=True)
            if customer is None:
                st.markdown("<div class='ks-empty'><div class='big'>👆</div><h3>Pehle customer chuniye</h3>"
                            "<div class='ks-muted'>Upar se customer chunte hi yahan order le sakte hain.</div></div>",
                            unsafe_allow_html=True)
            elif not ss.messages:
                st.markdown(f"<div class='ks-empty'><div class='big'>🙏</div><h3>Namaste{'' if customer.get('walk_in') else ' ' + esc(customer['name'].split()[0]) + ' ji'}! Kya chahiye aaj?</h3>"
                            "<div class='ks-muted'>Hinglish mein order boliye, ya neeche se ek try kijiye.</div></div>",
                            unsafe_allow_html=True)
                for i, s in enumerate(SAMPLES[1:] if customer.get("walk_in") else SAMPLES):
                    st.button(f"💬 {s}", key=f"sample{i}", on_click=submit, args=(s,), use_container_width=True, disabled=ss.busy)
            for i, m in enumerate(ss.messages):
                render_message(m, last=i == len(ss.messages) - 1)
            thinking = st.empty()

        hint = ("Pehle customer chuniye…" if customer is None
                else "Kuch badalna hai? e.g. 'Maggi hata do' ya 'ek aur doodh'" if ss.pending_bill_id
                else "Order boliye… e.g. 'do Maggi aur ek doodh'")
        st.chat_input(hint, key="chat_in", on_submit=on_chat_submit, disabled=ss.busy or customer is None)

        if customer is not None:
            items = quick_items(customer)
            st.markdown("<div class='ks-quick-label'>Quick add" + ("" if customer.get("walk_in") else " · ⭐ = usual") + "</div>",
                        unsafe_allow_html=True)
            with st.container(key="quick", horizontal=True):
                for i, it in enumerate(items):
                    st.button(f"{'⭐' if it['usual'] else '➕'} {short(it['name'])}", key=f"quick{i}", on_click=submit,
                              args=(f"1 {it['name']}",), disabled=ss.busy, help=f"Bhejo: 1 {it['name']}")

        # keep the newest message in view (a changing nonce makes Streamlit re-run the snippet on every rerun)
        ss.nonce = ss.get("nonce", 0) + 1
        components.html(f"""<script>// {ss.nonce}
        const go = () => {{ let e = window.parent.document.querySelector('.ks-chat-top');
          while (e && !['auto', 'scroll'].includes(getComputedStyle(e).overflowY)) e = e.parentElement;
          if (e) e.scrollTop = e.scrollHeight; }};
        [50, 300, 800].forEach(t => setTimeout(go, t));</script>""", height=0)

    # ---------- ③ live bill / ④ done ----------

    with right:
        live_bill_card(customer)
        if customer is not None:
            customer_card(customer)

    # ---------- run the queued turn ----------

    if ss.queued and customer is not None:
        text, ss.queued = ss.queued, None
        if key == WALK_IN and not ss.walkin_customer and (ss.get("walkin_text") or "").strip():
            raw = ss.walkin_text.strip()
            phone = "".join(c for c in raw if c.isdigit())
            name = re.sub(r"[\d+\-() ]{4,}", " ", raw).strip() or "Customer"
            r = create_customer(name, phone if len(phone) >= 4 else "")
            if r.get("customer_id"):
                ss.walkin_customer = customer = {"id": r["customer_id"], "name": r["name"]}
        context = {"customer": customer, "weekday": now.strftime("%A"), "pending_bill_id": ss.pending_bill_id}
        agent, out, history = ss.agent, {}, llm_history()  # the worker thread must not touch session_state
        agent.ui_steps = []

        def work():
            try:
                out["result"] = asyncio.run(_turn(agent, history, context))
            except Exception as e:  # noqa: BLE001
                out["exc"] = e

        th = threading.Thread(target=work, daemon=True)
        th.start()
        with thinking.container():
            with st.status("💭 Order samajh rahe hain…", expanded=True) as status:
                seen, last_label = 0, None
                while th.is_alive() or seen < len(agent.ui_steps):
                    for tool in agent.ui_steps[seen:]:
                        label = FRIENDLY.get(tool)
                        if label and label != last_label:
                            st.write(label)
                            status.update(label=label)
                            last_label = label
                    seen = len(agent.ui_steps)
                    time.sleep(0.25)
                th.join()
                status.update(label="Ho gaya!", state="complete")
        if "result" in out:
            reply, trace, pending = out["result"]
            stats = dict(agent.last_stats or {})
        else:  # never show a stack trace at the counter
            e = out.get("exc")
            reply, trace, pending = "Maaf kijiye, abhi system mein dikkat hai. Thodi der mein phir try karein.", [], ss.pending_bill_id
            stats = {"errors": [f"{type(e).__name__}: {str(e)[:200]}"]}
        ss.pending_bill_id = pending
        update_tags(trace)
        msg = {"role": "assistant", "content": reply, "trace": trace, "stats": stats, "bill": load_bill(turn_bill_id(trace))}
        if reply.startswith("Maaf kijiye"):
            msg["error"] = True
            msg["content"] = reply + " Neeche 'Try again' dabaiye."
        ss.messages.append(msg)
        confirmed = next((t for t in trace if t["tool"] == "confirm_bill" and '"status":"confirmed"' in (t.get("result_preview") or "")), None)
        if confirmed and not pending:
            tools = {t["tool"]: t for t in trace}
            ups = []
            if "deduct_stock" in tools:
                n = len(tools["deduct_stock"]["args"].get("items", []))
                ups.append(f"📦 Stock deducted · {n} item{'s' if n != 1 else ''}")
            if "record_purchase" in tools:
                ups.append("🧠 Purchase saved" + ("" if customer.get("walk_in") else f" to {customer['name'].split()[0]}'s history"))
            low = re.search(r"low stock: (.+?)\. Reorder draft ready for (.+?)\.", reply)
            ups.append(f"⚠️ Low stock: {low.group(1)}" if low else "✅ Stock theek hai, koi reorder nahi chahiye")
            if low:
                ups.append(f"📨 Reorder draft ready · {low.group(2)} (dashboard pe dekhiye)")
            ss.done = {"bill_id": confirmed["args"]["bill_id"], "updates": ups}
            ss.toast = "Stock updated" + (f" · Reorder draft ready for {low.group(2)}" if low else "")
        ss.busy = False
        st.rerun()

# ---------- app ----------

ss.setdefault("internals", False)
for k in ("internals", "walkin_text"):  # keep widget values when switching pages
    if k in ss:
        ss[k] = ss[k]
ss.palette = apply_theme()
COUNTER_PAGE = st.Page(counter_page, title="Counter", icon="🛒", url_path="counter", default=True)
DASH_PAGE = st.Page(dashboard_page, title="Store dashboard", icon="📊", url_path="dashboard")
page = st.navigation([COUNTER_PAGE, DASH_PAGE], position="sidebar")
with st.sidebar:
    st.toggle("🔍 Show agent internals (for judges)", key="internals")
    if ss.get("internals"):
        stats = ss.agent.last_stats or {}
        groq = [p["model"] for p in ss.agent._turn_order()]
        st.caption("Model in use")
        st.code(stats.get("model") or (groq[0] if groq else "none"), language=None)
        if stats.get("fallback_used"):
            st.caption("⚠️ Gemini fallback was used last turn")
    with st.expander("🧪 Demo controls"):
        if st.button("🔄 Reset demo data", use_container_width=True, disabled=ss.busy):
            next_customer()
            seed(reset=True)
            st.toast("Demo data reset")
            st.rerun()
page.run()
