# Kirana Saathi

Voice agent for the counter of a small Indian grocery store, built for a Voqalize hackathon. Customers order by talking in Hindi, Hinglish or English and the bill builds on screen; the owner can ask about sales, stock and reorders by voice. The Streamlit app is the older typed version and keeps working until the new web UI replaces it.

**Read docs/VOICE_SPEC.md before any change.** It has the architecture, hard rules, screen actions and the demo that must never break.

## Folders

- `servers/`: 4 MCP servers over stdio (inventory, billing, customer_memory, supplier). All prices, totals and stock come from here.
- `common/`: `db.py` (SQLite connection, schema, `run_effect` = once per bill), `text.py` (Roman + Devanagari normalising, typo matching)
- `agent/`, new turn engine: `engine.py` (`StoreEngine`, `CounterSession`, `handle()` yields Say/Show), `parser.py` (words -> JSON: rules, one LLM call, rules again), `phrases.py` (every reply, spoken and on screen), `llm_budget.py` (requests per model per 24 h)
- `voice/`: `brain.py` (the Voqalize brain: engine events -> speech and screen actions, one `KiranaBrain` per call), `run_local.py` (connects it from this computer)
- `agent/`, Streamlit: `host.py` (LLM tool loop), `prompts.py`. Both use `mcp_client.py` (starts the servers, passes DB_PATH and TZ)
- `app.py`, `dashboard.py`, `ui_common.py`: Streamlit UI
- `scripts/`: seed, reset, CLI demo, smoke test, `budget.py`, `parser_eval.py`. `tests/`: pytest; `test_bug_*.py` covers the six bugs fixed before the voice work
- `docs/archive/CLAUDE_streamlit.md`: details of the Streamlit app and LLM rotation
- Planned, not built: `server/main.py`, `web/`

## Commands

- Install: `uv sync` (Python 3.12)
- Tests (temp DB, no LLM): `uv run pytest -q`
- MCP smoke test (read-only): `uv run python scripts/smoke_mcp.py`
- Reset the demo DB: `uv run python scripts/reset_demo.py`
- LLM requests used and left (makes none): `uv run python scripts/budget.py`
- Parser check with real models (20 requests, 2.5 min; ask first, `--dry-run` is free): `uv run python scripts/parser_eval.py`
- Voice agent for the Voqalize Playground (real parser, uses quota): `uv run python voice/run_local.py`
- Streamlit UI: `uv run streamlit run app.py`
- CLI demo (real LLM, about 10k tokens, resets the DB): `uv run python scripts/cli_demo.py`
- E2E (real LLMs, about 5 min, uses quota): `E2E=1 uv run pytest tests/test_e2e_demo.py -v`

## Demo data (after reset)

- Suppliers: 1 Gupta Distributors (noodles, biscuit, snacks, tea, soap), 2 Sharma Dairy (milk, eggs, bread), 3 Jain Traders (rice, atta, dal, oil, sugar).
- Out of stock: Amul Taaza Milk 500ml (substitute: Mother Dairy). Low stock: Amul milk, Farm Eggs Tray, Pillsbury Atta, Maggi 70g (5 left).
- After Rohan's demo order, reorders are drafted for Amul (0 left, Sharma Dairy) and Maggi (3 left, Gupta Distributors).
- Customers: 1 Rohan Sharma (Sunday regular; Maggi, milk, biscuits; last biscuit = Good Day Cashew), 2 Priya Iyer (Nandini milk, Marie Gold), 3 Abdul Khan (monthly staples, no pattern), 4 Neha Gupta (most mornings), 5 Vikram Singh (every week on TODAY's weekday), 6 Anjali Mehta (snacks/tea).
- History: about 30 days of confirmed bills (fixed random seed) plus a few walk-in bills earlier today. Rohan, Priya and Abdul have ONLY their planted visits (Rohan exactly 4). 9 missed_demand rows for Amul. No reorder drafts are seeded.
- Never change these facts when touching seed.py. Every new product needs a `HINDI` entry (aliases_hi, spoken_hi).

## Engine decisions

- Parser output has one field more than the spec prompt asked for: `unit` (kg, g, l, ml, dozen). The engine turns measures into whole packs, always rounding up, and says so when the customer gets more than asked. Without it "5 kilo atta" would bill five 5 kg bags.
- `qty` 0 on a removal = the whole line. Empty `say` = the last item ("haan, do kar do"). "maggi do" = give Maggi (1); "maggi do kar do" = make it two.
- A bare "nahi" never cancels: the bill stays open and the agent asks what to change.
- A turn cut off while parsing is cancelled; after that it finishes in the background. The same sentence again (or a longer one that starts with it) starts from the bill as it was before.
- Confirm re-checks stock first. If another customer bought it meanwhile, the bill is corrected and the customer is asked again.
- A cancelled draft stays in `bills` with no items, so its id is never reused.
- The engine does not write `missed_demand` rows yet (only Streamlit does).

## Voice decisions

- A brain may speak only in `greet`, `on_user_message` and `on_user_idle`. Taps (`on_rtvi`) are silent: what the engine would say becomes a caption.
- `CounterSession.on_show` is set to the brain during a call: every Show goes straight to the page, even after an interruption, and `handle()` yields only Say. It is unset when the call ends, so typing gets its Shows back.
- `engine.sessions` holds sessions by id. `session.init`: `session_id` (attach, the open bill survives), `customer_id` (missing = Rohan, unknown = walk-in), `lang`.
- A reply counts as heard only if its audio played to the end: `on_finalize` corrects the engine's `heard` after an interruption.
- Reply language comes from the parser, never from `msg.language`. Voice switches after 2 turns in a row (`switch_after`), typing after 1.
- The voice (Ananya, env `VOICE_ID`) is a woman: feminine forms in `phrases.py` (a test checks). didi and behenji are filler words like bhaiya.
- After 6 minutes the next sentence is still carried out (it may be the "haan"), then a goodbye ends the call. Idle level 2 ends it too.
- Brain tests use Voqalize's text driver: `uv run pytest -q tests/test_brain.py` (no network, no LLM).

## Working rules

- Push every change to https://github.com/Harish24-S/kirana-store-agent (public). Keep README.md matching the code.
- LLMs: Groq + Gemini free tiers, not Ollama.

## Status (update at the end of every session)

- 2027-01-01: spec written, moved to Python 3.12, six bugs fixed (Devanagari, wrong matches, half-finished confirms, stock limit, server settings, SQLite locking), each with its own test file.
- 2027-01-02: turn engine, parser, phrases and the free-tier budget built and tested. Live check with gpt-oss-20b: 16/20 at first; after a prompt fix 3 of the 4 misses passed (the other 16 were not rerun with the new prompt), and a code check now covers the last one. Median about 0.6 s and 610 tokens per call. 24 requests used.
- 2027-01-02: voice brain built and tested with the text driver.
- FastAPI, uvicorn and httpx are installed but not used yet.
- Next: the API and web page (none started), then real answers for the store topics (now "coming soon").
