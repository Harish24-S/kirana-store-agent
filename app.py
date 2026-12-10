"""Kirana Saathi: Streamlit counter app.   uv run streamlit run app.py"""
import asyncio
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from agent.host import KiranaAgent  # noqa: E402
from common.db import get_conn, init_schema, walk_in_customer_id  # noqa: E402
from seed import seed  # noqa: E402
from servers.customer_server import create_customer, get_purchase_history  # noqa: E402

SHOP = "Sharma General Store"
WALK_IN = "Walk-in customer"
SAMPLES = ["Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha",
           "Bhaiya 1 Parle-G aur 2 ande",
           "Ek Tata chai patti aur 1 kilo cheeni dena"]
DEFAULT_HINT = "Order boliye... e.g. 'do Maggi aur ek doodh'"
BILL_TOOLS = ("create_draft_bill", "update_draft_bill", "confirm_bill", "get_bill")

st.set_page_config(layout="wide", page_title="Kirana Saathi", page_icon="🛒")


# ---------- helpers ----------

def q(sql: str, args=()) -> list[dict]:
    with get_conn() as conn:
        return conn.execute(sql, args).fetchall()


def ensure_db():
    init_schema()
    if not q("SELECT 1 FROM products LIMIT 1"):
        seed()


def inr(x) -> str:
    x = float(x or 0)
    return f"₹{x:,.0f}" if x.is_integer() else f"₹{x:,.2f}"


def inr_text(text: str) -> str:
    return re.sub(r"₹\s?(\d[\d,]*(?:\.\d+)?)", lambda m: inr(m.group(1).replace(",", "")), text)


def esc(s) -> str:
    return html.escape(str(s))


def wa_link(phone: str | None, msg: str) -> str:
    digits = "".join(c for c in (phone or "") if c.isdigit())
    digits = "91" + digits if len(digits) == 10 else digits
    return f"https://wa.me/{digits}?text={quote(msg, safe='')}"


def nice_date(ts: str | None) -> str:
    if not ts:
        return "–"
    d = datetime.fromisoformat(ts)
    days = (datetime.now().date() - d.date()).days
    rel = "today" if days == 0 else "yesterday" if days == 1 else f"{days} days ago"
    return f"{d:%d %b} · {rel}"


# ---------- state ----------

ensure_db()
ss = st.session_state
ss.setdefault("agent", KiranaAgent())  # one instance: model rotation state persists across turns
ss.setdefault("messages", [])  # [{role, content, trace?, stats?, bill?}]
ss.setdefault("pending_bill_id", None)
ss.setdefault("busy", False)
ss.setdefault("queued", None)
ss.setdefault("hint", None)
ss.setdefault("focus_input", False)
ss.setdefault("walkin_customer", None)  # {id, name} once a walk-in gave a name/phone


def discard_pending():
    if ss.pending_bill_id:
        with get_conn() as conn:
            conn.execute("DELETE FROM bills WHERE id = ? AND status = 'draft'", (ss.pending_bill_id,))
    ss.pending_bill_id = None


def reset_counter():
    discard_pending()
    ss.messages, ss.busy, ss.queued, ss.hint, ss.walkin_customer = [], False, None, None, None
    ss.pop("walkin_text", None)


def submit(text: str):
    text = (text or "").strip()
    if not text or ss.busy:  # no double submit while a turn is running
        return
    ss.messages.append({"role": "user", "content": text})
    ss.queued, ss.busy, ss.hint = text, True, None


def on_chat_submit():
    submit(ss.get("chat_in"))


def on_change_click():
    ss.hint, ss.focus_input = "Kya badalna hai? e.g. 'Maggi hata do' ya 'ek aur doodh'", True


def on_cancel_click():
    discard_pending()
    ss.messages.append({"role": "assistant", "content": "Theek hai, bill cancel.", "trace": [], "stats": {}})
    ss.hint = None


def load_bill(bill_id: int | None) -> dict | None:
    if not bill_id:
        return None
    rows = q("""SELECT b.id, b.status, b.total, b.items_json, b.created_at, c.name AS customer
                FROM bills b LEFT JOIN customers c ON c.id = b.customer_id WHERE b.id = ?""", (bill_id,))
    if not rows:
        return None
    b = rows[0]
    b["items"] = json.loads(b.pop("items_json"))
    return b


