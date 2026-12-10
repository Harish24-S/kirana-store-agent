"""Kirana Saathi: Streamlit UI.   uv run streamlit run app.py"""
import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from agent.host import KiranaAgent  # noqa: E402
from common.db import get_conn, init_schema, walk_in_customer_id  # noqa: E402
from seed import seed  # noqa: E402

WALK_IN = "Walk-in (new)"
SERVER_COLORS = {"inventory": "#e3f2fd", "billing": "#fff8e1", "customer_memory": "#f3e5f5", "supplier": "#e8f5e9"}

st.set_page_config(page_title="Kirana Saathi", page_icon="🛒", layout="wide")


# ---------- DB helpers (read-only views for the UI) ----------

def q(sql: str, args=()) -> list[dict]:
    with get_conn() as conn:
        return conn.execute(sql, args).fetchall()


def ensure_db():
    init_schema()
    if not q("SELECT 1 FROM products LIMIT 1"):
        seed()


def wa_link(phone: str | None, msg: str) -> str:
    digits = "".join(c for c in (phone or "") if c.isdigit())
    digits = "91" + digits if len(digits) == 10 else digits
    return f"https://wa.me/{digits}?text={quote(msg, safe='')}"


# ---------- state ----------

ensure_db()
ss = st.session_state
ss.setdefault("agent", KiranaAgent())  # one instance: model rotation state persists across turns
ss.setdefault("messages", [])  # [{role, content, trace?, stats?}]
ss.setdefault("pending_bill_id", None)
ss.setdefault("customer_key", None)


def clear_chat():
    ss.messages, ss.pending_bill_id = [], None


async def _turn(agent: KiranaAgent, history: list, context: dict):
    # Each Streamlit rerun gets a fresh event loop, so MCP sessions open and close inside it.
    try:
        await agent.start()
        return await agent.run_turn(history, context)
    finally:
        await agent.close()


# ---------- sidebar ----------

with st.sidebar:
    st.title("🛒 Kirana Saathi")
    customers = q("SELECT id, name FROM customers WHERE name != 'Walk-in' ORDER BY id")
    options = [f"{c['name']} (#{c['id']})" for c in customers] + [WALK_IN]
    choice = st.selectbox("Customer at counter", options)
    if choice != ss.customer_key:
        if ss.customer_key is not None:
            clear_chat()
        ss.customer_key = choice
    if choice == WALK_IN:
        customer = {"id": walk_in_customer_id(), "name": "Walk-in", "walk_in": True}  # shared row: never use its history
    else:
        c = customers[options.index(choice)]
        customer = {"id": c["id"], "name": c["name"]}

    if st.button("🔄 Reset demo data", use_container_width=True):
        seed(reset=True)
        clear_chat()
        st.toast("Demo data reset")
        st.rerun()

    stats = ss.agent.last_stats or {}
    groq = [p["model"] for p in ss.agent._turn_order()]
    st.caption("Active model")
    st.code(stats.get("model") or (groq[0] if groq else "none"), language=None)
    if stats.get("fallback_used"):
        st.caption("⚠️ Gemini fallback was used last turn")
    if ss.pending_bill_id:
        st.info(f"Draft bill #{ss.pending_bill_id} waiting for confirm")

    st.subheader("Low stock")
    low_box = st.empty()


def render_low_stock():
    low = q("SELECT name, stock FROM products WHERE stock <= reorder_level ORDER BY stock, name")
    if not low:
        low_box.success("Sab stock theek hai")
        return
    low_box.markdown(" ".join(
        f"<span style='display:inline-block;background:#d32f2f;color:#fff;border-radius:12px;"
        f"padding:2px 10px;margin:2px;font-size:0.85em'>{r['name']} · {r['stock']}</span>" for r in low),
        unsafe_allow_html=True)


# ---------- chat ----------

def md(text: str) -> str:
    """Keep plain-text bills plain: a '----------' line would turn the lines above it into a Markdown heading."""
    return "  \n".join("──────────" if re.fullmatch(r"\s*[-=]{3,}\s*", l) else l for l in text.split("\n"))


