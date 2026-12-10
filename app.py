"""Kirana Saathi: Streamlit app with two pages, Counter (chat agent) and Store dashboard (SQLite only).
uv run streamlit run app.py"""
import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from agent.host import KiranaAgent  # noqa: E402
from common.db import get_conn, init_schema, walk_in_customer_id  # noqa: E402
from dashboard import dashboard_page  # noqa: E402
from seed import seed  # noqa: E402
from servers.customer_server import create_customer, get_purchase_history  # noqa: E402
from ui_common import apply_theme, esc, header, inr, inr_text, load_bill, nice_date, q, receipt_html  # noqa: E402

WALK_IN = "Walk-in customer"
SAMPLES = ["Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha",
           "Bhaiya 1 Parle-G aur 2 ande",
           "Ek Tata chai patti aur 1 kilo cheeni dena"]
DEFAULT_HINT = "Order boliye... e.g. 'do Maggi aur ek doodh'"
BILL_TOOLS = ("create_draft_bill", "update_draft_bill", "confirm_bill", "get_bill")

st.set_page_config(layout="wide", page_title="Kirana Saathi", page_icon="🛒")


def ensure_db():
    init_schema()
    if not q("SELECT 1 FROM products LIMIT 1"):
        seed()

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


# ---------- render pieces ----------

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
    n_drafts = q("SELECT COUNT(*) AS n FROM reorder_drafts WHERE status = 'draft'")[0]["n"]
    pills = "".join(f"<span class='ks-pill red'>⛔ {esc(r['name'])}</span>" for r in out)
    pills += "".join(f"<span class='ks-pill amber'>⚠️ {esc(r['name'])} · {r['stock']}</span>" for r in low)
    pills = pills or "<span class='ks-pill green'>✅ Sab stock theek hai</span>"
    drafts = (f"<div class='ks-hint'>📨 Reorder drafts ready: <b>{n_drafts}</b></div>" if n_drafts
              else "<div class='ks-muted' style='margin-top:10px'>Reorder drafts ready: 0</div>")
    st.markdown(f"<div class='ks-card'><h4>Stock alerts</h4>{pills}{drafts}</div>", unsafe_allow_html=True)


def counter_page():
    # ---------- sidebar ----------

    customers = q("SELECT id, name, phone FROM customers WHERE name != 'Walk-in' ORDER BY id")
    labels = {c["id"]: c["name"] for c in customers}
    with st.sidebar:
        st.markdown("### 🛒 Counter")
        choice = st.selectbox("Customer at counter", [*labels, WALK_IN], key="cust_sel",
                              format_func=lambda k: labels.get(k, k), on_change=reset_counter, disabled=ss.busy)
        st.toggle("🔍 Show agent internals (for judges)", key="internals")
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
    header()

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

# ---------- app ----------

ss.setdefault("internals", False)
for k in ("cust_sel", "internals", "walkin_text"):  # keep widget values when switching pages
    if k in ss:
        ss[k] = ss[k]
ss.palette = apply_theme()
st.navigation([st.Page(counter_page, title="Counter", icon="🛒", url_path="counter", default=True),
               st.Page(dashboard_page, title="Store dashboard", icon="📊", url_path="dashboard")],
              position="top").run()
