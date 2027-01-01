# Kirana Saathi 🛒

**An AI counter assistant for a small Indian kirana store: it takes Hinglish orders, bills them, updates stock, remembers regulars and drafts supplier reorders, all through MCP tools.**

## Problem-statement coverage

| # | Capability | MCP tool(s) that implement it |
|---|---|---|
| 1 | Understand Hinglish orders ("do Maggi aur ek doodh") | `inventory.search_products` (rapidfuzz + Hinglish and Hindi-script aliases: doodh, दूध, cheeni, ande, biskut…) |
| 2 | Check stock | `inventory.search_products` (returns `stock`, `in_stock`), `inventory.check_stock` |
| 3 | Suggest substitutes for out-of-stock items | `inventory.suggest_alternatives` |
| 4 | Make bills | `billing.create_draft_bill`, `billing.update_draft_bill`, `billing.confirm_bill` |
| 5 | Update inventory | `inventory.deduct_stock` |
| 6 | Remember customers & past purchases | `customer_memory.get_purchase_history`, `get_last_purchased`, `record_purchase` |
| 7 | Flag low stock | `inventory.get_low_stock` (+ `low_stock_after` from `deduct_stock`) |
| 8 | Draft supplier reorder messages | `supplier.draft_reorder_message` (WhatsApp `wa.me` link; never sent) |

The LLM never computes prices, totals or stock: servers do, and the LLM only picks tools and phrases the reply.

## Architecture

```mermaid
flowchart LR
    UI["Streamlit UI<br/>app.py: Counter + Store dashboard"] --> H["Agent host<br/>agent/host.py<br/>(MCP client + LLM tool loop)"]
    H <-->|"OpenAI-compatible API"| LLM["Groq: qwen3.8-27b → gpt-oss-20b → gpt-oss-120b<br/>fallback: Gemini gemma-4-31b-it"]
    H -->|stdio| INV["inventory"]
    H -->|stdio| BIL["billing"]
    H -->|stdio| CUS["customer_memory"]
    H -->|stdio| SUP["supplier"]
    INV & BIL & CUS & SUP --> DB[("SQLite<br/>data/kirana.db")]
```

Two-phase order: the LLM builds a **draft** bill; the customer's "haan" triggers a **deterministic** confirm workflow in the host (no LLM, so stock and money changes can't be hallucinated).

```mermaid
sequenceDiagram
    actor C as Rohan (customer)
    participant H as Agent host
    participant L as LLM
    participant M as MCP servers
    C->>H: "Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha"
    H->>M: customer_memory.get_purchase_history (prefetch)
    H->>L: prompt + memory + tools
    L->>M: inventory.search_products("Maggi"), ("doodh")
    L->>M: customer_memory.get_last_purchased("biscuit") → Good Day Cashew
    L->>M: inventory.suggest_alternatives(Amul, stock 0) → Mother Dairy
    L->>M: billing.create_draft_bill → bill_text, total
    H-->>C: bill + "Amul khatam, Mother Dairy daal diya" + "pichli baar wala Good Day Cashew" + "Chalega?"
    C->>H: "haan"
    H->>M: billing.confirm_bill → inventory.deduct_stock → customer_memory.record_purchase
    H->>M: inventory.get_low_stock → supplier.draft_reorder_message
    H-->>C: thanks + total + "Owner note: low stock: Maggi (3 left)… Reorder draft ready"
```

### Turn engine (for the voice agent, in progress)

The voice mode will not use the LLM tool loop above. `agent/engine.py` takes one sentence and returns speech and screen actions:

1. `agent/parser.py` turns the sentence into JSON (intent, items, quantities). Pure "haan" or "cancel" needs no LLM, everything else one call, and rules take over if no model answers.
   Questions about a product ("Maggi hai kya?", "how much is the bread?") need no LLM either: the agent answers with price and stock and offers it, and "haan" adds it.
2. The engine picks products, swaps what is out of stock, and makes, changes and confirms bills in code, through the MCP servers. Measures are rounded up to whole packs (half a kilo of sugar is one 1 kg pack), and the agent says so.
3. `agent/phrases.py` holds every reply as a template: Hindi in Devanagari with numbers as words to speak, and Hinglish or English with digits for the screen.

Free-tier requests are counted in `agent/llm_budget.py` and stop at `LLM_DAILY_CAP` per model. `uv run python scripts/budget.py` shows what is left. The web page is not built yet.

### Web server

`server/main.py` (FastAPI) is one process for the page, the API and the voice brain. Typing can do everything a call can: both use the same engine and get the same screen actions. If voice fails or is not set up, the site keeps running.

| Endpoint | What it does |
|---|---|
| `GET /healthz` | `{ok, voice: connected / off / retrying}` |
| `GET /api/bootstrap` | customers, products with price and stock, voice on or off |
| `POST /api/session` `{customer_id, lang}` | a session id and the greeting (`customer_id` 0 = walk-in) |
| `POST /api/turn` `{session_id, text}` | `{say: {voice, screen}, actions, ms}` |
| `POST /api/tap` `{session_id, event, payload}` | `{actions}` for `qty_set`, `item_removed`, `bill_cancelled` |
| `POST /api/voice/start` `{session_id}` | the connect parameters from Voqalize, or `busy`, `voice_off`, `failed` |
| `GET /api/store/{topic}` | not built yet |
| `POST /api/reset` | fresh demo data; needs `X-Demo-Key` = `DEMO_KEY` |

`make dev` starts it with reload, `make run` serves on `PORT` (default 8000), `make test` runs the tests, `make reset` reseeds while the server is stopped. On a public host set `HOST=0.0.0.0` and `BEHIND_PROXY=1`, and run one process only.

