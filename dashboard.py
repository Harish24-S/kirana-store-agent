"""Store dashboard page: sales, stock health, missed demand, customers and supplier drafts. SQLite only, no LLM."""
import re
from datetime import datetime, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from common.db import get_conn
from servers.customer_server import get_purchase_history
from ui_common import esc, inr, load_bill, nice_date, q, receipt_html, wa_link

WEEKDAY_RE = re.compile(r"buys (.+) most (\w+?)s \(")


# ---------- small render helpers ----------

def card(title: str, inner: str) -> str:
    return f"<div class='ks-card'><h4>{title}</h4>{inner}</div>"


def show(html_: str):
    st.markdown(html_, unsafe_allow_html=True)


def delta(today: float, yday: float, money: bool = False) -> str:
    """Today so far vs yesterday up to the same clock time (a full yesterday would always look like a drop)."""
    if not yday:
        return "<span class='ks-delta flat'>no sales by now yesterday</span>"
    pct = (today - yday) / yday * 100
    cls, arrow = ("up", "▲") if pct > 0.5 else ("down", "▼") if pct < -0.5 else ("flat", "■")
    return (f"<span class='ks-delta {cls}'>{arrow} {abs(pct):.0f}%</span> <span class='sub'>vs "
            f"{inr(round(yday)) if money else f'{yday:,.0f}'} by this time yesterday</span>")


def tile(label: str, value: str, sub: str = "", tone: str = "") -> str:
    return f"<div class='ks-tile {tone}'><div class='lbl'>{label}</div><div class='val'>{value}</div><div class='sub'>{sub}</div></div>"


def short(name: str) -> str:
    """'Maggi 2-Minute Noodles 70g' -> 'Maggi 2-Minute Noodles' (drop the pack size for pills)."""
    return re.sub(r"\s+\(?\d+(\.\d+)?\s*(g|kg|ml|l|pcs)\)?$", "", name, flags=re.I)


def bar(df: pd.DataFrame, x: str, y: str, color: str, muted: str, horizontal: bool = False, fmt: str = ",.0f"):
    enc_v = alt.X(f"{x}:Q", title=None, axis=alt.Axis(format=fmt)) if horizontal else alt.Y(f"{y}:Q", title=None, axis=alt.Axis(format=fmt))
    enc_k = alt.Y(f"{y}:N", sort="-x", title=None) if horizontal else alt.X(f"{x}:O", title=None, sort=None)
    c = (alt.Chart(df).mark_bar(color=color, cornerRadiusEnd=4)
         .encode(**({"x": enc_v, "y": enc_k} if horizontal else {"x": enc_k, "y": enc_v}),
                 tooltip=[alt.Tooltip(f"{x if not horizontal else y}", title=""),
                          alt.Tooltip(f"{y if not horizontal else x}:Q", title="Sales ₹", format=",.0f")])
         .properties(height=260).configure_view(strokeWidth=0)
         .configure_axis(grid=False, labelColor=muted, domain=False, ticks=False)
         .configure(background="transparent"))
    st.altair_chart(c, use_container_width=True)


def mark_sent(draft_id: int):
    with get_conn() as conn:
        conn.execute("UPDATE reorder_drafts SET status = 'sent' WHERE id = ?", (draft_id,))
    st.toast("Marked as sent")


HOW_TO = """
All numbers come from `data/kirana.db` (no LLM). Only **confirmed** bills count; drafts and cancelled bills never do.
A bill's time is when it was created (`bills.created_at`, local time).

| Number | Rule | Check it with |
|---|---|---|
| Today's sales | Sum of totals of today's confirmed bills | `SELECT SUM(total) FROM bills WHERE status='confirmed' AND date(created_at)=date('now','localtime')` |
| Bills today | Count of those bills | same query with `COUNT(*)` |
| Avg bill | Today's sales ÷ bills today | |
| Items sold | Units on today's purchase lines | `SELECT SUM(qty) FROM purchases WHERE date(purchased_at)=date('now','localtime')` |
| ▲/▼ % | Today so far vs yesterday **up to the same clock time** | add `AND time(created_at) <= time('now','localtime')` with `'-1 day'` |
| Out of stock | Products with stock 0 | `SELECT COUNT(*) FROM products WHERE stock=0` |
| Low stock | Stock above 0 and ≤ reorder level | `SELECT COUNT(*) FROM products WHERE stock>0 AND stock<=reorder_level` |
| Stock OK | All products − out − low | |
| Inventory value | Σ price × stock (selling price) | `SELECT SUM(price*stock) FROM products` |
| Avg / day | Units sold in the last 14 full days (not today) ÷ 14 | `SELECT SUM(qty)/14.0 FROM purchases WHERE product_id=? AND date(purchased_at) BETWEEN date('now','localtime','-14 days') AND date('now','localtime','-1 day')` |
| Days left | Stock ÷ avg per day | |
| Top 5 | Units sold in the last 7 days incl. today | `... WHERE date(purchased_at) > date('now','localtime','-7 days') GROUP BY product_id ORDER BY SUM(qty) DESC` |
| Missed demand value | 1 unit × price per out-of-stock request | `SELECT SUM(p.price) FROM missed_demand m JOIN products p ON p.id=m.product_id` |

Demo data: `scripts/seed.py` plants ~30 days of history plus a few walk-in bills this morning (one per hour after 8 am),
so "today" already has sales before anyone uses the Counter. Every order confirmed at the Counter adds to these numbers.
"""


