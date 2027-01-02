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
| 7 | Flag low stock | `inventory.get_low_stock` (+ `low_stock_after` from `deduct_stock`), `inventory.stock_outlook` (days left) |
| 8 | Draft supplier reorder messages | `supplier.draft_reorder_message` (WhatsApp `wa.me` link; never sent) |

The LLM never computes prices, totals or stock: the servers do. In the web app the LLM only turns a sentence into items and quantities; code picks the tools and every reply is a template.

## Architecture

```mermaid
flowchart LR
    UI["Counter page<br/>web/ (React)"] -->|"HTTP, one process"| S["server/main.py<br/>(FastAPI)"]
    S --> H["Turn engine<br/>agent/engine.py<br/>(MCP client)"]
    H <-->|"at most one call per sentence"| LLM["Groq: gpt-oss-20b → gpt-oss-120b<br/>fallback: Gemini gemma-4-31b-it"]
    H -->|stdio| INV["inventory"]
    H -->|stdio| BIL["billing"]
    H -->|stdio| CUS["customer_memory"]
    H -->|stdio| SUP["supplier"]
    INV & BIL & CUS & SUP --> DB[("SQLite<br/>data/kirana.db")]
```

Two-phase order: a sentence makes a **draft** bill; the customer's "haan" starts a **deterministic** confirm workflow (no LLM, so stock and money changes can't be hallucinated).

```mermaid
sequenceDiagram
    actor C as Rohan (customer)
    participant H as Turn engine
    participant L as LLM
    participant M as MCP servers
    C->>H: "Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha"
    H->>L: the sentence
    L-->>H: JSON: Maggi 2, doodh 1, biscuit "last time"
    H->>M: inventory.search_products("Maggi"), ("doodh")
    H->>M: customer_memory.get_last_purchased("biscuit") → Good Day Cashew
    H->>M: inventory.suggest_alternatives(Amul, stock 0) → Mother Dairy
    H->>M: billing.create_draft_bill → lines, total
    H-->>C: bill + "Amul khatam hai, Mother Dairy daal diya. Kul ₹85, pakka kar doon?"
    C->>H: "haan"
    H->>M: billing.confirm_bill → inventory.deduct_stock → customer_memory.record_purchase
    H->>M: inventory.get_low_stock → supplier.draft_reorder_message
    H-->>C: thanks + total; the page shows the stock left and the reorder drafts
```

### Turn engine

Typing and voice both use it. `agent/engine.py` takes one sentence and returns speech and screen actions:

1. `agent/parser.py` turns the sentence into JSON (intent, items, quantities). Pure "haan" or "cancel" needs no LLM, everything else one call, and rules take over if no model answers.
   Questions about a product ("Maggi hai kya?", "how much is the bread?") need no LLM either: the agent answers with price and stock and offers it, and "haan" adds it.
   The same goes for what people say around an order: "mera usual de do", "pichli baar kya liya tha?", "koi aur doodh dikhao", "amul hi chahiye", "bas", "discount milega?", "UPI chalega?", "phir se bolo", "biscuit dikhao". Weekly regulars are offered their usual item in the greeting.
2. The engine picks products, swaps what is out of stock, and makes, changes and confirms bills in code, through the MCP servers. Measures are rounded up to whole packs (half a kilo of sugar is one 1 kg pack), and the agent says so.
3. `agent/phrases.py` holds every reply as a template: Hindi in Devanagari with numbers as words to speak, and Hinglish or English with digits for the screen.

Free-tier requests are counted in `agent/llm_budget.py` and stop at `LLM_DAILY_CAP` per model. `uv run python scripts/budget.py` shows what is left.
### Counter page

`web/` is the page the customer and the shopkeeper look at: the talk panel and the shelf on the left, the paper bill on the right. It is React and TypeScript with plain CSS, and its fonts are bundled, so nothing loads from the internet.

- Pick a customer and talk, or type: the bill builds itself. Swaps, "last time" and "usual" are marked on the bill lines. Change amounts with − and +, or remove a line.
- After confirming, the page lists the stock left, and a link for each drafted supplier message.
- A new customer orders at once. After the order the agent asks for a name, once: say it or type it, or choose "No thanks". A name is never read as a product, also before the order. Next time the customer has a card on the first screen, and is offered the last order again. If the name is known already, the agent asks "Aap wahi hain?".
- When there are more customers than fit in one row, "All customers" opens a list with a search field.
- The key **M** (press Esc first if you are typing) shows the MCP tool calls behind each turn. The gear resets the demo data and asks for the demo key, which is kept in memory only.
- Everything the server sends goes through one reducer (`web/src/state/reducer.ts`), and the same action delivered twice changes nothing.