def turn_bill_id(trace: list) -> int | None:
    for t in reversed(trace):
        if t["tool"] in BILL_TOOLS:
            if t["args"].get("bill_id"):
                return int(t["args"]["bill_id"])
            m = re.search(r'"bill_id":\s*(\d+)', t.get("result_preview") or "")
            if m:
                return int(m.group(1))
    return None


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


# ---------- theme ----------

DARK = (st.context.theme.type or "light") == "dark"
P = ({"bg": "#15110d", "surface": "#211b15", "surface2": "#2a221a", "border": "#3a2f24", "text": "#f5ede3",
      "muted": "#b3a491", "saffron": "#f5a04a", "saffron_soft": "rgba(245,160,74,.16)", "green": "#5cc98a",
      "green_soft": "rgba(92,201,138,.15)", "red": "#f27272", "red_soft": "rgba(242,114,114,.15)", "amber": "#f2c062",
      "amber_soft": "rgba(242,192,98,.15)", "shadow": "0 4px 18px rgba(0,0,0,.35)", "user": "#2e2418"}
     if DARK else
     {"bg": "#fdf8ef", "surface": "#ffffff", "surface2": "#fffaf2", "border": "#f0e4d0", "text": "#2b2118",
      "muted": "#8a7a68", "saffron": "#e8780c", "saffron_soft": "#fff0de", "green": "#1f8f50",
      "green_soft": "#e5f6ec", "red": "#cc3b3b", "red_soft": "#fdeaea", "amber": "#b86e00",
      "amber_soft": "#fff4dc", "shadow": "0 4px 18px rgba(140,95,30,.09)", "user": "#fff1df"})

