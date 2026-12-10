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
from ui_common import apply_theme, brand_html, esc, inr, inr_text, load_bill, nice_date, q  # noqa: E402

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

st.set_page_config(layout="wide", page_title="Kirana Saathi", page_icon="🛒", initial_sidebar_state="collapsed")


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
ss.setdefault("messages", [])  # [{role, content, trace?, stats?, snap?, error?, ui_edit?}]
ss.setdefault("pending_bill_id", None)
ss.setdefault("done", None)  # {bill_id, updates: [..]} after a confirm (step 4)
ss.setdefault("tags", {"subs": {}, "last": set(), "usual": set(), "oos": set()})  # live-bill tags, from tool results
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
    ss.tags = {"subs": {}, "last": set(), "usual": set(), "oos": set()}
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
    if delta > 0 and pid not in {i["product_id"] for i in b["items"]}:  # quick-add of a new item: append it
        items.append({"product_id": pid, "qty": delta})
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
           "trace": trace, "stats": {"mcp_calls": 1}, "snap": snapshot(load_bill(b["id"]))}
    if ss.messages and ss.messages[-1].get("ui_edit"):
        ss.messages[-1] = msg  # several clicks in a row stay one chat line
    else:
        ss.messages.append(msg)


def snapshot(b: dict | None) -> dict | None:
    """Bill status/total AT THE TIME of a chat message (the chip must not change when the bill does later)."""
    return {"bill_id": b["id"], "status": b["status"], "total": b["total"]} if b else None


def on_quick(pid: int, name: str):
    """Quick-add chip. With a draft open: +1 of that item straight on the bill (no LLM, never replaces the order).
    No draft yet, or the item is out of stock: send "1 <name>" to the agent (it makes the bill / picks a substitute)."""
    in_stock = q("SELECT 1 FROM products WHERE id = ? AND stock > 0", (pid,))
    if ss.pending_bill_id and in_stock and load_bill(ss.pending_bill_id):
        set_qty(pid, 1)
    else:
        submit(f"1 {name}")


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
                ss.tags["oos"].add(pid)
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
    """{key: (name, status)} for the picker and the customer chip."""
    rows = q("""SELECT c.id, c.name, COUNT(DISTINCT p.bill_id) AS visits, MAX(p.purchased_at) AS last
                FROM customers c LEFT JOIN purchases p ON p.customer_id = c.id
                WHERE c.name != 'Walk-in' GROUP BY c.id ORDER BY c.id""")
    out = {}
    for r in rows:
        if r["last"]:
            days = (datetime.now().date() - datetime.fromisoformat(r["last"]).date()).days
            rel = "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago"
            out[r["id"]] = (r["name"], f"Regular · last visit {rel}")
        else:
            out[r["id"]] = (r["name"], "New customer")
    out[WALK_IN] = ("➕ New walk-in", "New customer")
    return out


# Short chip labels; anything not listed loses brand prefix / size / brackets and keeps 2 words.
CHIP_NAMES = {"Maggi": "Maggi", "Mother Dairy": "Mother Dairy milk", "Amul Taaza": "Amul milk", "Nandini": "Nandini milk",
              "Modern White Bread": "Bread", "Harvest Gold": "Brown bread", "Farm Eggs Tray": "Eggs tray", "Farm Eggs": "Eggs",
              "Good Day": "Good Day", "Sugar Loose": "Sugar", "Tata Tea": "Tata Tea", "Red Label": "Red Label"}


def chip_label(name: str) -> str:
    for k, v in CHIP_NAMES.items():
        if k in name:
            return v
    s = re.sub(r"\(.*?\)|\b\d+(\.\d+)?\s*(g|kg|ml|l|pcs)\b|^Britannia\s+|\bBiscuits?\b", "", name, flags=re.I)
    return " ".join(s.split()[:2])