`npm --prefix web test` tests the reducer and the call. `npm --prefix web run shots` runs the page in Chromium against recorded server answers and saves every screen in three sizes to `web/e2e/shots/` (the first time, run `npx playwright install chromium` in `web/`).

### Store page

The owner's side: the same agent answers questions about the shop, by voice or typing, and the page shows the numbers behind the answer. It also works by clicking alone, and no customer has to be chosen.

- Questions: "aaj kitna bika?", "kya khatam ho raha hai?", "Gupta ji ka order dikhao", "aaj kaun aane wala hai?", "kya nahi bech paye?", "log kya maang rahe hain?". The answer is one or two short sentences, and the part of the page it is about gets a turmeric outline for two seconds.
- The page: today's sales with a bar chart of the last 14 days, what to order today and how long it lasts, the reorder messages (open in WhatsApp, mark as sent), customers due today, and lost sales. Lost sales are products that were out of stock when somebody asked, and things the shop does not keep. Below that are four tabs: Products, Customers, Bills and Reorders.
- An open bill is kept while the owner asks. An order said on this page brings the counter back.
- Every number comes from `common/report.py`, both for what the agent says and for what the page shows. "How is this calculated?" gives the rule. Only confirmed bills count, and changes compare with yesterday up to the same time of day.

### Web server

`server/main.py` (FastAPI) is one process for the page, the API and the voice brain. Typing can do everything a call can: both use the same engine and get the same screen actions. If voice fails or is not set up, the site keeps running.

| Endpoint | What it does |
|---|---|
| `GET /healthz` | `{ok, voice: connected / off / retrying}` |
| `GET /api/bootstrap` | customers, products with price and stock, voice on or off |
| `POST /api/session` `{customer_id, lang}` | a session id and the greeting (`customer_id` 0 = walk-in) |
| `POST /api/turn` `{session_id, text}` | `{say: {voice, screen}, actions, ms}` |
| `POST /api/tap` `{session_id, event, payload}` | `{actions}` for `qty_set`, `item_removed`, `bill_cancelled`, `name_set`, `name_known`, `name_skipped`, `view_opened` |
| `POST /api/voice/start` `{session_id, lang}` | the connect parameters from Voqalize, or `busy`, `voice_off`, `failed` |
| `GET /api/store` | every number of the Store page |
| `POST /api/store/sent` `{draft_id, session_id?}` | marks a reorder message as sent, through the MCP tool |
| `POST /api/reset` | fresh demo data; needs `X-Demo-Key` = `DEMO_KEY` |

`make dev` starts it with reload, `make run` serves on `PORT` (default 8000), `make test` runs the tests, `make reset` reseeds while the server is stopped. For a public link see [docs/DEPLOY.md](docs/DEPLOY.md): there `NEW_CUSTOMERS=private` keeps a new name in the browser that added it.

### Voice

One tap on a customer starts the call, and the agent greets. After that the customer just talks: the microphone stays open for the whole order, the customer can talk over the agent, and talk that is not meant for it is ignored.

