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
- Architecture: 4 MCP servers in servers/ (inventory_server.py, billing_server.py, customer_server.py, supplier_server.py), all sharing data/kirana.db via common/db.py. agent/host.py = MCP client + LLM tool loop. agent/prompts.py = SYSTEM_PROMPT. UI: app.py (st.navigation + Counter page), dashboard.py (Store dashboard page), ui_common.py (shared CSS/theme, DB read helpers, receipt card).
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
- Status: all 4 servers built and tested (tests/, 37 passing); smoke_mcp.py passes 4/4. agent/host.py + scripts/cli_demo.py work end-to-end (2/2 runs passed with model rotation; ~10k tokens per demo). app.py (Streamlit) works: one order + confirm tested in the browser. Each UI turn runs in its own asyncio.run, so KiranaAgent.start() reopens MCP sessions and HTTP clients per turn (last_429_model persists on the instance). Live walk-ins share one 'Walk-in' customer row (seeded walk-in history uses customer_id NULL instead). Memory lines are host-built, never LLM: after a new order the host strips LLM sentences with usual/pichli baar/last time and adds "Aapka pichli baar wala X daal diya." (get_last_purchased product in bill) or "Aapka usual X bhi hai." (prefetched usual_items in bill); walk-ins (customer.walk_in) get no prefetch and no memory line. Host guards: 60s per-turn timeout (TURN_TIMEOUT) with a friendly reply; while a draft is pending, create_draft_bill is redirected to update_draft_bill on it (no orphan bills). tests/test_e2e_demo.py (E2E=1, real LLMs, 4 scripts x3) passed 12/12 on 2026-12-10. Repo: https://github.com/Harish24-S/kirana-store-agent (public); push every change. Host also prepends a substitute line if the LLM swapped an out-of-stock product without naming it.
## UI (Streamlit 1.68)

- app.py: `st.navigation([...], position="sidebar")` with Counter (counter_page, served at /) and Store dashboard (dashboard_page). Sidebar = page nav, "Show agent internals" toggle, Demo controls (Reset). One CounterAgent (KiranaAgent subclass that only records running tool names in ui_steps) lives in session_state; each turn runs asyncio.run in a worker thread while the script thread shows st.status steps (the thread must not touch session_state). Widget keys internals / walkin_text are re-assigned each run so they survive page switches.
- Styling: ui_common.apply_theme() injects CSS variables picked from st.context.theme.type (light/dark palettes: cream/white, saffron, green); app.py adds COUNTER_CSS (steps, bill rows, chips; containers styled via .st-key-<key>). Streamlit's main menu, deploy button and footer are hidden. Theme changes apply on the next rerun.
- Counter flow: step bar ① Customer → ② Order → ③ Check bill → ④ Done (from customer_key / pending_bill_id / ss.done) + "⚠️ N alerts" popover. Customer picker is an on-page searchable selectbox (ss.customer_key = id or "walk-in"), collapsing to a chip with "Change". Chat in st.container(height=460), auto-scrolled; bills are NOT shown in chat, only a one-line "🧾 Bill #N ready · ₹X · see right →" (BILL_LINE regex strips bill_text lines). Quick-add chips under the input (usual items + top 6 sellers; walk-ins top sellers only) send "1 <product name>". Errors ("Maaf kijiye…" replies) get a "🔁 Try again" button that resends the last user message.
- Live bill card = single source of truth: −/+/🗑 per row call billing.update_draft_bill DIRECTLY over a one-off MCP stdio session (no LLM) and add a ui_edit chat line whose content is the new bill_text (so the LLM sees the edited bill; consecutive same-role messages are merged in llm_history). Tags: "Substitute for X" (suggest_alternatives in trace), "Last time" (get_last_purchased), "Usual". "✅ Confirm · ₹X" sends "haan" (deterministic host confirm); after confirm the card shows Paid/Confirmed, what got updated, a toast, and "Next customer →" (resets to step ①). Cancel deletes the draft row; switching customer/reset also discard it. Input is disabled while busy (busy flag + queued turn).
- Store dashboard (dashboard.py, SQLite only, no LLM, altair charts): KPI tiles with delta vs yesterday, stock health, running out soon (avg daily sales over 14 days), sales last 14 days, sales by category, top 5 this week, missed demand (value at risk = 1 unit per request), customer insights + "Due today" (pattern weekday = today), supplier drafts grouped by supplier with WhatsApp link + "Mark as sent", Inventory / Recent bills tabs.
- Tables added for the dashboard: missed_demand(id, customer_id, product_id, substitute_id, created_at) and reorder_drafts.status draft|sent (init_schema adds the column to old DBs). host._log_missed writes one missed_demand row per out-of-stock product that suggest_alternatives was called for on a new-order turn (not while a draft is pending); failures never break a turn.
- Browser checks: the Streamlit server from .claude/launch.json ("kirana-app", port 8501). A full order + confirm costs ~10k tokens of Groq quota: do at most one run per change, then reset the DB.

## Commands

- Install: `uv sync`
- Seed DB (fresh): `uv run python scripts/seed.py`
- Reset demo (drop & reseed): `uv run python scripts/reset_demo.py`
- Tests (temp DB, direct function calls): `uv run pytest -q`
- Agent demo (resets DB, Rohan orders via the LLM, then confirms via the host workflow; waits 10s between turns): `uv run python scripts/cli_demo.py`
- One-command demo: `./run.sh` (creates .env on first run, then uv sync + reset_demo + streamlit)
- UI: `uv run streamlit run app.py` (pages: /counter, /dashboard)
- E2E against real LLMs (~5 min, uses quota): `E2E=1 uv run pytest tests/test_e2e_demo.py -v`
- MCP smoke test (real stdio client, one read-only tool per server, doesn't modify the DB): `uv run python scripts/smoke_mcp.py`
- Inspect one server: `uv run mcp dev servers/<name>_server.py`

## Demo data (after reset)

- Suppliers: 1 Gupta Distributors (noodles, biscuit, snacks, tea, soap), 2 Sharma Dairy (milk, eggs, bread), 3 Jain Traders (rice, atta, dal, oil, sugar).
- Out of stock: Amul Taaza Milk 500ml (substitute: Mother Dairy). Low stock: Amul milk, Farm Eggs Tray, Pillsbury Atta, Maggi 70g, After Rohan's demo order, the confirm workflow drafts reorders for Amul (0 left, Sharma Dairy) and Maggi (3 left, Gupta Distributors).
- Customers: 1 Rohan Sharma (Sunday regular; Maggi, milk, biscuits; last biscuit = Good Day Cashew), 2 Priya Iyer (Nandini milk, Marie Gold), 3 Abdul Khan (monthly staples, no pattern), 4 Neha Gupta (most mornings), 5 Vikram Singh (every week on TODAY's weekday, so "Due today" is never empty), 6 Anjali Mehta (snacks/tea).
- History: ~30 days of confirmed bills (fixed random seed, more on weekends; Maggi/milk/bread most frequent), plus a few walk-in bills earlier today (one per hour after 8am, max 6). Rohan/Priya/Abdul have ONLY their planted visits (tests check Rohan has exactly 4). 9 missed_demand rows for Amul. No reorder drafts are seeded (test_supplier checks the exact draft list).
- Never change the planted facts above when touching seed.py; run `uv run pytest -q` after.