# ---------- data ----------

def load_frames():
    bills = pd.DataFrame(q("SELECT b.id, b.customer_id, b.total, b.created_at FROM bills b WHERE b.status = 'confirmed'"))
    lines = pd.DataFrame(q("""SELECT pu.customer_id, pu.bill_id, pu.product_id, pu.qty, pu.price, pu.purchased_at,
                                     p.name, p.category
                              FROM purchases pu JOIN products p ON p.id = pu.product_id"""))
    for df, col in ((bills, "created_at"), (lines, "purchased_at")):
        if df.empty:
            continue
        df["ts"] = pd.to_datetime(df[col])
        df["date"] = df["ts"].dt.date
    if not lines.empty:
        lines["amount"] = lines["qty"] * lines["price"]
    return bills, lines


# ---------- page ----------

def dashboard_page():
    P = st.session_state.palette
    now = datetime.now()
    today = now.date()
    yday = today - timedelta(days=1)
    bills, lines = load_frames()

    # KPI tiles: confirmed bills by bill time; items from the purchase lines of those bills.
    def day_stats(d, until=None):
        b = bills[bills["date"] == d] if not bills.empty else bills
        l = lines[lines["date"] == d] if not lines.empty else lines
        if until is not None:  # same clock time on the comparison day
            b, l = (b[b["ts"] <= until] if len(b) else b), (l[l["ts"] <= until] if len(l) else l)
        n = len(b)
        sales = float(b["total"].sum()) if n else 0.0
        return sales, n, (sales / n if n else 0.0), float(l["qty"].sum()) if len(l) else 0.0

    t, y = day_stats(today), day_stats(yday, now - timedelta(days=1))
    show("<div class='ks-grid'>"
         + tile("Today's sales", inr(round(t[0])), delta(t[0], y[0], money=True))
         + tile("Bills today", f"{t[1]:,}", delta(t[1], y[1]))
         + tile("Avg bill", inr(round(t[2])), delta(t[2], y[2], money=True))
         + tile("Items sold", f"{t[3]:,.0f}", delta(t[3], y[3]))
         + "</div>")

    # Stock health
    prods = pd.DataFrame(q("SELECT id, name, category, price, stock, reorder_level FROM products"))
    out_n = int((prods["stock"] == 0).sum())
    low_n = int(((prods["stock"] > 0) & (prods["stock"] <= prods["reorder_level"])).sum())
    ok_n = len(prods) - out_n - low_n
    value = float((prods["price"] * prods["stock"]).sum())
    show("<div class='ks-grid'>"
         + tile("Out of stock", f"{out_n}", "products at 0", "red")
         + tile("Low stock", f"{low_n}", "at or below reorder level", "amber")
         + tile("Stock OK", f"{ok_n}", f"of {len(prods)} products", "green")
         + tile("Inventory value", inr(round(value)), "at selling price")
         + "</div>")

    with st.expander("ℹ️ How these numbers are calculated (and how to check them)"):
        st.markdown(HOW_TO, unsafe_allow_html=False)

    # Running out soon + top products
    # Avg/day = units sold in the last 14 COMPLETE days (today's half day left out) / 14.
    recent = lines[(lines["date"] >= today - timedelta(days=14)) & (lines["date"] < today)] if not lines.empty else lines
    sold14 = recent.groupby("product_id")["qty"].sum() if len(recent) else pd.Series(dtype=float)
    prods["avg"] = prods["id"].map(sold14).fillna(0) / 14
    prods["days"] = prods.apply(lambda r: 0 if r["stock"] == 0 else (r["stock"] / r["avg"] if r["avg"] else float("inf")), axis=1)
    # Same rules as the tiles: Out = stock 0, Low = stock <= reorder level; plus "Selling fast" = under 3 days left.
    soon = prods[(prods["stock"] <= prods["reorder_level"]) | (prods["days"] < 3)].sort_values(["days", "stock"])

    def status(r):
        if r["stock"] == 0:
            return "<span class='ks-pill red'>Out</span>"
        if r["stock"] <= r["reorder_level"]:
            return f"<span class='ks-pill amber'>Low · reorder at {r['reorder_level']}</span>"
        return "<span class='ks-pill amber'>Selling fast</span>"

    def days_s(d):
        return "–" if d == float("inf") else f"{d:.1f}"

    rows = "".join(f"<tr><td>{esc(r['name'])}</td><td class='n'>{r['stock']}</td><td class='n'>{r['avg']:.1f}</td>"
                   f"<td class='n'>{days_s(r['days'])}</td><td>{status(r)}</td></tr>" for _, r in soon.iterrows())
    week = lines[lines["date"] > today - timedelta(days=7)] if not lines.empty else lines
    top = (week.groupby("name").agg(qty=("qty", "sum"), amount=("amount", "sum")).sort_values("qty", ascending=False).head(5)
           if len(week) else pd.DataFrame())
    top_html = "".join(f"<div class='ks-rank'><span><b>{i}</b>{esc(n)}</span><span class='ks-muted'>{r['qty']:.0f} sold · {inr(r['amount'])}</span></div>"
                       for i, (n, r) in enumerate(top.iterrows(), 1)) or "<div class='ks-muted'>No sales this week</div>"
    c1, c2 = st.columns([3, 2], gap="large")
    with c1:
        show(card("Running out soon", "<table class='ks-table'><thead><tr><th>Product</th><th class='n'>Stock</th>"
                  "<th class='n'>Avg / day</th><th class='n'>Days left</th><th>Status</th></tr></thead>"
                  f"<tbody>{rows}</tbody></table><div class='ks-meta'>Out = stock 0 · Low = stock ≤ reorder level · Selling fast = "
                  "under 3 days left. Avg / day = units sold in the last 14 full days ÷ 14; days left = stock ÷ avg / day.</div>"))
    with c2:
        show(card("Top 5 products, last 7 days", top_html))

    # Charts
    c1, c2 = st.columns(2, gap="large")
    with c1:
        st.markdown("<div class='ks-section'>Sales, last 14 days</div>", unsafe_allow_html=True)
        days = pd.date_range(today - timedelta(days=13), today).date
        daily = bills.groupby("date")["total"].sum() if not bills.empty else pd.Series(dtype=float)
        df = pd.DataFrame({"day": [d.strftime("%a %d") for d in days], "sales": [float(daily.get(d, 0)) for d in days]})
        bar(df, "day", "sales", P["saffron"], P["muted"])
    with c2:
        st.markdown("<div class='ks-section'>Sales by category, last 30 days</div>", unsafe_allow_html=True)
        last30 = lines[lines["date"] > today - timedelta(days=30)] if not lines.empty else lines
        cat = last30.groupby("category")["amount"].sum().reset_index().rename(columns={"amount": "sales"}) if len(last30) else pd.DataFrame({"category": [], "sales": []})
        bar(cat, "sales", "category", P["green"], P["muted"], horizontal=True)

    # Missed demand + customers
    c1, c2 = st.columns([2, 3], gap="large")
    with c1:
        md = pd.DataFrame(q("""SELECT m.created_at, p.name AS product, p.price, s.name AS substitute
                               FROM missed_demand m JOIN products p ON p.id = m.product_id
                               LEFT JOIN products s ON s.id = m.substitute_id"""))
        if md.empty:
            inner = "<div class='ks-muted'>No requests for out-of-stock items yet.</div>"
        else:
            asked = md.groupby("product").size().sort_values(ascending=False)
            subs = md.dropna(subset=["substitute"]).groupby("substitute").size().sort_values(ascending=False)
            inner = (f"<div class='ks-grid' style='grid-template-columns:1fr 1fr;margin-bottom:8px'>"
                     f"{tile('Requests', f'{len(md)}', 'for out-of-stock items', 'red')}"
                     f"{tile('Value at risk', inr(round(md['price'].sum())), '1 unit per request')}</div>"
                     "<div class='ks-muted'>Most asked for</div>"
                     + "".join(f"<span class='ks-pill red'>{esc(n)} · {c}</span>" for n, c in asked.head(3).items())
                     + "<div class='ks-muted' style='margin-top:10px'>Top substitutes used</div>"
                     + "".join(f"<span class='ks-pill green'>{esc(n)} · {c}</span>" for n, c in subs.head(3).items()))
        show(card("Missed demand", inner))
    with c2:
        custs = q("SELECT id, name FROM customers WHERE name != 'Walk-in' ORDER BY id")
        weekday = datetime.now().strftime("%A")
        reg_rows, due = "", []
        for c in custs:
            span = q("SELECT COUNT(DISTINCT bill_id) AS visits, SUM(qty * price) AS spend, MAX(purchased_at) AS last "
                     "FROM purchases WHERE customer_id = ?", (c["id"],))[0]
            if not span["visits"]:
                continue
            h = get_purchase_history(c["id"], limit=50)
            usual = "".join(f"<span class='ks-pill'>{esc(short(u['name']))}</span>" for u in h.get("usual_items", []))
            m = WEEKDAY_RE.match(h.get("pattern") or "")
            if m and m.group(2) == weekday:
                due.append((c["name"], m.group(1), usual))
            if span["visits"] >= 2:
                reg_rows += (f"<tr><td><b>{esc(c['name'])}</b></td><td class='n'>{span['visits']}</td>"
                             f"<td class='n'>{inr(round(span['spend']))}</td><td>{nice_date(span['last'])}</td><td>{usual}</td></tr>")
        due_html = "".join(f"<div class='ks-hint' style='color:var(--ks-text)'>🔔 <b>{esc(n)}</b> usually comes on {weekday}s "
                           f"for {esc(short(item))}.<div style='margin-top:4px'>{usual}</div></div>" for n, item, usual in due)
        due_html = due_html or f"<div class='ks-muted'>Nobody usually comes on {weekday}s.</div>"
        show(card("Customer insights", "<table class='ks-table'><thead><tr><th>Regular</th><th class='n'>Visits</th>"
                  "<th class='n'>Spend</th><th>Last visit</th><th>Usual items</th></tr></thead>"
                  f"<tbody>{reg_rows}</tbody></table><h4 style='margin-top:16px'>Due today</h4>{due_html}"))

    # Supplier panel
    st.markdown("<div class='ks-section'>📨 Supplier reorders</div>", unsafe_allow_html=True)
    drafts = q("""SELECT d.id, d.status, d.message, d.created_at, s.id AS sid, s.name AS supplier, s.phone
                  FROM reorder_drafts d LEFT JOIN suppliers s ON s.id = d.supplier_id
                  ORDER BY d.status = 'sent', d.id DESC""")
    if not drafts:
        show("<div class='ks-card ks-muted'>No reorder drafts yet. They appear after a confirmed order runs low on stock.</div>")
    groups: dict[str, list] = {}
    for d in drafts:
        groups.setdefault(d["supplier"] or "Unknown supplier", []).append(d)
    cols = st.columns(max(1, min(3, len(groups)))) if groups else []
    for i, (sup, ds) in enumerate(groups.items()):
        with cols[i % len(cols)], st.container(border=True):
            pending = sum(d["status"] == "draft" for d in ds)
            show(f"<div class='ks-name'>{esc(sup)}</div><div class='ks-muted'>📞 {esc(ds[0]['phone'] or '–')} · "
                 f"{pending} to send</div>")
            for d in ds[:4]:
                pill = ("<span class='ks-pill amber'>Draft</span>" if d["status"] == "draft"
                        else "<span class='ks-pill green'>Sent</span>")
                show(f"<div style='margin-top:10px'>{pill} <span class='ks-muted'>{nice_date(d['created_at'])}</span></div>"
                     f"<div class='ks-msg'>{esc(d['message'])}</div>")
                b1, b2 = st.columns(2)
                b1.link_button("💬 Open in WhatsApp", wa_link(d["phone"], d["message"]), use_container_width=True)
                b2.button("✅ Mark as sent" if d["status"] == "draft" else "Sent", key=f"sent{d['id']}",
                          on_click=mark_sent, args=(d["id"],), disabled=d["status"] == "sent", use_container_width=True)

    # Raw tables
    st.markdown("<div class='ks-section'>🏪 Store data</div>", unsafe_allow_html=True)
    t_inv, t_bills = st.tabs(["📦 Inventory", "🧾 Recent bills"])
    with t_inv:
        inv = pd.DataFrame(q("""SELECT p.name AS Product, p.category AS Category, p.unit AS Unit, p.price AS Price,
                                       p.stock AS Stock, p.reorder_level AS "Reorder at", s.name AS Supplier
                                FROM products p LEFT JOIN suppliers s ON s.id = p.supplier_id ORDER BY p.category, p.name"""))
        inv.insert(0, "Status", ["⛔ Out" if s == 0 else "⚠️ Low" if s <= r else "✅ OK"
                                 for s, r in zip(inv["Stock"], inv["Reorder at"])])
        st.dataframe(inv, hide_index=True, use_container_width=True, height=420,
                     column_config={"Price": st.column_config.NumberColumn(format="₹%.0f")})
    with t_bills:
        recent_b = q("SELECT id FROM bills ORDER BY created_at DESC, id DESC LIMIT 6")
        if not recent_b:
            show("<div class='ks-muted'>No bills yet.</div>")
        cols = st.columns(3)
        for i, r in enumerate(recent_b):
            with cols[i % 3]:
                show(receipt_html(load_bill(r["id"])))