- The microphone button mutes and unmutes. "End call", "Next customer" or 60 seconds of silence end the call.
- In a loud shop the page offers hold to talk: the microphone is open only while the button or the space bar is held. The gear menu can make that the normal way on this device. It also has the choice of microphone and two quiet sounds.
- Tapping products and typing work during a call too.
- On a computer her animated face stands on the right of the talk panel during a call, and her lips follow her voice. It is [`@voqalize/avatar`](https://docs.voqalize.com/build/avatar), drawn in the browser (WebGL 2) from files on `cdn.voqalize.com`, and it costs no extra credits. "Show Ananya" in the gear menu turns it off. If it cannot load, the page looks as it does without it. It is not shown on phones or on the Store page.

What the face costs, measured with real calls on an M1 in Chromium (medians, with / without the face):

| | With | Without |
|---|---|---|
| Tap to her first word, page already used (5 calls each) | 1.02 s | 1.02 s |
| Tap to her first word, browser just started (6 calls each) | 1.62 s | 1.50 s |
| Frames per second of the page in a whole order (2 calls each) | 58.6 | 59.7 |

The face itself is drawn 30 times a second. The page stops once for 0.13 to 0.15 s when it appears, just after her first word.
- If the microphone is blocked, the voice line is in use or the call is lost, the order goes on by typing, with the same bill.
- The speech recogniser listens in the language the call starts in. Changing हिंदी / English during a call starts a new call in that language and keeps the bill.

How well it hears in market noise is not measured yet.


`voice/brain.py` gives the turn engine a voice through [Voqalize](https://docs.voqalize.com): it speaks each reply, sends the bill and captions to the page as actions, and takes taps on the page as events. After 8 seconds of silence it repeats its open question once (after 4 if noise cut it off), and after a minute it says goodbye. It answers only what is meant for it: other talk in the shop is ignored, and a plain "haan" confirms only right after it asked. A product name that was misheard is asked about, never added. `STT_PATIENCE` (0 to 10) fixes how long it waits through a pause, and `VOICE_ACK=1` turns on Voqalize's own short acknowledgements. To use it, fill the three `VOQALIZE_` values in `.env` and run `make run`. `uv run python voice/run_local.py` connects only the voice, for the agent's Playground in the Voqalize console.

### When the shop does not have it

Customers do not know what the shop sells, so every answer names something. All of this is rules, without an LLM:

- A brand it does not have is never swapped silently: "Monaco biscuit de do" gets "Monaco nahi hai. Parle-G, Good Day aur Marie Gold hain. Kaun sa doon?" A name, "pehla wala", "doosra" or a tap picks one, in the quantity first asked for.
- "Kya kya milta hai?" lists the categories in stock. "Kuch meetha", "nashte ke liye kuch" or "chai ke saath kuch" get up to three products by name.
- A common grocery it does not keep (Colgate, shampoo, namak) is written down for the owner, once per customer visit, and the agent says so. Medicine, tobacco and alcohol get a plain no and are not saved.

The database starts with 20 such requests from the last 7 days (Colgate most, then shampoo, then namak). **They are demo data**, made up by `scripts/seed.py`.

## MCP tools

**inventory**
- `search_products`: fuzzy-match customer words (Hinglish/typos) to products with price and stock.
- `check_stock`: current stock for product_ids (hidden from the LLM to save tokens).
- `suggest_alternatives`: in-stock substitutes, same category, closest price.
- `deduct_stock`: all-or-nothing stock reduction after confirm, once per bill; returns `low_stock_after`.
- `get_low_stock`: products at or below reorder level.
- `get_top_seller`: best-selling in-stock product of a category, for "the one from last time" without a record.
- `list_products`: names and spoken Hindi names, for speaking and display.
- `list_catalog`: every product with price and stock, for the web page and for "what do you have?".
- `note_request`: save a grocery a customer asked for that the shop does not keep.
- `note_missed_demand`: save a request for a product that is out of stock, once per product and order, and later the substitute the customer took.
- `stock_outlook`: what to order: out of stock, low, or under 3 days left.
- `missed_demand`: out-of-stock requests of the last days, their value, and the substitutes taken.
- `top_requests`: what customers asked for that the shop does not keep, and how often.

**billing**
- `create_draft_bill`: draft bill from `[{product_id, qty}]`; prices come from the DB, and quantities are capped at current stock (`adjusted`).
- `update_draft_bill`: replace all items of a draft (e.g. "biscuit hata do").
- `confirm_bill`: finalise a draft; returns items for stock and history updates. Safe to repeat.
- `cancel_draft_bill`: cancel an open draft. Safe to repeat.
- `get_bill`: fetch any bill with lines, total and printable text.
- `sales_summary`: one day's total, bills, average bill, items sold and top 3, and the change against the day before up to the same time.

**customer_memory**
- `find_customer`: by phone (last digits ok) or fuzzy name.
- `get_customer`: one customer by id, with the name the Hindi voice says.
- `find_by_name`: known customers who may be the person who says this name, also if it is spelled another way.
- `list_customers`: everyone's last visit and usual items, without phone numbers, for the web page. The newest names come first.
- `create_customer`: save a new customer's name, once per bill (dedupes on phone).
- `assign_bill`: move one bill and its purchases from the walk-in record to a named customer, in one transaction. Safe to repeat; refuses a bill of another customer.
- `due_today`: regulars whose usual weekday is today, with what they buy.
- `get_purchase_history`: recent visits, usual items, weekly pattern.
- `get_last_purchased`: resolve "woh wala X jo pichli baar liya tha".
- `record_purchase`: save a confirmed bill to history.

**supplier**
- `get_supplier_for_products`: group products by supplier.
- `draft_reorder_message`: one Hinglish WhatsApp draft per supplier + `wa.me` link without a number (never sends).
- `list_reorder_drafts`: saved messages, those still to send first.
- `mark_draft_sent`: the owner has sent a message. Safe to repeat.

## Setup

Needs Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js 22.12 or newer, and free API keys from [Groq](https://console.groq.com/keys) and [Google AI Studio](https://aistudio.google.com/apikey) (fallback).

```bash
./run.sh          # first run creates .env: add the two keys, then run again
```

Or step by step:

```bash
uv sync
cp .env.example .env                    # fill OPENAI_API_KEY (Groq) and FALLBACK_API_KEY (Gemini)
uv run python scripts/reset_demo.py     # drop + reseed demo data
make run                                # build the page, then serve http://localhost:8000
```

The older typed Streamlit app is in `legacy/`, with its own LLM tool loop (`agent/host.py`): `uv run --group legacy streamlit run legacy/app.py`.

Tests: `uv run pytest -q` (servers, parser rules, phrases and engine; no LLM). End-to-end against the real LLMs: `E2E=1 uv run pytest tests/test_e2e_demo.py -v`.

## Demo script

Open http://localhost:8000, choose **Rohan Sharma**, then type:

1. `Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha`
   → draft bill: 2 Maggi, Mother Dairy (Amul is out of stock), Good Day Cashew (his last biscuit). Press Esc, then M, to see the tool calls.
2. `haan`, or the Confirm button
   → confirmed, stock deducted, purchase saved, 2 reorder messages ready.
3. Open **Sharma Dairy** or **Gupta Distributors** under the bill → the drafted WhatsApp message.
4. `aaj kitna bika?` → the Store page opens: sales are up by ₹85, Maggi has 3 left, Amul is under lost sales, and two messages are ready.

Then switch to **Priya Iyer**: `ek kilo cheeni aur do ande`, then `haan`.
Then **Abdul Khan**: `2 Maggi aur ek Parle-G dena`, then `biscuit hata do`.
Then the new customer: `Bhaiya 1 Parle-G`. Nothing is marked "usual", because there's no history.

To start over, use the gear in the top bar (needs `DEMO_KEY`), or stop the server and run `make reset`.

## Assumptions

- The customer picked on the page stands in for the customer's WhatsApp number (in production the number would identify them).
- Supplier messages are **drafted, never sent**: the owner taps the `wa.me` link, picks the supplier and sends.
- Prices are tax-inclusive MRP; no GST breakup.
- All products, customers, suppliers, purchase history and requests for things the shop does not keep are seeded demo data (`scripts/seed.py`).
- Customers who give no name share one "Walk-in" record and get no personalised memory. A name is all that is asked, never a phone number, so two people with the same name are told apart by the full name.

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
| FastAPI, uvicorn | web server | MIT, BSD |
| React, Vite, TypeScript | the page and its build | MIT, MIT, Apache 2.0 |
| `@pipecat-ai/client-js`, `@voqalize/client-transport` | the call in the browser | BSD 2-Clause, MIT |
| `@voqalize/avatar` | her face in a call | MIT; the runtime it loads from Voqalize: [its own terms](https://cdn.voqalize.com/LICENSE) |
| motion, lucide-react | animation, icons | MIT, ISC |
| Instrument Sans, Anek Devanagari (Fontsource) | fonts | SIL OFL 1.1 |
| Vitest, Playwright | page tests and screenshots | MIT, Apache 2.0 |
| Streamlit | the older UI in `legacy/` | Apache 2.0 |
| python-dotenv, pytest | config, tests | BSD, MIT |
| Claude Code | AI coding assistant used to write the code | — |

All code was written from 2026-12-10 on.