CSS_VARS = " ".join(f"--ks-{k.replace('_', '-')}: {v};" for k, v in P.items())
st.markdown(f"""<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
:root {{ {CSS_VARS} }}
.stApp, .stApp p, .stApp button, .stApp input, .stApp textarea, .stApp td, .stApp th {{ font-family: 'Inter', system-ui, -apple-system, sans-serif; }}
.stApp {{ background: var(--ks-bg); color: var(--ks-text); }}
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"], [data-testid="stStatusWidget"] {{ display: none !important; }}
[data-testid="stHeader"] {{ background: transparent; height: 2.5rem; }}
.block-container {{ padding-top: 1.2rem; padding-bottom: 2rem; max-width: 1400px; }}
section[data-testid="stSidebar"] > div {{ background: var(--ks-surface2); }}
.ks-header {{ display: flex; justify-content: space-between; align-items: center; background: var(--ks-surface);
  border: 1px solid var(--ks-border); border-radius: 16px; padding: 14px 22px; box-shadow: var(--ks-shadow); margin-bottom: 16px;
  border-left: 6px solid var(--ks-saffron); }}
.ks-brand {{ font-size: 1.45rem; font-weight: 700; color: var(--ks-text); line-height: 1.2; }}
.ks-shop {{ font-size: .85rem; color: var(--ks-muted); font-weight: 500; }}
.ks-date {{ text-align: right; font-size: .85rem; color: var(--ks-muted); }}
.ks-date b {{ display: block; color: var(--ks-green); font-size: 1rem; }}
.ks-card {{ background: var(--ks-surface); border: 1px solid var(--ks-border); border-radius: 16px; padding: 16px 18px;
  box-shadow: var(--ks-shadow); margin-bottom: 14px; color: var(--ks-text); }}
.ks-card h4 {{ margin: 0 0 10px; font-size: .78rem; letter-spacing: .08em; text-transform: uppercase; color: var(--ks-muted); font-weight: 600; padding: 0; }}
.ks-name {{ font-size: 1.15rem; font-weight: 700; }}
.ks-kv {{ display: flex; justify-content: space-between; font-size: .88rem; padding: 3px 0; color: var(--ks-text); }}
.ks-kv span:first-child {{ color: var(--ks-muted); }}
.ks-pill {{ display: inline-block; border-radius: 999px; padding: 3px 11px; margin: 3px 4px 0 0; font-size: .8rem; font-weight: 500;
  background: var(--ks-saffron-soft); color: var(--ks-saffron); }}
.ks-pill.red {{ background: var(--ks-red-soft); color: var(--ks-red); }}
.ks-pill.amber {{ background: var(--ks-amber-soft); color: var(--ks-amber); }}
.ks-pill.green {{ background: var(--ks-green-soft); color: var(--ks-green); }}
.ks-hint {{ margin-top: 10px; font-size: .85rem; background: var(--ks-green-soft); color: var(--ks-green); border-radius: 10px; padding: 7px 10px; }}
.ks-muted {{ color: var(--ks-muted); font-size: .88rem; }}
.ks-chip {{ display: inline-flex; align-items: center; gap: 6px; background: var(--ks-surface); border: 1px solid var(--ks-border);
  border-radius: 999px; padding: 4px 12px 4px 6px; font-size: .85rem; font-weight: 600; box-shadow: var(--ks-shadow); color: var(--ks-text); }}
.ks-chip i {{ font-style: normal; background: var(--ks-saffron-soft); border-radius: 999px; padding: 2px 7px; }}
.ks-chip small {{ color: var(--ks-muted); font-weight: 500; }}
.ks-receipt {{ background: var(--ks-surface2); border: 1px dashed var(--ks-border); border-radius: 14px; padding: 12px 14px; margin: 6px 0 4px;
  max-width: 460px; color: var(--ks-text); }}
.ks-card .ks-receipt {{ max-width: none; }}
.ks-rhead {{ display: flex; justify-content: space-between; align-items: center; font-weight: 700; }}
.ks-rsub {{ color: var(--ks-muted); font-size: .78rem; margin-bottom: 6px; }}
.ks-badge {{ font-size: .7rem; font-weight: 700; border-radius: 999px; padding: 2px 9px; text-transform: uppercase; letter-spacing: .05em; }}
.ks-badge.draft {{ background: var(--ks-amber-soft); color: var(--ks-amber); }}
.ks-badge.confirmed {{ background: var(--ks-green-soft); color: var(--ks-green); }}
.ks-receipt table {{ width: 100%; border-collapse: collapse; font-size: .86rem; margin: 0; }}
.ks-receipt th {{ text-align: left; color: var(--ks-muted); font-weight: 500; font-size: .74rem; border: none; border-bottom: 1px solid var(--ks-border); padding: 4px 2px; background: transparent; }}
.ks-receipt td {{ border: none; padding: 5px 2px; color: var(--ks-text); background: transparent; }}
.ks-receipt th.n, .ks-receipt td.n {{ text-align: right; white-space: nowrap; }}
.ks-total {{ display: flex; justify-content: space-between; font-weight: 700; font-size: 1.05rem; border-top: 2px solid var(--ks-text);
  margin-top: 6px; padding-top: 7px; }}
.ks-note {{ background: var(--ks-saffron-soft); color: var(--ks-text); border-radius: 10px; padding: 8px 12px; font-size: .85rem; margin-top: 8px; }}
.ks-meta {{ color: var(--ks-muted); font-size: .76rem; margin-top: 4px; }}
.ks-empty {{ text-align: center; padding: 26px 10px 8px; color: var(--ks-text); }}
.ks-empty .big {{ font-size: 2.4rem; }}
.ks-empty h3 {{ margin: 6px 0 2px; font-weight: 700; }}
[data-testid="stChatMessage"] {{ background: var(--ks-surface); border: 1px solid var(--ks-border); border-radius: 16px;
  padding: 10px 14px; box-shadow: var(--ks-shadow); margin-bottom: 8px; }}
[data-testid="stChatMessage"]:has(.ks-user) {{ background: var(--ks-user); margin-left: auto; max-width: 88%; }}
[data-testid="stChatMessage"] p {{ color: var(--ks-text); }}
.stButton > button, .stLinkButton > a {{ border-radius: 12px; font-weight: 600; }}
.stButton > button[kind="primary"] {{ background: var(--ks-green); border-color: var(--ks-green); color: #fff; }}
[data-testid="stChatInput"] {{ border-radius: 14px; }}
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"] .ks-chat-anchor) {{ border: none; }}
.stTabs [data-baseweb="tab-list"] {{ gap: 6px; }}
.stTabs [data-baseweb="tab"] {{ background: var(--ks-surface); border: 1px solid var(--ks-border); border-radius: 12px 12px 0 0; padding: 6px 16px; }}
[data-testid="stIFrame"], iframe[height="0"] {{ display: block; margin: 0; }}
.element-container:has(iframe[height="0"]) {{ display: none; }}
.ks-section {{ font-size: 1.1rem; font-weight: 700; margin: 22px 0 6px; color: var(--ks-text); }}
</style>""", unsafe_allow_html=True)


# ---------- render pieces ----------