def quick_items(customer: dict) -> list[dict]:
    """Usual items (memory) for a known customer, then the top sellers of the last 30 days."""
    out = []
    if not customer.get("walk_in"):
        out = [{"id": u["product_id"], "name": u["name"], "usual": True} for u in get_purchase_history(customer["id"], limit=1).get("usual_items", [])]
    top = q("""SELECT pr.id, pr.name FROM purchases p JOIN products pr ON pr.id = p.product_id
               WHERE p.purchased_at >= datetime('now', 'localtime', '-30 days') AND pr.stock > 0
               GROUP BY pr.id ORDER BY SUM(p.qty) DESC LIMIT 8""")
    names = {o["name"] for o in out}
    out += [{"id": r["id"], "name": r["name"], "usual": False} for r in top if r["name"] not in names][:6]
    return out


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


def done_updates(bill_id: int, customer: dict, trace: list, reply: str) -> list[tuple[str, str]]:
    """'What got updated' rows: low stock only for items in THIS bill, plus out-of-stock items the customer asked for."""
    tools = {t["tool"]: t for t in trace}
    ups = []
    if "deduct_stock" in tools:
        n = len(tools["deduct_stock"]["args"].get("items", []))
        ups.append(("📦", f"Stock deducted · {n} item{'s' if n != 1 else ''}"))
    if "record_purchase" in tools:
        ups.append(("🧠", "Purchase saved" + ("" if customer.get("walk_in") else f" to {customer['name'].split()[0]}'s history")))
    b = load_bill(bill_id) or {"items": []}
    ids = [i["product_id"] for i in b["items"]]
    low = q(f"SELECT name, stock FROM products WHERE id IN ({','.join('?' * len(ids))}) AND stock <= reorder_level ORDER BY stock",
            tuple(ids)) if ids else []
    oos = q(f"SELECT name FROM products WHERE id IN ({','.join('?' * len(ss.tags['oos']))}) AND stock = 0",
            tuple(ss.tags["oos"])) if ss.tags["oos"] else []
    flagged = [f"{chip_label(r['name'])} (out)" for r in oos] + [f"{chip_label(r['name'])} ({r['stock']} left)" for r in low]
    ups.append(("⚠️", "Low stock: " + ", ".join(flagged)) if flagged else ("✅", "Stock theek hai, koi reorder nahi"))
    m = re.search(r"Reorder draft ready for (.+?)\.", reply)
    if m and flagged:
        ups.append(("📨", f"Reorder draft ready · {m.group(1)}"))
    return ups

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
        st.dataframe(df, hide_index=True, width="stretch")
    if stats.get("errors"):
        st.caption("Rotations / errors: " + " | ".join(stats["errors"]))


def md(text: str) -> str:
    """Escaped text with **bold** and line breaks, for the chat bubbles."""
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(text)).replace("\n", "<br>")


def bill_chip(m: dict) -> str:
    """Bill status as it was when this message was written (snapshot), never re-read from the DB."""
    snap = m.get("snap") or ({"bill_id": m["bill"]["id"], "status": m["bill"]["status"], "total": m["bill"]["total"]}
                             if m.get("bill") else None)
    if not snap:
        return ""
    n, total = snap["bill_id"], inr(snap["total"])
    if m.get("ui_edit"):
        return f"<div class='ks-billsum'>✏️ Bill #{n} changed at the counter · {total}</div>"
    if snap["status"] == "confirmed":
        return f"<div class='ks-billsum green'>✅ Bill #{n} confirmed · {total}</div>"
    return f"<div class='ks-billsum'>🧾 Bill #{n} ready · {total} · Draft</div>"


def render_message(m: dict, last: bool):
    if m["role"] == "user":
        st.markdown(f"<div class='ks-row user'><div class='ks-av'>🧑</div><div class='ks-bub'>{md(m['content'])}</div></div>",
                    unsafe_allow_html=True)
        return
    chip = bill_chip(m)
    body, notes = ("", []) if m.get("ui_edit") else split_reply(m["content"], bool(chip))
    parts = [f"<div>{md(body)}</div>" if body else "", chip]
    parts += [f"<div class='ks-note'>📋 <b>Owner note:</b> {esc(inr_text(n))}</div>" for n in notes]
    trace, stats = m.get("trace") or [], m.get("stats") or {}
    if trace and not ss.get("internals"):
        parts.append(f"<div class='ks-meta'>⚙️ {len(trace)} tool calls · {len({t['server'] for t in trace})} systems updated</div>")
    st.markdown(f"<div class='ks-row bot'><div class='ks-av'>🧔🏽</div><div class='ks-bub'>{''.join(parts)}</div></div>",
                unsafe_allow_html=True)
    if m.get("error") and last:
        st.button("🔁 Try again", key="retry", on_click=on_retry, disabled=ss.busy)
    if ss.get("internals") and (trace or stats):
        render_internals(trace, stats)


