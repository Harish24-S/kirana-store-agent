# Kirana Saathi

Voice agent for the counter of a small Indian grocery store, built for a Voqalize hackathon. Customers order by talking in Hindi, Hinglish or English and the bill builds on screen; the owner can ask about sales, stock and reorders by voice. The Streamlit app is the older typed version and keeps working until the new web UI replaces it.

**Read docs/VOICE_SPEC.md before any change.** It has the architecture, hard rules, screen actions and the demo that must never break.

## Folders

- `servers/`: 4 MCP servers over stdio (inventory, billing, customer_memory, supplier). All prices, totals and stock come from here.
- `common/`: `db.py` (SQLite connection, schema, `run_effect` = once per bill), `text.py` (Roman + Devanagari normalising, typo matching)
- `agent/`: `mcp_client.py` (starts the servers, passes DB_PATH and TZ), `host.py` (LLM tool loop for Streamlit), `prompts.py`
- `app.py`, `dashboard.py`, `ui_common.py`: Streamlit UI
- `scripts/`: seed, reset, CLI demo, smoke test. `tests/`: pytest; `test_bug_*.py` covers the six bugs fixed before the voice work
- `docs/archive/CLAUDE_streamlit.md`: details of the Streamlit app and LLM rotation
- Planned, not built: `agent/engine.py`, `voice/brain.py`, `server/main.py`, `web/`

## Commands

- Install: `uv sync` (Python 3.12)
- Tests (temp DB, no LLM): `uv run pytest -q`
- MCP smoke test (read-only): `uv run python scripts/smoke_mcp.py`
- Reset the demo DB: `uv run python scripts/reset_demo.py`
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

## Working rules

- Push every change to https://github.com/Harish24-S/kirana-store-agent (public). Keep README.md matching the code.
- LLMs: Groq + Gemini free tiers, not Ollama.

## Status (update at the end of every session)

- 2027-01-01: spec written, moved to Python 3.12, six bugs fixed (Devanagari, wrong matches, half-finished confirms, stock limit, server settings, SQLite locking), each with its own test file.
- The voice SDK, FastAPI, uvicorn and httpx are installed but not used yet.
- Next: `agent/engine.py`, then the voice brain, API and web page. None of it is started.