def receipt_html(b: dict) -> str:
    rows = "".join(f"<tr><td>{esc(i['name'])}</td><td class='n'>{esc(i['qty'])}</td><td class='n'>{inr(i['price'])}</td>"
                   f"<td class='n'>{inr(i['amount'])}</td></tr>" for i in b["items"])
    when = datetime.fromisoformat(b["created_at"]).strftime("%d %b, %I:%M %p") if b.get("created_at") else ""
    return (f"<div class='ks-receipt'><div class='ks-rhead'><span>🧾 Bill #{b['id']}</span>"
            f"<span class='ks-badge {b['status']}'>{b['status'].title()}</span></div>"
            f"<div class='ks-rsub'>{esc(b.get('customer') or '')} · {when}</div>"
            f"<table><thead><tr><th>Item</th><th class='n'>Qty</th><th class='n'>Rate</th><th class='n'>Amount</th></tr></thead>"
            f"<tbody>{rows}</tbody></table><div class='ks-total'><span>Total</span><span>{inr(b['total'])}</span></div></div>")


def render_internals(trace: list, stats: dict):
    servers = {t["server"] for t in trace}
    models = ", ".join(stats.get("models_used") or []) or "no LLM (host workflow)"
    st.caption(f"{len(trace)} MCP calls across {len(servers)} servers · {stats.get('llm_calls', 0)} LLM calls · "
               f"model: {models} · {stats.get('tokens', {}).get('total', 0):,} tokens")
    if trace:
        df = pd.DataFrame([{"mode": t["mode"], "server": t["server"], "tool": t["tool"],
                            "args": json.dumps(t["args"], ensure_ascii=False), "ms": t["ms"], "model": t.get("model") or ""}
                           for t in trace])
        st.dataframe(df, hide_index=True, use_container_width=True)
    if stats.get("errors"):
        st.caption("Rotations / errors: " + " | ".join(stats["errors"]))


def render_message(m: dict):
    if m["role"] == "user":
        with st.chat_message("user", avatar="🧑"):
            st.markdown(f"<span class='ks-user'></span>{esc(m['content'])}", unsafe_allow_html=True)
        return
    with st.chat_message("assistant", avatar="🧔🏽"):
        body, notes = split_reply(m["content"], bool(m.get("bill")))
        if body:
            st.markdown(body.replace("\n", "  \n"))
        if m.get("bill"):
            st.markdown(receipt_html(m["bill"]), unsafe_allow_html=True)
        for n in notes:
            st.markdown(f"<div class='ks-note'>📋 <b>Owner note:</b> {esc(inr_text(n))}</div>", unsafe_allow_html=True)
        trace, stats = m.get("trace") or [], m.get("stats") or {}
        if ss.get("internals"):
            render_internals(trace, stats)
        elif trace:
            n_srv = len({t["server"] for t in trace})
            st.markdown(f"<div class='ks-meta'>⚙️ {len(trace)} tool calls · {n_srv} systems updated</div>", unsafe_allow_html=True)


def customer_card(customer: dict):
    if customer.get("walk_in"):
        st.markdown("<div class='ks-card'><h4>Customer</h4><div class='ks-name'>👋 Walk-in</div>"
                    "<span class='ks-pill green'>New customer</span></div>", unsafe_allow_html=True)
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


def live_bill_card():
    last = next((m.get("bill") for m in reversed(ss.messages) if m["role"] == "assistant" and "bill" in m), None)
    b = load_bill(ss.pending_bill_id) or (load_bill(last["id"]) if last else None)
    inner = receipt_html(b) if b else "<div class='ks-muted'>No active bill</div>"
    st.markdown(f"<div class='ks-card'><h4>Live bill</h4>{inner}</div>", unsafe_allow_html=True)


def alerts_card():
    out = q("SELECT name FROM products WHERE stock = 0 ORDER BY name")
    low = q("SELECT name, stock FROM products WHERE stock > 0 AND stock <= reorder_level ORDER BY stock, name")
    n_drafts = q("SELECT COUNT(*) AS n FROM reorder_drafts")[0]["n"]
    pills = "".join(f"<span class='ks-pill red'>⛔ {esc(r['name'])}</span>" for r in out)
    pills += "".join(f"<span class='ks-pill amber'>⚠️ {esc(r['name'])} · {r['stock']}</span>" for r in low)
    pills = pills or "<span class='ks-pill green'>✅ Sab stock theek hai</span>"
    drafts = (f"<div class='ks-hint'>📨 Reorder drafts ready: <b>{n_drafts}</b></div>" if n_drafts
              else "<div class='ks-muted' style='margin-top:10px'>Reorder drafts ready: 0</div>")
    st.markdown(f"<div class='ks-card'><h4>Stock alerts</h4>{pills}{drafts}</div>", unsafe_allow_html=True)