### Voice (in progress)

`voice/brain.py` gives the turn engine a voice through [Voqalize](https://docs.voqalize.com): it speaks each reply, sends the bill and captions to the page as actions, and takes taps on the page as events. To talk to it before the web page exists, fill the three `VOQALIZE_` values in `.env`, run `uv run python voice/run_local.py` and open the agent's Playground in the Voqalize console.

## MCP tools

**inventory**
- `search_products`: fuzzy-match customer words (Hinglish/typos) to products with price and stock.
- `check_stock`: current stock for product_ids (hidden from the LLM to save tokens).
- `suggest_alternatives`: in-stock substitutes, same category, closest price.
- `deduct_stock`: all-or-nothing stock reduction after confirm, once per bill; returns `low_stock_after`.
- `get_low_stock`: products at or below reorder level.
- `get_top_seller`: best-selling in-stock product of a category, for "the one from last time" without a record.
- `list_products`: names and spoken Hindi names, for speaking and display.
- `list_catalog`: every product with price and stock, for the web page.

**billing**
- `create_draft_bill`: draft bill from `[{product_id, qty}]`; prices come from the DB, and quantities are capped at current stock (`adjusted`).
- `update_draft_bill`: replace all items of a draft (e.g. "biscuit hata do").
- `confirm_bill`: finalise a draft; returns items for stock and history updates. Safe to repeat.
- `cancel_draft_bill`: cancel an open draft. Safe to repeat.
- `get_bill`: fetch any bill with lines, total and printable text.

**customer_memory**
- `find_customer`: by phone (last digits ok) or fuzzy name.
- `get_customer`: one customer by id, with the name the Hindi voice says.
- `list_customers`: everyone's last visit and usual items, without phone numbers, for the web page.
- `create_customer`: add a walk-in (dedupes on phone).
- `get_purchase_history`: recent visits, usual items, weekly pattern.
- `get_last_purchased`: resolve "woh wala X jo pichli baar liya tha".
- `record_purchase`: save a confirmed bill to history.

**supplier**
- `get_supplier_for_products`: group products by supplier.
- `draft_reorder_message`: one Hinglish WhatsApp draft per supplier + `wa.me` link without a number (never sends).
- `list_reorder_drafts`: recent saved drafts.

## Setup

Needs Python 3.12, [uv](https://docs.astral.sh/uv/), and free API keys from [Groq](https://console.groq.com/keys) and [Google AI Studio](https://aistudio.google.com/apikey) (fallback).

```bash
./run.sh          # first run creates .env: add the two keys, then run again
```

Or step by step:

```bash
uv sync
cp .env.example .env                    # fill OPENAI_API_KEY (Groq) and FALLBACK_API_KEY (Gemini)
uv run python scripts/reset_demo.py     # drop + reseed demo data
uv run streamlit run app.py
```

Tests: `uv run pytest -q` (servers, parser rules, phrases and engine; no LLM). End-to-end against the real LLMs: `E2E=1 uv run pytest tests/test_e2e_demo.py -v`.

## Demo script

Select **Rohan Sharma** in the sidebar, then type:

1. `Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha`
   → draft bill: 2 Maggi, Mother Dairy (Amul is out of stock), Good Day Cashew (his last biscuit). Open "🔧 MCP tool calls".
2. `haan`
   → confirmed, stock deducted, purchase saved, owner note: low stock Maggi + Amul, reorder drafts ready.
3. Open the **Supplier drafts** tab → WhatsApp drafts for Gupta Distributors and Sharma Dairy.

Then switch to **Priya Iyer**: `ek kilo cheeni aur do ande`, then `haan`.
Then **Abdul Khan**: `2 Maggi aur ek Parle-G dena`, then `biscuit hata do`.
Then **Walk-in (new)**: `Bhaiya 1 Parle-G`. No memory line, because there's no history.

Click **Reset demo data** in the sidebar to start over.

## Assumptions

- The customer picked in the sidebar stands in for the customer's WhatsApp number (in production the number would identify them).
- Supplier messages are **drafted, never sent**: the owner taps the `wa.me` link, picks the supplier and sends.
- Prices are tax-inclusive MRP; no GST breakup.
- All products, customers, suppliers and purchase history are seeded demo data (`scripts/seed.py`).
- Walk-ins share one "Walk-in" customer record and get no personalised memory.

## Tools & resources declaration

| Tool / resource | Use | License |
|---|---|---|
| Python 3.12, uv | language, package manager | PSF, MIT/Apache 2.0 |
| MCP Python SDK (`mcp`, FastMCP, stdio) | the 4 MCP servers and the client | MIT |
| Groq API (free tier) | hosts the open-weight models below | free tier, no paid usage |
| `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`, `openai/gpt-oss-120b` | primary LLMs, rotated on rate limits | open-weight (gpt-oss: Apache 2.0; Qwen: see model card) |
| Gemini API (free tier), `gemma-4-31b-it` | fallback LLM | Gemma Terms of Use |
| Voqalize (`voqalize-agent-sdk`) | speech in and out for the voice agent | see vendor terms |
| `openai` Python client | used only as an OpenAI-compatible client for the endpoints above | Apache 2.0 |
| SQLite | database | public domain |
| rapidfuzz | fuzzy Hinglish product matching | MIT |
| Streamlit, pandas | UI | Apache 2.0, BSD |
| python-dotenv, pytest | config, tests | BSD, MIT |
| Claude Code | AI coding assistant used to write the code | — |

All code was written on 2026-12-10.