def steps_html(step: int) -> str:
    parts = []
    for i, name in enumerate(STEPS, 1):
        cls = "on" if i == step else "done" if i < step else ""
        parts.append(f"<span class='ks-step {cls}'>{'✓' if i < step else i} {name}</span>")
    return f"<div class='ks-steps'>{''.join(parts)}</div>"


def alerts_popover():
    out, low, n_drafts = alerts()
    n = len(out) + len(low)
    with st.popover(f"⚠️ {n}" if n else "✅ 0", help="Stock alerts"):
        st.markdown("**Stock alerts**")
        pills = "".join(f"<span class='ks-pill red'>⛔ {esc(r['name'])} · out</span>" for r in out)
        pills += "".join(f"<span class='ks-pill amber'>⚠️ {esc(r['name'])} · {r['stock']} left</span>" for r in low)
        st.markdown(pills or "<span class='ks-pill green'>✅ Sab stock theek hai</span>", unsafe_allow_html=True)
        st.markdown(f"<div class='ks-hint'>📨 Reorder drafts ready: <b>{n_drafts}</b></div>", unsafe_allow_html=True)
        st.page_link(DASH_PAGE, label="Open Store dashboard", icon="📊")


def customer_card(customer: dict):
    """Memory card under the empty bill (step 2 only, so the right column never grows past the screen)."""
    if customer.get("walk_in"):
        return
    h = get_purchase_history(customer["id"], limit=50)
    span = q("SELECT MIN(purchased_at) AS first, MAX(purchased_at) AS last, COUNT(DISTINCT bill_id) AS visits "
             "FROM purchases WHERE customer_id = ?", (customer["id"],))[0]
    if not span["visits"]:
        st.markdown("<div class='ks-card'><div class='ks-card-title'>Customer</div>"
                    "<div class='ks-muted'>Pehli baar aaye hain. Koi purani history nahi.</div></div>", unsafe_allow_html=True)
        return
    first = datetime.fromisoformat(span["first"])
    pills = "".join(f"<span class='ks-pill'>{esc(chip_label(u['name']))}</span>" for u in h.get("usual_items", []))
    m = re.match(r"buys (.+) most (\w+?)s \(", h.get("pattern") or "")
    hint = f"<div class='ks-hint'>💡 Usually buys {esc(m.group(1))} on {m.group(2)}s</div>" if m else ""
    st.markdown(f"<div class='ks-card'><div class='ks-card-title'>Customer memory</div>"
                f"<div class='ks-kv'><span>Regular since</span><span>{first:%b %Y} · {span['visits']} visits</span></div>"
                f"<div class='ks-kv'><span>Last visit</span><span>{nice_date(span['last'])}</span></div>"
                f"<div class='ks-muted' style='margin-top:8px'>Usual items</div><div>{pills or '–'}</div>{hint}</div>",
                unsafe_allow_html=True)


BILL_COLS = [3.4, 0.75, 0.6, 0.75, 1.0, 1.15, 0.7]  # item, −, qty, +, rate, amount, 🗑


def bill_head(b: dict, status: str) -> str:
    return (f"<div class='ks-bill-title'>Bill</div><div class='ks-bill-no'><span>Bill #{b['id']}</span>"
            f"<span class='ks-status {status.lower()}'>{status}</span><small>{esc(b.get('customer') or '')}</small></div>")