# ---------- sidebar ----------

customers = q("SELECT id, name, phone FROM customers WHERE name != 'Walk-in' ORDER BY id")
labels = {c["id"]: c["name"] for c in customers}
with st.sidebar:
    st.markdown("### 🛒 Counter")
    choice = st.selectbox("Customer at counter", [*labels, WALK_IN], key="cust_sel",
                          format_func=lambda k: labels.get(k, k), on_change=reset_counter, disabled=ss.busy)
    st.toggle("🔍 Show agent internals (for judges)", key="internals", value=False)
    if ss.get("internals"):
        stats = ss.agent.last_stats or {}
        groq = [p["model"] for p in ss.agent._turn_order()]
        st.caption("Model in use")
        st.code(stats.get("model") or (groq[0] if groq else "none"), language=None)
        if stats.get("fallback_used"):
            st.caption("⚠️ Gemini fallback was used last turn")
    with st.expander("Demo controls"):
        if st.button("🔄 Reset demo data", use_container_width=True, disabled=ss.busy):
            reset_counter()
            seed(reset=True)
            st.toast("Demo data reset")
            st.rerun()
        if st.button("🧹 New customer / clear chat", use_container_width=True, disabled=ss.busy):
            reset_counter()
            st.rerun()

if choice == WALK_IN:
    customer = ss.walkin_customer or {"id": walk_in_customer_id(), "name": "Walk-in", "walk_in": True}
else:
    customer = {"id": choice, "name": labels[choice]}


# ---------- header ----------

now = datetime.now()
st.markdown(f"""<div class='ks-header'><div><div class='ks-brand'>🛒 Kirana Saathi</div><div class='ks-shop'>{SHOP}</div></div>
<div class='ks-date'><b>{now:%A}</b>{now:%d %B %Y}</div></div>""", unsafe_allow_html=True)

left, right = st.columns([3, 2], gap="large")

# ---------- chat ----------

with left:
    sub = "Walk-in" if customer.get("walk_in") else ("New customer" if choice == WALK_IN else "Regular")
    st.markdown(f"<span class='ks-chip'><i>👤</i>{esc(customer['name'])} <small>· {sub}</small></span>", unsafe_allow_html=True)
    if choice == WALK_IN:
        st.text_input("Name / phone (optional)", key="walkin_text", placeholder="Name / phone (optional), e.g. Neha 98765 43210",
                      disabled=bool(ss.walkin_customer) or ss.busy, label_visibility="collapsed")

    chat = st.container(height=560, border=False)
    with chat:
        st.markdown("<span class='ks-chat-top'></span>", unsafe_allow_html=True)
        if not ss.messages:
            st.markdown("<div class='ks-empty'><div class='big'>🙏</div><h3>Namaste! Kya chahiye aaj?</h3>"
                        "<div class='ks-muted'>Hinglish mein order boliye, ya neeche se ek try kijiye.</div></div>",
                        unsafe_allow_html=True)
            for i, s in enumerate(SAMPLES):
                st.button(f"💬 {s}", key=f"sample{i}", on_click=submit, args=(s,), use_container_width=True, disabled=ss.busy)
        for m in ss.messages:
            render_message(m)
        if ss.pending_bill_id and not ss.busy and ss.messages and ss.messages[-1]["role"] == "assistant":
            b1, b2, b3 = st.columns(3)
            b1.button("✅ Haan, confirm", type="primary", on_click=submit, args=("haan",), use_container_width=True)
            b2.button("✏️ Change", on_click=on_change_click, use_container_width=True)
            b3.button("❌ Cancel", on_click=on_cancel_click, use_container_width=True)
        thinking = st.empty()

    st.chat_input(ss.hint or DEFAULT_HINT, key="chat_in", on_submit=on_chat_submit, disabled=ss.busy)
    if ss.focus_input:
        ss.focus_input = False
        components.html("<script>setTimeout(() => { const t = window.parent.document.querySelector("
                        "'[data-testid=\"stChatInputTextArea\"]'); if (t) t.focus(); }, 150);</script>", height=0)

    # keep the newest message in view (a changing nonce makes Streamlit re-run the snippet on every rerun)
    ss.nonce = ss.get("nonce", 0) + 1
    components.html(f"""<script>// {ss.nonce}
    const go = () => {{ let e = window.parent.document.querySelector('.ks-chat-top');
      while (e && !['auto', 'scroll'].includes(getComputedStyle(e).overflowY)) e = e.parentElement;
      if (e) e.scrollTop = e.scrollHeight; }};
    [50, 300, 800].forEach(t => setTimeout(go, t));</script>""", height=0)

