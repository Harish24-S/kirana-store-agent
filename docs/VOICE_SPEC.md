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

SCREEN ACTIONS (brain -> page; names are a fixed contract)
bill_updated {bill|null}
item_focus {product_id, state: found|added|removed|out_of_stock}
item_swapped {from_id, from_name, to_id, to_name}
order_confirmed {bill, stock[], low[], reorders[]}
view_changed {view: counter|store}
store_card {kind, title, rows[]}
caption {who: agent|customer, text}
tool_called {server, tool, ms, ok}
Bill = {bill_id, status, customer_name, total, lines[{product_id, name, qty, unit_price, line_total, tag: null|usual|last_time|substitute, note}]}
Each action must be safe to apply twice.

PAGE EVENTS (page -> brain)
qty_set {bill_id, product_id, qty}, item_removed {bill_id, product_id}, bill_cancelled {bill_id}
Confirm is NOT an event. The Confirm button sends the text "haan, confirm kar do" as a user turn, because a brain may only speak in reply to a turn.

DEMO THAT MUST NEVER BREAK
Customer Rohan Sharma says: "Bhaiya, 2 Maggi, ek doodh, aur woh wala biscuit jo pichli baar liya tha" -> Maggi x2, Amul is out of stock so Mother Dairy x1 (shown and spoken as a swap), Good Day Cashew x1 tagged last_time, total Rs 85. Then "haan, kar do" -> confirmed, Maggi stock 3, purchase saved, reorder drafts for Gupta Distributors and Sharma Dairy.