def bill_table(b: dict) -> str:
    rows = "".join(f"<tr><td>{esc(i['name'])}</td><td class='n'>{esc(i['qty'])}</td><td class='n'>{inr(i['price'])}</td>"
                   f"<td class='n'>{inr(i['amount'])}</td></tr>" for i in b["items"])
    return (f"<table class='ks-btable'><thead><tr><th>Item</th><th class='n'>Qty</th><th class='n'>Rate</th>"
            f"<th class='n'>Amount</th></tr></thead><tbody>{rows}</tbody></table>"
            f"<div class='ks-btotal'><span>Total</span><span>{inr(b['total'])}</span></div>")


def live_bill_card(customer: dict | None):
    with st.container(key="bill_card", gap=None):
        b = load_bill(ss.pending_bill_id)
        if b:
            st.markdown(bill_head(b, "Draft"), unsafe_allow_html=True)
            with st.container(key="bill_rows", gap=None):
                h = st.columns(BILL_COLS, vertical_alignment="center", gap="small")
                for col, label, cls in ((h[0], "Item", ""), (h[2], "Qty", "c"), (h[4], "Rate", "n"), (h[5], "Amount", "n")):
                    col.markdown(f"<div class='ks-th {cls}'>{label}</div>", unsafe_allow_html=True)
                for it in b["items"]:
                    pid = it["product_id"]
                    tag = ""
                    if pid in ss.tags["subs"]:
                        tag = f"<span class='ks-tag sub'>🔁 Substitute for {esc(ss.tags['subs'][pid])}</span>"
                    elif pid in ss.tags["last"]:
                        tag = "<span class='ks-tag mem'>🧠 Last time</span>"
                    elif pid in ss.tags["usual"]:
                        tag = "<span class='ks-tag mem'>⭐ Usual</span>"
                    c = st.columns(BILL_COLS, vertical_alignment="center", gap="small")
                    c[0].markdown(f"<div class='ks-iname'>{esc(it['name'])}{tag}</div>", unsafe_allow_html=True)
                    c[1].button("−", key=f"dec{pid}", on_click=set_qty, args=(pid, -1), disabled=ss.busy, help="Ek kam karo")
                    c[2].markdown(f"<div class='ks-qty'>{esc(it['qty'])}</div>", unsafe_allow_html=True)
                    c[3].button("+", key=f"inc{pid}", on_click=set_qty, args=(pid, 1), disabled=ss.busy, help="Ek aur")
                    c[4].markdown(f"<div class='ks-num'>{inr(it['price'])}</div>", unsafe_allow_html=True)
                    c[5].markdown(f"<div class='ks-num'><b>{inr(it['amount'])}</b></div>", unsafe_allow_html=True)
                    c[6].button("🗑", key=f"rm{pid}", on_click=set_qty, args=(pid, 0, True), disabled=ss.busy, help="Hatao")
            st.markdown(f"<div class='ks-btotal'><span>Total</span><span>{inr(b['total'])}</span></div>", unsafe_allow_html=True)
            st.button(f"✅ Confirm · {inr(b['total'])}", type="primary", width="stretch", key="confirm",
                      on_click=submit, args=("haan",), disabled=ss.busy)
            st.button("Cancel bill", width="stretch", key="cancel_bill", on_click=on_cancel_click, disabled=ss.busy)
        elif ss.done and (done := load_bill(ss.done["bill_id"])):
            ups = "".join(f"<div><span>{i}</span>{esc(t)}</div>" for i, t in ss.done["updates"])
            st.markdown(bill_head(done, "Confirmed") + bill_table(done)
                        + f"<div class='ks-ups-title'>What got updated</div><div class='ks-ups'>{ups}</div>",
                        unsafe_allow_html=True)
            st.button("Next customer →", type="primary", width="stretch", key="next_cust",
                      on_click=next_customer, disabled=ss.busy)
        else:
            msg = ("Pehle customer chuniye, phir order boliye." if not customer
                   else "Order boliye ya quick-add dabaiye. Bill yahan banega.")
            st.markdown(f"<div class='ks-bill-title'>Bill</div><div class='ks-empty small'><div class='big'>🧾</div>"
                        f"<b>Abhi koi bill nahi</b><div class='ks-muted'>{msg}</div></div>", unsafe_allow_html=True)


