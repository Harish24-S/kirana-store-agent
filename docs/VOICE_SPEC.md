PRODUCT
Kirana Saathi is a voice agent for the counter of a small Indian grocery store. Customers order by talking in Hindi, Hinglish or English. The bill builds on screen as the agent works. The owner can also ask about sales, stock and reorders by voice.

ARCHITECTURE
web/ (React + Vite) <-> server/main.py (FastAPI, serves web/dist and the API) <-> agent/engine.py <-> 4 MCP servers (stdio) <-> SQLite.
voice/brain.py is a Voqalize brain that runs inside the same process as server/main.py. It connects OUT to Voqalize over Cortex. It contains no business logic: it calls the engine and turns the results into speech and screen actions.
One engine, two mouths: the voice brain and the typed API call the same engine method.

HARD RULES
1. Prices, totals and stock come only from MCP tools. The LLM only turns the customer's words into structured JSON. It never writes prices, product ids or replies.
2. One LLM call per turn at most. Pure confirm/cancel turns use none.
3. Every data change goes through an MCP tool call, and every MCP call is recorded in the trace.
4. Any turn can be cancelled halfway and asked again. Every side effect must be safe to repeat.
5. Text can arrive in Roman or Devanagari script. Both must always work.
6. Every reply exists twice: `voice` (what is spoken) and `screen` (Roman Hinglish or English caption). Spoken replies are at most 2 short sentences. Never read out the whole bill.
7. Supplier messages are drafted only, never sent.
8. Free tiers only. Never print, log or commit keys. Never read .env; ask me if a value is missing.
9. Free-tier budget. Groq's free plan allows 100 requests a day and 10 a minute PER MODEL, and the live demo needs them.
   - Env PARSER_MODE: "rules" = no LLM at all, "auto" = normal. Automated tests, Playwright, curl checks and debugging always use rules or a fake parser. Use auto only where a prompt says "real models".
   - agent/llm_budget.py counts requests per model over the last 24 hours in data/llm_usage.json (git-ignored, never cleared by a demo reset). Env LLM_DAILY_CAP, default 90 per model: at the cap, that model is treated as unavailable. scripts/budget.py prints used and left per model.
   - Successful LLM parses are cached in data/parse_cache.json (git-ignored), keyed by the normalised sentence, the product names on the open bill and a prompt version, so repeating a sentence costs nothing.
   - Before any real-model run, print how many requests it will use. Never loop or repeat a real-model run without asking the owner.

SCREEN ACTIONS (brain -> page; names are a fixed contract)
bill_updated {bill|null}
item_focus {product_id, state: found|added|removed|out_of_stock}
item_swapped {from_id, from_name, to_id, to_name}
order_confirmed {bill, stock[], low[], reorders[]}
name_step {state: ask|check|known|full|type|saved|closed, bill_id, name, customer: {id, name}|null} (a new customer's name, after order_confirmed; customer only when saved; bill_id 0 = saved before anything was confirmed)
view_changed {view: counter|store}
menu_opened {category: string|null}
menu_moved {to: down|up|closed}
store_card {kind: sales|low_stock|reorders|due_today|missed|requests, title, rows[]} (the place on the store page she is talking about; the page shows the numbers of GET /api/store)
caption {who: agent|customer, text}
tool_called {server, tool, ms, ok}
too_noisy {} (only in a call: 2 replies cut off by noise or 3 ignored sentences within a minute)
Bill = {bill_id, status, customer_name, total, lines[{product_id, name, qty, unit_price, line_total, tag: null|usual|last_time|substitute, note}]}
Each action must be safe to apply twice.

PAGE EVENTS (page -> brain)
qty_set {bill_id, product_id, qty} (a product that is not on the bill is added; bill_id 0 = the open bill or a new one), item_removed {bill_id, product_id}, bill_cancelled {bill_id}
name_set {bill_id, name} (Save), name_known {bill_id, yes} (the answer to "Aap wahi hain?"), name_skipped {bill_id} (No thanks)
view_opened {view: counter|store} (the buttons at the top; an order said on the store page then brings the counter back)
typed {text} (only in a call, right before sendText with the same text: a typed sentence is never taken for chatter, and a typed "haan" may confirm)
Confirm is NOT an event. The Confirm button sends the text "haan, confirm kar do" as a user turn, because a brain may only speak in reply to a turn.

A NEW CUSTOMER'S NAME
Asked once, after the order is confirmed, never before it and never with a phone number. A name is never a product. Said before or during the order it is kept, and checked after confirming. Names that speech heard are checked ("Suresh ji, sahi hai?"); wrong twice = type it. A known name: "Aap wahi hain?". Saved with customer_memory.create_customer and assign_bill, both safe to repeat. Env NEW_CUSTOMERS: shared | private (docs/DEPLOY.md).

DEMO THAT MUST NEVER BREAK
Customer Rohan Sharma says: "Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha" -> Maggi x2, Amul is out of stock so Mother Dairy x1 (shown and spoken as a swap), Good Day Cashew x1 tagged last_time, total Rs 85. Then "haan, kar do" -> confirmed, Maggi stock 3, purchase saved, reorder drafts for Gupta Distributors and Sharma Dairy.
