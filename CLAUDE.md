# Kirana Saathi

Hackathon project (3-4 hrs). Follow this spec in every session.

## SPEC

- Goal: AI agent for a small kirana store. Understands Hinglish orders, checks stock, suggests substitutes for out-of-stock items, makes bills, updates inventory, remembers customers & past purchases, flags low stock, drafts supplier reorder messages.
- Rules: free & open-source only. Python 3.11, uv, official `mcp` Python SDK (FastMCP, stdio), SQLite, rapidfuzz, Streamlit. No paid APIs: open-weight models on free tiers only.
- LLMs (all via the `openai` client, OpenAI-compatible endpoints; config in .env, see .env.example):
  - Primary: Groq at OPENAI_BASE_URL=https://api.groq.com/openai/v1, models tried in order from GROQ_MODELS=`qwen/qwen3.8-27b,openai/gpt-oss-20b,openai/gpt-oss-120b`. (MODEL/DEV_MODEL + APP_MODE are only used if GROQ_MODELS is empty.)
  - Fallback (only after every Groq model failed): Gemini API at FALLBACK_BASE_URL, FALLBACK_API_KEY, FALLBACK_MODEL (`gemma-4-31b-it`).
  - Rotation: each Groq model has its own 8k tokens/min bucket. On 429/5xx/timeout (or a 400 tool-call validation error) the turn switches to the next model at once, no waiting, and stays there. The model that last hit a 429 goes to the end of the list for the next turn. Only if every candidate fails: wait Groq's retry-after (max 20s) and retry the first model once.
  - qwen3.8-27b makes several tool calls per round (that's why it's first); gpt-oss makes ONE per round. qwen sometimes calls a mangled tool name and Groq rejects it with a 400, which rotates to gpt-oss.
  - Gotchas: reasoning models. Don't set a tiny max_tokens (gpt-oss returns empty content); send reasoning_effort="low" to gpt-oss only (it made qwen call a made-up tool); strip `<think>`/`<thought>` from replies (Gemma fallback gets max_tokens 2048 because its thoughts are visible).
  - Token budget: each LLM call is ~1.5-2.5k tokens; an order turn is ~5-6 calls (~9-10k tokens), which is why rotation is needed. Keep the prompt, tool descriptions and tool results small.
- Architecture: 4 MCP servers in servers/ (inventory_server.py, billing_server.py, customer_server.py, supplier_server.py), all sharing data/kirana.db via common/db.py. agent/host.py = MCP client + LLM tool loop. agent/prompts.py = SYSTEM_PROMPT. app.py = Streamlit UI.
- Agent host (agent/host.py): `async with KiranaAgent() as a: reply, trace, pending_bill_id = await a.run_turn(messages, context)`; context = {customer: {id, name}, weekday, pending_bill_id}. Tools are exposed as `<server>__<tool>` (servers: inventory, billing, customer_memory, supplier); host.py sends short descriptions (SHORT_DESC) and hides tools the chat doesn't use (HIDDEN_TOOLS).
  - New orders and changes go through the LLM tool loop. The host prefetches get_purchase_history into the context as `memory` (saves a round). One round's tool calls run in order.
  - Confirm turn is deterministic (no LLM): if pending_bill_id is set and the message is a confirm word (haan, ha, ok, okay, theek hai, thik hai, confirm, kar do, done, chalega) with no change words (aur, hata, nahi, numbers...), the host runs confirm_bill -> deduct_stock -> record_purchase -> get_low_stock -> draft_reorder_message (only low products that are in this bill, plus any at stock 0), and builds a Roman Hinglish template reply with an "Owner note: low stock: X (n left). Reorder draft ready for <supplier>." line.
  - pending_bill_id comes from tool results (create/update_draft_bill set it, confirm_bill clears it), never from the LLM. Guard: an order that never made a draft bill gets one "Use the tools" retry.
  - Roman script only: a final LLM reply with Devanagari (U+0900-U+097F) gets one tool-less rewrite request; if it still has Devanagari, fall back to bill_text + "Chalega? Confirm karun?" (or drop the Devanagari lines).
  - trace = [{server, tool, args, result_preview, ms, mode: agent|workflow|prefetch, model}]; agent.last_stats = {provider, model, models_used, llm_calls, mcp_calls, rounds, fallback_used, mode, tokens: {prompt, completion, total}, errors, llm_log}.
- Principle: LLM never computes prices/totals/stock; servers do. Tools return compact JSON dicts. Keep code simple and small.
- Two-phase order: draft bill -> customer confirms -> confirm bill, deduct stock, record purchase, check low stock, draft reorder.
  - Billing does not check stock: the agent reads stock from search_products results (and calls suggest_alternatives if a picked product has stock 0) before create_draft_bill. check_stock exists on the server but is hidden from the LLM (HIDDEN_TOOLS) to save tokens.
  - update_draft_bill takes the full new item list, not a delta. confirm_bill returns `items` [{product_id, qty, price}] to pass straight to deduct_stock and record_purchase.
  - Reorder: deduct_stock returns `low_stock_after` (and get_low_stock lists all); pass those product_ids to draft_reorder_message.