COUNTER_CSS = """<style>
/* context row */
.st-key-ctx { min-height: 44px; margin-bottom: 8px; }
.st-key-ctx > div:last-child { margin-left: auto; }
.st-key-ctx button { min-height: 32px; padding: 4px 8px; color: var(--ks-saffron); font-weight: 600; }
.st-key-ctx [data-testid="stMarkdownContainer"], .st-key-quick [data-testid="stMarkdownContainer"] { margin: 0; }
.st-key-ctx [data-testid="stMarkdownContainer"] p { margin: 0; }
.ks-cchip { display: flex; width: fit-content; align-items: center; gap: 8px; background: var(--ks-surface); border: 1px solid var(--ks-border);
  border-radius: 999px; padding: 4px 16px 4px 4px; white-space: nowrap; color: var(--ks-text); }
.ks-cchip .av { width: 28px; height: 28px; border-radius: 50%; background: var(--ks-saffron); color: #fff; display: inline-flex;
  align-items: center; justify-content: center; font-size: 12px; font-weight: 700; }
.ks-cchip b { font-size: 15px; } .ks-cchip small { color: var(--ks-muted); font-size: 13px; }
.ks-steps { display: flex; align-items: center; gap: 4px; white-space: nowrap; }
.ks-step { padding: 4px 12px; border-radius: 999px; font-size: 13px; font-weight: 600; color: var(--ks-muted);
  background: var(--ks-surface); border: 1px solid var(--ks-border); }
.ks-step.on { background: var(--ks-saffron); border-color: var(--ks-saffron); color: #fff; }
.ks-step.done { background: var(--ks-green-soft); border-color: transparent; color: var(--ks-green); }
[data-testid="stColumn"]:has(.st-key-chat) > [data-testid="stVerticalBlock"] { gap: 8px; }
.st-key-ctx .stButton { display: flex; align-items: center; }
/* chat */
.st-key-chat { background: var(--ks-surface2); border: 1px solid var(--ks-border); border-radius: 16px; padding: 16px; gap: 12px; }
.st-key-chat [data-testid="stMarkdownContainer"] { margin: 0; }
.ks-row { display: flex; gap: 8px; align-items: flex-start; }
.ks-row.user { flex-direction: row-reverse; }
.ks-av { width: 28px; height: 28px; flex: none; border-radius: 50%; background: var(--ks-saffron-soft); display: flex;
  align-items: center; justify-content: center; font-size: 16px; }
.ks-bub { max-width: 75%; padding: 12px 16px; line-height: 1.5; font-size: 15px; color: var(--ks-text); border-radius: 16px;
  background: var(--ks-surface); border: 1px solid var(--ks-border); overflow-wrap: anywhere; }
.ks-row.user .ks-bub { background: var(--ks-user); border-color: var(--ks-saffron-soft); border-top-right-radius: 4px; }
.ks-row.bot .ks-bub { border-top-left-radius: 4px; }
.ks-bub .ks-billsum, .ks-bub .ks-note { margin-top: 8px; }
.ks-billsum { display: inline-block; background: var(--ks-saffron-soft); color: var(--ks-text); border-radius: 8px; padding: 4px 12px;
  font-size: 14px; font-weight: 600; }
.ks-billsum.green { background: var(--ks-green-soft); color: var(--ks-green); }
.ks-meta { display: block; margin-top: 8px; font-size: 12px; line-height: 1.4; color: var(--ks-muted); }
.ks-note { font-size: 14px; }
.st-key-chat button { justify-content: flex-start; text-align: left; }
.ks-empty { padding: 24px 8px 8px; } .ks-empty h3 { font-size: 20px; }
/* quick add */
.st-key-quick { margin: 0; padding-bottom: 2px; overflow-x: auto; scrollbar-width: thin; }
.st-key-quick > div { flex: none; }
.st-key-quick button { border-radius: 999px; min-height: 32px; height: 32px; padding: 4px 12px; font-size: 14px; font-weight: 500; white-space: nowrap; }
.ks-quick-label { display: block; line-height: 32px; font-size: 13px; color: var(--ks-muted); white-space: nowrap; }
/* bill panel */
[data-testid="stColumn"]:has(.st-key-bill_card) { position: sticky; top: 16px; align-self: flex-start; }
.st-key-bill_card { background: var(--ks-surface); border: 1px solid var(--ks-border); border-radius: 16px; padding: 20px;
  box-shadow: var(--ks-shadow); margin-bottom: 16px; gap: 8px; }
.st-key-bill_card [data-testid="stMarkdownContainer"] { margin: 0; }
.ks-bill-title { font-size: 18px; font-weight: 600; color: var(--ks-text); margin-bottom: 4px; }
.ks-bill-no { display: flex; align-items: center; gap: 8px; font-size: 15px; font-weight: 600; color: var(--ks-text); margin-bottom: 8px; }
.ks-bill-no small { margin-left: auto; color: var(--ks-muted); font-weight: 500; font-size: 13px; }
.ks-status { font-size: 12px; font-weight: 600; border-radius: 999px; padding: 2px 8px; }
.ks-status.draft { background: var(--ks-amber-soft); color: var(--ks-amber); }
.ks-status.confirmed { background: var(--ks-green-soft); color: var(--ks-green); }
.st-key-bill_rows { gap: 0; }
.st-key-bill_rows [data-testid="stHorizontalBlock"] { min-height: 40px; padding: 4px 0; border-bottom: 1px solid var(--ks-border); }
.st-key-bill_rows [data-testid="stColumn"] { min-width: 0; }
.st-key-bill_rows button { min-height: 32px; height: 32px; padding: 0 !important; font-size: 15px; width: 100%; min-width: 0; }
.ks-th { font-size: 12px; color: var(--ks-muted); font-weight: 500; } .ks-th.n { text-align: right; } .ks-th.c { text-align: center; }
.ks-iname { font-size: 15px; font-weight: 500; line-height: 1.35; color: var(--ks-text); overflow-wrap: anywhere; }
.ks-tag { display: table; border-radius: 999px; padding: 0 8px; font-size: 12px; font-weight: 600; margin-top: 4px; }
.ks-tag.sub { background: var(--ks-amber-soft); color: var(--ks-amber); }
.ks-tag.mem { background: var(--ks-green-soft); color: var(--ks-green); }
.ks-qty { text-align: center; font-size: 15px; font-weight: 700; color: var(--ks-text); }
.ks-num { text-align: right; font-size: 15px; font-variant-numeric: tabular-nums; color: var(--ks-text); white-space: nowrap; }
.ks-btable { width: 100%; border-collapse: collapse; margin: 0; font-size: 15px; }
.ks-btable th { text-align: left; color: var(--ks-muted); font-weight: 500; font-size: 12px; border: none;
  border-bottom: 1px solid var(--ks-border); padding: 4px 4px; background: transparent; }
.ks-btable td { height: 40px; border: none; border-bottom: 1px solid var(--ks-border); padding: 4px; color: var(--ks-text);
  background: transparent; overflow-wrap: anywhere; }
.ks-btable .n { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.ks-btotal { display: flex; justify-content: space-between; font-size: 20px; font-weight: 700; color: var(--ks-text); padding: 12px 0 8px; }
.ks-ups-title { font-size: 14px; font-weight: 600; color: var(--ks-muted); margin: 8px 0; }
.ks-ups { display: flex; flex-direction: column; gap: 8px; font-size: 14px; color: var(--ks-text); }
.ks-ups div { display: flex; gap: 8px; line-height: 1.4; } .ks-ups span { flex: none; width: 20px; text-align: center; }
.st-key-next_cust { margin-top: 16px; }
.ks-card-title { font-size: 15px; font-weight: 600; color: var(--ks-text); margin-bottom: 8px; }
.ks-empty.small { padding: 16px 8px 8px; } .ks-empty.small .big { font-size: 32px; }
</style>"""


