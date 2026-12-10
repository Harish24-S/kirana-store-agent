"""Shared UI pieces for the Kirana Saathi pages: DB reads, formatting, theme CSS, receipt card."""
import html
import json
import re
from datetime import datetime
from urllib.parse import quote

import streamlit as st

from common.db import get_conn

SHOP = "Sharma General Store"


def q(sql: str, args=()) -> list[dict]:
    with get_conn() as conn:
        return conn.execute(sql, args).fetchall()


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


def apply_theme() -> dict:
    """Inject the shared CSS (palette follows Streamlit's light/dark theme). Returns the palette."""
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
    #MainMenu, footer, [data-testid="stToolbarActions"], [data-testid="stAppDeployButton"], [data-testid="stMainMenu"],
    [data-testid="stDecoration"], [data-testid="stStatusWidget"] {{ display: none !important; }}
    [data-testid="stHeader"] {{ background: var(--ks-bg); border-bottom: 1px solid var(--ks-border); }}
    [data-testid="stTopNav"] a, [data-testid="stTopNav"] span {{ font-weight: 600; }}
    .block-container {{ padding-top: 4.2rem; padding-bottom: 2rem; max-width: 1400px; }}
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
    .ks-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; margin-bottom: 14px; }}
    @media (max-width: 900px) {{ .ks-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }} }}
    .ks-tile {{ background: var(--ks-surface); border: 1px solid var(--ks-border); border-radius: 16px; padding: 14px 16px;
      box-shadow: var(--ks-shadow); color: var(--ks-text); }}
    .ks-tile .lbl {{ font-size: .74rem; letter-spacing: .06em; text-transform: uppercase; color: var(--ks-muted); font-weight: 600; }}
    .ks-tile .val {{ font-size: 1.6rem; font-weight: 700; margin: 4px 0 2px; font-variant-numeric: tabular-nums; }}
    .ks-tile .sub {{ font-size: .8rem; color: var(--ks-muted); }}
    .ks-tile.red .val {{ color: var(--ks-red); }} .ks-tile.amber .val {{ color: var(--ks-amber); }} .ks-tile.green .val {{ color: var(--ks-green); }}
    .ks-delta {{ font-size: .76rem; font-weight: 600; border-radius: 999px; padding: 1px 8px; }}
    .ks-delta.up {{ background: var(--ks-green-soft); color: var(--ks-green); }}
    .ks-delta.down {{ background: var(--ks-red-soft); color: var(--ks-red); }}
    .ks-delta.flat {{ background: var(--ks-surface2); color: var(--ks-muted); }}
    .ks-table {{ width: 100%; border-collapse: collapse; font-size: .86rem; margin: 0; }}
    .ks-table th {{ text-align: left; color: var(--ks-muted); font-weight: 500; font-size: .74rem; text-transform: uppercase; letter-spacing: .04em;
      border: none; border-bottom: 1px solid var(--ks-border); padding: 6px 4px; background: transparent; }}
    .ks-table td {{ border: none; border-bottom: 1px solid var(--ks-border); padding: 7px 4px; color: var(--ks-text); background: transparent; vertical-align: top; }}
    .ks-table tr:last-child td {{ border-bottom: none; }}
    .ks-table .n {{ text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
    .ks-table .ks-pill {{ margin-top: 0; }}
    .ks-rank {{ display: flex; justify-content: space-between; align-items: center; padding: 7px 0; border-bottom: 1px solid var(--ks-border); font-size: .88rem; }}
    .ks-rank:last-child {{ border-bottom: none; }}
    .ks-rank b {{ display: inline-block; width: 22px; color: var(--ks-saffron); }}
    .ks-msg {{ white-space: pre-wrap; background: var(--ks-surface2); border-radius: 10px; padding: 10px 12px; font-size: .84rem;
      color: var(--ks-text); border: 1px solid var(--ks-border); margin: 6px 0; }}
    [data-testid="stVerticalBlockBorderWrapper"] {{ border-radius: 16px; }}
    </style>""", unsafe_allow_html=True)
    return P


def receipt_html(b: dict) -> str:
    rows = "".join(f"<tr><td>{esc(i['name'])}</td><td class='n'>{esc(i['qty'])}</td><td class='n'>{inr(i['price'])}</td>"
                   f"<td class='n'>{inr(i['amount'])}</td></tr>" for i in b["items"])
    when = datetime.fromisoformat(b["created_at"]).strftime("%d %b, %I:%M %p") if b.get("created_at") else ""
    return (f"<div class='ks-receipt'><div class='ks-rhead'><span>🧾 Bill #{b['id']}</span>"
            f"<span class='ks-badge {b['status']}'>{b['status'].title()}</span></div>"
            f"<div class='ks-rsub'>{esc(b.get('customer') or '')} · {when}</div>"
            f"<table><thead><tr><th>Item</th><th class='n'>Qty</th><th class='n'>Rate</th><th class='n'>Amount</th></tr></thead>"
            f"<tbody>{rows}</tbody></table><div class='ks-total'><span>Total</span><span>{inr(b['total'])}</span></div></div>")


def header(title: str = "Kirana Saathi", icon: str = "🛒"):
    now = datetime.now()
    st.markdown(f"""<div class='ks-header'><div><div class='ks-brand'>{icon} {title}</div><div class='ks-shop'>{SHOP}</div></div>
<div class='ks-date'><b>{now:%A}</b>{now:%d %B %Y}</div></div>""", unsafe_allow_html=True)