- Supplier server (FastMCP "supplier"): get_supplier_for_products, draft_reorder_message, list_reorder_drafts.
  - draft_reorder_message makes one Hinglish WhatsApp message per supplier (qty = reorder_qty, "pcs", or "kg" for kg units), saves it to reorder_drafts, returns {"drafts": [{draft_id, supplier, phone, message, wa_link}], "not_found", "no_supplier"}. wa_link = https://wa.me/<digits with 91>?text=<urlencoded>. NEVER sends anything.
  - Sign-off comes from optional env SHOP_SIGNATURE (default "Kirana Saathi, Shop #4").
- Decision (2026-12-10): stay on Groq + Gemini, not Ollama, even if a brief says Ollama. README.md (for judges) declares this stack; keep it matching the code.
- Status: all 4 servers built and tested (tests/, 37 passing); smoke_mcp.py passes 4/4. agent/host.py + scripts/cli_demo.py work end-to-end (2/2 runs passed with model rotation; ~10k tokens per demo). app.py (Streamlit) works: one order + confirm tested in the browser. Each UI turn runs in its own asyncio.run, so KiranaAgent.start() reopens MCP sessions and HTTP clients per turn (last_429_model persists on the instance). Walk-in customers share one 'Walk-in' customer row. Memory lines are host-built, never LLM: after a new order the host strips LLM sentences with usual/pichli baar/last time and adds "Aapka pichli baar wala X daal diya." (get_last_purchased product in bill) or "Aapka usual X bhi hai." (prefetched usual_items in bill); walk-ins (customer.walk_in) get no prefetch and no memory line. Host guards: 60s per-turn timeout (TURN_TIMEOUT) with a friendly reply; while a draft is pending, create_draft_bill is redirected to update_draft_bill on it (no orphan bills). tests/test_e2e_demo.py (E2E=1, real LLMs, 4 scripts x3) passed 12/12 on 2026-12-10. Repo: https://github.com/Harish24-S/kirana-store-agent (public); push every change. Host also prepends a substitute line if the LLM swapped an out-of-stock product without naming it.
- UI (app.py, redesigned 2026-12-10): custom CSS (palette picked from st.context.theme, light+dark), header bar, chat (left, scrollable, auto-scrolls) + Customer / Live bill / Stock alerts cards (right), Store tabs below. Bills render as receipt cards from the DB (plain bill_text lines are stripped from the reply); quick replies Haan/Change/Cancel while a draft is pending (Cancel deletes the draft row); turns are queued via session_state so input is disabled while thinking. Sidebar toggle 'Show agent internals' shows trace table/counters/model; off = one '⚙️ N tool calls · M systems updated' line. Walk-in name/phone field creates the customer before the first turn.

## Commands

- Install: `uv sync`
- Seed DB (fresh): `uv run python scripts/seed.py`
- Reset demo (drop & reseed): `uv run python scripts/reset_demo.py`
- Tests (temp DB, direct function calls): `uv run pytest -q`
- Agent demo (resets DB, Rohan orders via the LLM, then confirms via the host workflow; waits 10s between turns): `uv run python scripts/cli_demo.py`
- One-command demo: `./run.sh` (creates .env on first run, then uv sync + reset_demo + streamlit)
- UI: `uv run streamlit run app.py`
- E2E against real LLMs (~5 min, uses quota): `E2E=1 uv run pytest tests/test_e2e_demo.py -v`
- MCP smoke test (real stdio client, one read-only tool per server, doesn't modify the DB): `uv run python scripts/smoke_mcp.py`
- Inspect one server: `uv run mcp dev servers/<name>_server.py`

## Demo data (after reset)

- Suppliers: 1 Gupta Distributors (noodles, biscuit, snacks, tea, soap), 2 Sharma Dairy (milk, eggs, bread), 3 Jain Traders (rice, atta, dal, oil, sugar).
- Out of stock: Amul Taaza Milk 500ml (substitute: Mother Dairy). Low stock: Amul milk, Farm Eggs Tray, Pillsbury Atta, Maggi 70g, After Rohan's demo order, the confirm workflow drafts reorders for Amul (0 left, Sharma Dairy) and Maggi (3 left, Gupta Distributors).
- Customer Rohan Sharma (id 1): Sunday regular; Maggi, milk, biscuits.
- Store dashboard (2026-12-10): app.py uses st.navigation (top nav) with two pages: Counter (counter_page in app.py) and "Store dashboard" (dashboard.py, SQLite only, no LLM; altair charts). Shared helpers/CSS live in ui_common.py (apply_theme, receipt_html, q, inr...). Widget keys cust_sel/internals/walkin_text are re-assigned each run so they survive page switches.
  - Seed adds ~30 days of history (fixed random seed): walk-in bills have customer_id NULL; extra customers Neha Gupta (4), Vikram Singh (5, comes on today's weekday -> "Due today"), Anjali Mehta (6); 9 missed_demand rows for Amul. Rohan/Priya/Abdul history and all planted stock facts are unchanged; no reorder drafts are seeded (test_supplier depends on that).
  - Tables: missed_demand(id, customer_id, product_id, substitute_id, created_at); reorder_drafts.status draft|sent (init_schema adds the column to old DBs). host._log_missed inserts one row per out-of-stock product that suggest_alternatives was called for on a new-order turn (not while a draft is pending).