def render_trace(trace: list, stats: dict):
    servers = {t["server"] for t in trace}
    models = ", ".join(stats.get("models_used") or []) or "no LLM (workflow)"
    st.caption(f"{len(trace)} MCP calls across {len(servers)} servers · {stats.get('llm_calls', 0)} LLM calls · {models}"
               f" · {stats.get('tokens', {}).get('total', 0)} tokens")
    with st.expander("🔧 MCP tool calls"):
        if not trace:
            st.write("No tool calls.")
        else:
            df = pd.DataFrame([{"#": i + 1, "mode": t["mode"], "server": t["server"], "tool": t["tool"],
                                "args": json.dumps(t["args"], ensure_ascii=False), "result preview": t["result_preview"],
                                "ms": t["ms"], "model": t.get("model") or ""} for i, t in enumerate(trace)])
            styled = df.style.apply(
                lambda r: [f"background-color:{SERVER_COLORS.get(r['server'], '')};color:#111"] * len(r), axis=1)
            st.dataframe(styled, hide_index=True, use_container_width=True)
        if stats.get("errors"):
            st.caption("Errors / rotations: " + " | ".join(stats["errors"]))


st.header(f"Counter: {customer['name']}")
for m in ss.messages:
    with st.chat_message(m["role"], avatar="🧑" if m["role"] == "user" else "🧔🏽"):
        st.markdown(md(m["content"]))
        if m["role"] == "assistant":
            render_trace(m.get("trace", []), m.get("stats", {}))

if prompt := st.chat_input("Order boliye... e.g. 'do Maggi aur ek doodh'"):
    ss.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user", avatar="🧑"):
        st.markdown(prompt)
    history = [{"role": m["role"], "content": m["content"]} for m in ss.messages]
    context = {"customer": customer, "weekday": datetime.now().strftime("%A"), "pending_bill_id": ss.pending_bill_id}
    with st.chat_message("assistant", avatar="🧔🏽"):
        with st.spinner("Bhaiya soch rahe hain..."):
            reply, trace, pending = asyncio.run(_turn(ss.agent, history, context))
        stats = dict(ss.agent.last_stats)
        ss.pending_bill_id = pending
        st.markdown(md(reply))
        render_trace(trace, stats)
    ss.messages.append({"role": "assistant", "content": reply, "trace": trace, "stats": stats})
    st.rerun()  # refresh sidebar (model, pending bill, low stock) and tabs

render_low_stock()

# ---------- tabs ----------

st.divider()
t_inv, t_bills, t_drafts = st.tabs(["Inventory", "Bills", "Supplier drafts"])

with t_inv:
    inv = pd.DataFrame(q("""SELECT p.id, p.name, p.category, p.unit, p.price, p.stock, p.reorder_level, s.name AS supplier
                            FROM products p LEFT JOIN suppliers s ON s.id = p.supplier_id ORDER BY p.category, p.name"""))

    def _inv_color(r):
        if r["stock"] == 0:
            c = "background-color:#ffcdd2;color:#b71c1c"
        elif r["stock"] <= r["reorder_level"]:
            c = "background-color:#ffe0b2;color:#e65100"
        else:
            c = ""
        return [c] * len(r)

    st.dataframe(inv.style.apply(_inv_color, axis=1).format({"price": "₹{:g}"}), hide_index=True, use_container_width=True)
    st.caption("Red = out of stock · Orange = at/below reorder level")

with t_bills:
    bills = q("""SELECT b.id, c.name AS customer, b.status, b.total, b.items_json, b.created_at
                 FROM bills b LEFT JOIN customers c ON c.id = b.customer_id ORDER BY b.id DESC LIMIT 5""")
    if not bills:
        st.write("No bills yet.")
    for b in bills:
        items = ", ".join(f"{i['qty']} x {i['name']}" for i in json.loads(b["items_json"]))
        icon = "✅" if b["status"] == "confirmed" else "📝"
        st.markdown(f"{icon} **Bill #{b['id']}** · {b['customer']} · {b['status']} · **₹{b['total']:g}** · "
                    f"{b['created_at']}  \n{items}")

with t_drafts:
    drafts = q("""SELECT d.id, s.name AS supplier, s.phone, d.message, d.created_at
                  FROM reorder_drafts d LEFT JOIN suppliers s ON s.id = d.supplier_id ORDER BY d.id DESC LIMIT 10""")
    if not drafts:
        st.write("No reorder drafts yet.")
    for d in drafts:
        with st.container(border=True):
            st.markdown(f"**#{d['id']} · {d['supplier']}** ({d['phone']}) · {d['created_at']}")
            st.text(d["message"])
            st.link_button("Open in WhatsApp (you send it)", wa_link(d["phone"], d["message"]))