# ---------- right panel ----------

with right:
    customer_card(customer)
    live_bill_card()
    alerts_card()


# ---------- run the queued turn ----------

if ss.queued:
    text, ss.queued = ss.queued, None
    if choice == WALK_IN and not ss.walkin_customer and (ss.get("walkin_text") or "").strip():
        raw = ss.walkin_text.strip()
        phone = "".join(c for c in raw if c.isdigit())
        name = re.sub(r"[\d+\-() ]{4,}", " ", raw).strip() or "Customer"
        r = create_customer(name, phone if len(phone) >= 4 else "")
        if r.get("customer_id"):
            ss.walkin_customer = customer = {"id": r["customer_id"], "name": r["name"]}
    history = [{"role": m["role"], "content": m["content"]} for m in ss.messages]
    context = {"customer": customer, "weekday": now.strftime("%A"), "pending_bill_id": ss.pending_bill_id}
    with thinking.container():
        with st.chat_message("assistant", avatar="🧔🏽"):
            with st.spinner("Bhaiya soch rahe hain..."):
                try:
                    reply, trace, pending = asyncio.run(_turn(ss.agent, history, context))
                    stats = dict(ss.agent.last_stats or {})
                except Exception as e:  # noqa: BLE001  never show a stack trace at the counter
                    reply, trace, pending = "Maaf kijiye, abhi system mein dikkat hai. Thodi der mein phir try karein.", [], ss.pending_bill_id
                    stats = {"errors": [f"{type(e).__name__}: {str(e)[:200]}"]}
    ss.pending_bill_id = pending
    ss.messages.append({"role": "assistant", "content": reply, "trace": trace, "stats": stats,
                        "bill": load_bill(turn_bill_id(trace))})
    ss.busy = False
    st.rerun()


# ---------- store ----------

st.markdown("<div class='ks-section'>🏪 Store</div>", unsafe_allow_html=True)
t_inv, t_bills, t_drafts = st.tabs(["📦 Inventory", "🧾 Bills", "📨 Supplier drafts"])

with t_inv:
    inv = pd.DataFrame(q("""SELECT p.name AS Product, p.category AS Category, p.unit AS Unit, p.price AS Price,
                                   p.stock AS Stock, p.reorder_level AS "Reorder at", s.name AS Supplier
                            FROM products p LEFT JOIN suppliers s ON s.id = p.supplier_id ORDER BY p.category, p.name"""))
    inv.insert(0, "Status", ["⛔ Out" if s == 0 else "⚠️ Low" if s <= r else "✅ OK"
                             for s, r in zip(inv["Stock"], inv["Reorder at"])])
    st.dataframe(inv, hide_index=True, use_container_width=True, height=420,
                 column_config={"Price": st.column_config.NumberColumn(format="₹%.0f")})

with t_bills:
    recent = q("SELECT id FROM bills ORDER BY id DESC LIMIT 6")
    if not recent:
        st.markdown("<div class='ks-muted'>No bills yet.</div>", unsafe_allow_html=True)
    cols = st.columns(3)
    for i, r in enumerate(recent):
        with cols[i % 3]:
            st.markdown(receipt_html(load_bill(r["id"])), unsafe_allow_html=True)

with t_drafts:
    drafts = q("""SELECT d.id, s.name AS supplier, s.phone, d.message, d.created_at
                  FROM reorder_drafts d LEFT JOIN suppliers s ON s.id = d.supplier_id ORDER BY d.id DESC LIMIT 10""")
    if not drafts:
        st.markdown("<div class='ks-muted'>No reorder drafts yet. They appear after a confirmed order runs low on stock.</div>",
                    unsafe_allow_html=True)
    for d in drafts:
        with st.container(border=True):
            st.markdown(f"**{esc(d['supplier'])}** · <span class='ks-muted'>{esc(d['phone'])} · {nice_date(d['created_at'])}</span>",
                        unsafe_allow_html=True)
            st.text(d["message"])
            st.link_button("💬 Open in WhatsApp (you send it)", wa_link(d["phone"], d["message"]))