def context_row(labels: dict, key, customer: dict | None):
    """One compact line: customer chip + Change (or the picker), then the step pills."""
    with st.container(key="ctx", horizontal=True, vertical_alignment="center", gap="small"):
        if customer is None:
            st.selectbox("Customer at counter", list(labels), index=None, key="cust_pick", on_change=on_pick, width=420,
                         format_func=lambda k: " · ".join(labels[k]), placeholder="🔍 Kaun aaya hai? Customer search kijiye…",
                         label_visibility="collapsed")
        else:
            name, status = labels[key]
            if key == WALK_IN:
                name = customer["name"] if ss.walkin_customer else "Walk-in"
            initials = "".join(w[0] for w in name.split()[:2]).upper() if key != WALK_IN or ss.walkin_customer else "👋"
            st.markdown(f"<span class='ks-cchip'><span class='av'>{esc(initials)}</span><b>{esc(name)}</b>"
                        f"<small>· {esc(status)}</small></span>", unsafe_allow_html=True, width="content")
            st.button("Change", type="tertiary", key="change_cust", on_click=next_customer, disabled=ss.busy,
                      help="Doosra customer chuniye (draft bill cancel ho jayega)")
            if key == WALK_IN and not ss.walkin_customer:
                st.text_input("Name / phone (optional)", key="walkin_text", placeholder="Name / phone (optional)", width=260,
                              disabled=ss.busy, label_visibility="collapsed")
        st.markdown(steps_html(current_step()), unsafe_allow_html=True, width="content")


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
        customer = {"id": key, "name": labels[key][0]}
    else:
        customer = None
    now = datetime.now()

    context_row(labels, key, customer)
    left, right = st.columns([7, 5], gap="medium", vertical_alignment="top")

    # ---------- chat ----------

    with left:
        chat = st.container(height=520, border=False, key="chat", autoscroll=True)
        with chat:
            if customer is None:
                st.markdown("<div class='ks-empty'><div class='big'>👆</div><h3>Pehle customer chuniye</h3>"
                            "<div class='ks-muted'>Upar search se customer chunte hi yahan order le sakte hain.</div></div>",
                            unsafe_allow_html=True)
            elif not ss.messages:
                hello = "" if customer.get("walk_in") else " " + esc(customer["name"].split()[0]) + " ji"
                st.markdown(f"<div class='ks-empty'><div class='big'>🙏</div><h3>Namaste{hello}! Kya chahiye aaj?</h3>"
                            "<div class='ks-muted'>Hinglish mein order boliye, ya neeche se ek try kijiye.</div></div>",
                            unsafe_allow_html=True)
                for i, s in enumerate(SAMPLES[1:] if customer.get("walk_in") else SAMPLES):
                    st.button(f"💬 {s}", key=f"sample{i}", on_click=submit, args=(s,), width="stretch", disabled=ss.busy)
            for i, m in enumerate(ss.messages):
                render_message(m, last=i == len(ss.messages) - 1)
            thinking = st.empty()

        if customer is not None:
            with st.container(key="quick", horizontal=True, wrap=False, vertical_alignment="center", gap="small"):
                st.markdown("<span class='ks-quick-label'>Quick add</span>", unsafe_allow_html=True, width="content")
                for i, it in enumerate(quick_items(customer)):
                    st.button(f"{'⭐ ' if it['usual'] else ''}{chip_label(it['name'])}", key=f"quick{i}", on_click=on_quick,
                              args=(it["id"], it["name"]), disabled=ss.busy, help=f"1 {it['name']} add karo")
        hint = ("Pehle customer chuniye…" if customer is None
                else "Kuch badalna hai? e.g. 'Maggi hata do' ya 'ek aur doodh'" if ss.pending_bill_id
                else "Order boliye… e.g. 'do Maggi aur ek doodh'")
        st.chat_input(hint, key="chat_in", on_submit=on_chat_submit, disabled=ss.busy or customer is None)

    # ---------- bill ----------

    with right:
        live_bill_card(customer)
        if customer is not None and not ss.pending_bill_id and not ss.done:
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
        msg = {"role": "assistant", "content": reply, "trace": trace, "stats": stats, "snap": snapshot(load_bill(turn_bill_id(trace)))}
        if reply.startswith("Maaf kijiye"):
            msg["error"] = True
            msg["content"] = reply + " Neeche 'Try again' dabaiye."
        ss.messages.append(msg)
        confirmed = next((t for t in trace if t["tool"] == "confirm_bill" and '"status":"confirmed"' in (t.get("result_preview") or "")), None)
        if confirmed and not pending:
            bid = confirmed["args"]["bill_id"]
            ss.done = {"bill_id": bid, "updates": done_updates(bid, customer, trace, reply)}
            sup = re.search(r"Reorder draft ready for (.+?)\.", reply)
            ss.toast = "Stock updated" + (f" · Reorder draft ready for {sup.group(1)}" if sup else "")
        ss.busy = False
        st.rerun()

# ---------- app shell: one-line header with page switch, alerts and settings ----------

NAV = {"🛒 Counter": "counter", "📊 Store": "dashboard"}


def on_nav():
    ss.nav_target = ss.get("nav_seg")


def app_header(current: str):
    ss.nav_seg = current  # keep the switch in step with the page (also after a URL change)
    with st.container(key="topbar"):
        c0, c1, c2 = st.columns([5, 3, 5], vertical_alignment="center")
        c0.markdown(brand_html(), unsafe_allow_html=True)
        with c1, st.container(horizontal=True, horizontal_alignment="center"):
            st.segmented_control("Page", list(NAV), key="nav_seg", on_change=on_nav, required=True,
                                 label_visibility="collapsed")
        with c2, st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center", gap="small"):
            alerts_popover()
            with st.popover("⚙️", help="Settings"):
                st.toggle("Agent internals", key="internals")
                if ss.get("internals"):
                    stats = ss.agent.last_stats or {}
                    groq = [p["model"] for p in ss.agent._turn_order()]
                    st.caption(f"Model in use: `{stats.get('model') or (groq[0] if groq else 'none')}`"
                               + (" · ⚠️ Gemini fallback used last turn" if stats.get("fallback_used") else ""))
                if st.button("🔄 Reset demo data", width="stretch", disabled=ss.busy):
                    next_customer()
                    seed(reset=True)
                    st.toast("Demo data reset")
                    st.rerun()


APP_CSS = """<style>
.stElementContainer:has(style) { display: none; }  /* CSS-only blocks: no gap */
[data-testid="stMainBlockContainer"] > [data-testid="stVerticalBlock"]:has(.st-key-ctx) { gap: 8px; }
.st-key-topbar { border-bottom: 1px solid var(--ks-border); padding-bottom: 8px; min-height: 56px; justify-content: center; }
.st-key-topbar button[aria-checked="true"] { background: var(--ks-saffron-soft); border-color: var(--ks-saffron) !important; color: var(--ks-saffron); }
.st-key-topbar button[aria-checked="true"] * { color: var(--ks-saffron); }
.st-key-topbar [data-testid="stMarkdownContainer"], .st-key-topbar [data-testid="stMarkdownContainer"] p { margin: 0; }
.st-key-topbar [data-testid="stPopover"] button { min-height: 36px; padding: 4px 12px; }
.st-key-topbar [data-testid="stButtonGroup"] button { min-height: 36px; padding: 4px 16px; font-weight: 600; }
</style>"""

ss.setdefault("internals", False)
for k in ("internals", "walkin_text"):  # keep widget values when switching pages
    if k in ss:
        ss[k] = ss[k]
ss.palette = apply_theme()
st.markdown(APP_CSS, unsafe_allow_html=True)
COUNTER_PAGE = st.Page(counter_page, title="Counter", icon="🛒", url_path="counter", default=True)
DASH_PAGE = st.Page(dashboard_page, title="Store dashboard", icon="📊", url_path="dashboard")
page = st.navigation([COUNTER_PAGE, DASH_PAGE], position="hidden")
if ss.get("nav_target"):
    target = ss.pop("nav_target")
    if (NAV.get(target) == "dashboard") != (page.url_path == "dashboard"):
        st.switch_page(DASH_PAGE if NAV.get(target) == "dashboard" else COUNTER_PAGE)
app_header("📊 Store" if page.url_path == "dashboard" else "🛒 Counter")
page.run()
