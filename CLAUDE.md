# Kirana Saathi

Voice agent for the counter of a small Indian grocery store, built for a Voqalize hackathon. Customers order by talking in Hindi, Hinglish or English and the bill builds on screen; the owner can ask about sales, stock and reorders by voice. The counter page in `web/` works by voice and by typing. The older Streamlit app is in `legacy/`.

**Read docs/VOICE_SPEC.md before any change.** It has the architecture, hard rules, screen actions and the demo that must never break.

## Folders

- `servers/`: 4 MCP servers over stdio (inventory, billing, customer_memory, supplier). All prices, totals and stock come from here.
- `common/`: `report.py` (every number about the shop; the MCP tools and `GET /api/store` call the same functions), `db.py` (SQLite connection, schema, `run_effect` = once per bill), `text.py` (Roman + Devanagari normalising, typo matching)
- `agent/`, new turn engine: `engine.py` (`StoreEngine`, `CounterSession`, `handle()` yields Say/Show), `parser.py` (words -> JSON: rules, one LLM call, rules again), `phrases.py` (every reply, spoken and on screen), `listening.py` (is a sentence in a call meant for her), `names.py` (a customer's own name in a sentence; rules only), `shop_words.py` (general words per category, groceries we do not keep, needs; words only), `llm_budget.py` (requests per model per 24 h)
- `voice/`: `brain.py` (the Voqalize brain: engine events -> speech and screen actions, one `KiranaBrain` per call), `run_local.py` (connects it from this computer)
- `agent/`, only for the Streamlit app: `host.py` (LLM tool loop), `prompts.py`. Both use `mcp_client.py` (starts the servers, passes DB_PATH and TZ)
- `server/main.py`: FastAPI, one process for the page (`web/dist`), the API and the voice brain.
- `web/`: the page (Vite, React, TypeScript, plain CSS, one CSS file per component). `src/state/`: `reducer.ts` (every screen action), `useShop.ts` (requests, one queue), `types.ts` (the API); `words.ts` (all page text), `goods.ts` (how each product looks on the shelf), `theme.css` (colours, sizes). `src/voice/`: `call.ts` (what a call is doing; no browser in it), `client.ts` (the only file that knows the two voice packages and the avatar; its own chunk), `useVoice.ts` (the hook), `settings.ts`, `sounds.ts`, `level.ts`. `e2e/`: `recorded.json` (real server answers), `shots.spec.ts` (every screen in 3 sizes), `flow.spec.ts` (typing), `voice.spec.ts` (a call; `voice.ts` replaces the client chunk with a stub)
- `legacy/`: the Streamlit UI (`app.py`, `dashboard.py`, `ui_common.py`). Its packages are in the `legacy` dependency group, and the server must not import them
- `scripts/`: seed, reset, CLI demo, smoke test, `budget.py`, `parser_eval.py`. `tests/`: pytest; `test_bug_*.py`: a to f are the six bugs fixed before the voice work, g (chatter), h (eggs), i (spelling by sound) and j (a doubled "do") came from live calls; `test_ask.py`: questions about a product and offers; `test_smart.py`: regulars, second substitutes, small talk; `test_mishear.py`: names with one wrong sound (`-s` prints the counts); `test_this.py`: "yeh", "isko" after a tap; `test_what_we_have.py`: brands we do not have, "what do you have", needs, things we do not sell; `test_background.py`: chatter in the shop, and when a spoken "haan" confirms; `test_new_customer.py`: names, saving, the second visit, private and shared; `test_report.py`: the shop's numbers against the rules of legacy/dashboard.py; `test_store.py`: the owner's questions, lost sales, the store endpoint
- `docs/DEPLOY.md`: settings for a public link
- `docs/archive/CLAUDE_streamlit.md`: details of the Streamlit app and LLM rotation (written when it was in the root folder)

## Commands

- Install: `uv sync` (Python 3.12)
- Web server: `make dev` (reload, plus Vite on its own port), `make run` (build the page, then serve on PORT, default 8000)
- Tests (temp DB, no LLM): `uv run pytest -q` or `make test` (about 7 min side by side; 5 files at a time is enough for 8 cores)
- Page: `npm --prefix web test` (reducer and call), `npm --prefix web run build` (also checks types), `npm --prefix web run shots` (Playwright with recorded answers, about 1 min, pictures in `web/e2e/shots/`, not in git; it serves `web/dist`, so build first)
- MCP smoke test (read-only): `uv run python scripts/smoke_mcp.py`
- Reset the demo DB: `make reset`. While the server runs, only `POST /api/reset` with `X-Demo-Key` (bill ids start again, and the server holds open bills)
- LLM requests used and left (makes none): `uv run python scripts/budget.py`
- Parser check with real models (20 requests, 2.5 min; ask first, `--dry-run` is free): `uv run python scripts/parser_eval.py`
- Voice agent for the Voqalize Playground (real parser, uses quota): `uv run python voice/run_local.py`
- Streamlit UI: `uv run --group legacy streamlit run legacy/app.py`
- CLI demo (real LLM, about 10k tokens, resets the DB): `uv run python scripts/cli_demo.py`
- E2E (real LLMs, about 5 min, uses quota): `E2E=1 uv run pytest tests/test_e2e_demo.py -v`

## Demo data (after reset)

- Suppliers: 1 Gupta Distributors (noodles, biscuit, snacks, tea, soap), 2 Sharma Dairy (milk, eggs, bread), 3 Jain Traders (rice, atta, dal, oil, sugar).
- Out of stock: Amul Taaza Milk 500ml (substitute: Mother Dairy). Low stock: Amul milk, Farm Eggs Tray, Pillsbury Atta, Maggi 70g (5 left).
- After Rohan's demo order, reorders are drafted for Amul (0 left, Sharma Dairy) and Maggi (3 left, Gupta Distributors).
- Customers: 1 Rohan Sharma (Sunday regular; Maggi, milk, biscuits; last biscuit = Good Day Cashew), 2 Priya Iyer (Nandini milk, Marie Gold), 3 Abdul Khan (monthly staples, no pattern), 4 Neha Gupta (most mornings), 5 Vikram Singh (every week on TODAY's weekday), 6 Anjali Mehta (snacks/tea).
- History: about 30 days of confirmed bills (fixed random seed) plus a few walk-in bills earlier today. Rohan, Priya and Abdul have ONLY their planted visits (Rohan exactly 4). 9 missed_demand rows for Amul. No reorder drafts are seeded. 20 `requested_items` rows from the last 7 days (Colgate 7, shampoo 4, namak 3, pepsi 2, four others 1).
- Never change these facts when touching seed.py. Every new product needs a `HINDI` entry (aliases_hi, spoken_hi, call_name; call_name is the short name in lists, "Good Day").

## Engine decisions

- Parser output has one field more than the spec prompt asked for: `unit` (kg, g, l, ml, dozen). The engine turns measures into whole packs, always rounding up, and says so when the customer gets more than asked. Without it "5 kilo atta" would bill five 5 kg bags.
- Chatter (nahi, ruko, arey, suno, wait, "kitna hua"...) is never an item. The rules strip it (`CHATTER`) and cut the sentence at verbs and at "nahi" (`_clauses`); the engine drops chatter-only items from any parser (`without_chatter`). A new chatter word goes in `CHATTER`, and must not be a product word (a test checks).
- "maggi nahi, bread" removes Maggi. "nahi nahi teen maggi" corrects (set to 3); with "aur", "more" or "bhi" it adds.
- Products named "(N pcs)": a plain number means pieces ("teen ande" = 1 pack). "packet", "tray", "make it two", history and the + button count packs (unit `pack`, set only by the engine, which looks for "packet" in the sentence).
- `qty` 0 on a removal = the whole line. Empty `say` = the last item ("haan, do kar do"). "maggi do" = give Maggi (1); "maggi do kar do" = make it two.
- Questions about one or two products ("maggi hai kya", "how much is the bread") are intent `ask`, found by `ask_items` in `quick_parse` without an LLM. They get price and stock and never change the bill. Anything else in the sentence (an amount, "de do", "pichli baar", a word in `NOT_ASKING`) makes it not a question. "do you have" (`DO_YOU`) is never the number 2.
- The answer is an offer (`CounterSession.offer`), except for a product already on the open bill: that gets its price and the bill total, so "haan" confirms. `offer_answer` reads the next sentence before the parser: "haan", "ok" or "de do" adds 1, "do de do" adds 2 (packs), "nahi chahiye" turns down only the offer. It never confirms the bill, also when "haan" is said again because its reply was cut off. "confirm", "pakka", "cancel" and "sab" still mean the bill, so the page's Confirm button works. Any other sentence or a tap ends the offer; "kya?" and a silence repeat the question, so they keep it.
- `_special` in `parser.py` reads, without an LLM and in both scripts: `done` (bas, ho gaya), `repeat`, `wait`, `discount`, `pay`, `recall` (pichli baar kya liya tha), `browse` (biscuit dikhao), `another` (koi aur doodh), `insist` (amul hi), `replace` (yeh nahi, nandini de do), and the usual without a name. Models may not return these intents (`MODEL_INTENTS`). `quick_parse` and `rule_parse` are the only ways in.
- `done` never confirms. "haan bas" does, because of the "haan"; "haan bas itna hi" and "bas kar do" ask once more.
- An entry of `CounterSession.offer` can have `qty` (the usual quantity; a number the customer says wins), `swap_for`, `replaces`, `keep` or `choose`; the comment at the field explains them. `question` is her open question, `last_say` her last reply, `refused` the products turned down for this bill.
- Misheard names: if nothing matches, `search_products` returns `near`, and she asks "Maggi chahiye?" (`did_you_mean`, an offer with the quantity she heard). Never added without a yes. Near = `fuzz.ratio` of 80 or more against the Hindi names, or exactly one similar sound wrong in a name (`one_slip`, pairs in `SIMILAR`). The second rule is needed because no limit works alone: नैगी/मैगी is 75, but नमक/नमकीन is 75 and हल्दी/हल्दीराम 77, and those must be refused. Only Devanagari is compared; Roman spellings already had typo matching.
- "गुड़" (jaggery) is not Good Day: `norm` drops the dot, so "good" and "गुड" alone are `NOT_A_NAME` in the inventory server.
- "yeh", "isko", "iska", "yeh wala" are `THIS_ONE` in the parser and become an item with `ref` `this` and an empty `say`. `CounterSession.this` is the product touched or mentioned last, also if it is not on the bill (`last_product` is only for "make it two"). "yeh do de do" sets 2, "yeh do aur de do" adds 2, "yeh de do" adds 1 only if it is not on the bill. Sentences with these words never go to a model.
- Weekly pattern: `weekly` from `get_purchase_history` (at least 3 visits on one weekday). Greeted with it: Rohan (Maggi x2), Vikram (eggs), Neha (Mother Dairy, only while the seed gives her 3 on one weekday). `engine.greeting()` is async, because it checks the stock, and it sets the offer.
- "Wahi de doon?" offers only what is not on the bill yet, so nothing is added twice. A visit is a day: two bills on one day are one.
- `another` replaces at once if the line is a substitute or the customer says "de do". A question ("koi aur doodh hai?"), or a line that is not a substitute, is offered first.
- "yeh nahi, X de do": "yeh" is the last item, but if that is another kind of product and the bill has one of X's kind, that one is replaced (after the demo order the last item is the biscuit, and Nandini must replace the milk).
- After "X nahi chahiye" the next substitute is offered only if X itself was named and was a substitute. "doodh nahi chahiye" only removes.
- "X is not sold here" is never said for everyday words (`ORDINARY`). A new one goes there, or in the list it belongs to; a test checks that no product name is lost ("meri gold" is an alias of Marie Gold, so "meri" is not in `NOISE`).
- A brand we do not have is never swapped silently. `_read` splits an item's words into the general word ("biscuit", `KINDS`), the words that name something, and small words (`DESCRIBING`: accha, sasta, chhota...). A new adjective or "ke liye" word goes in `DESCRIBING`, or she says "Accha nahi hai". The reply has 3 short sentences on screen, as the owner wrote it, and 2 when spoken ("..., par ... hain").
- `search_products` returns `unknown`: query words that the best match does not have. "mother dairy ghee" found its milk before. It no longer compares half Roman, half Hindi text by sound: that is how "monaco बिस्किट" became Parle-G.
- A whole name with one similar sound wrong ("रेड रेबल चाय") has no `unknown` words: it is our product, not another brand. `test_mishear.py` keeps at least 118 of 144 such names right. "ब्लेड" is a razor blade, no longer bread.
- The general word at the end decides: "surf excel sabun" is about soap, "amul butter" about butter. "amul biscuit" and "atta noodles" (words we know from elsewhere) are named whole.
- An offer entry with `choose` is answered by `choice()` before the parser: a name, "pehla", "doosra", "aakhri". A tap with quantity 1 gives the quantity first asked for. With `kind` it stands for a whole category: a name is then an ordinary order, and "haan" gets "Kaun sa saamaan?" instead of confirming.
- Things we do not sell (`ABSENT` in `shop_words.py`): `grocery` is saved with `note_request` under one spelling, `never` (iPhone) and `private` (medicine, tobacco, alcohol) are not. A word in no list gets "hamare yahan nahi milta" and is not saved. `CounterSession.noted` keeps it to once per session; "note kar liya" is said only if the tool succeeded. `noes` counts replies in a row that were only a no; the second one is the list, then it starts again.
- "namkeen de do" still adds one (Lay's); only "kuch namkeen" is a need. "meetha" and "nashta" are needs without "kuch" too.
- These sentences never go to a model, also with PARSER_MODE=auto (`_nothing_to_ask_a_model`). A longer order with such an item in it does, as before.
- A bare "nahi" never cancels: the bill stays open and the agent asks what to change.
- A turn cut off while parsing is cancelled; after that it finishes in the background. The same sentence again (or a longer one that starts with it) starts from the bill as it was before.
- Confirm re-checks stock first. If another customer bought it meanwhile, the bill is corrected and the customer is asked again.
- A cancelled draft stays in `bills` with no items, so its id is never reused.

## The owner's questions

- Topics (`store_topic`): sales, low_stock, reorders, due_today, missed, requests. `_store_topic` in the parser finds them by rules, before any model, but not with an amount, "de do" or a product word.
- A turn yields `view_changed{store}`, one `store_card` and one Say. The rows of the card are not shown: the page marks the section and reads `GET /api/store` again.
- A plain "haan" after such an answer never confirms the bill: she asks for the confirmation again and the counter comes back (`aside`).
- `CounterSession.view` is the view the page has open. The page tells it with `view_opened`. If it is the store, an order brings the counter back, and a call greets with "dukaan ke baare mein poochiye".
- Missed demand: one row per product and `order_ref` (unique index), written when she finds it out of stock. A question ("amul doodh hai?") counts too. The substitute is filled in when the order is confirmed. Missed demand and requests cover 7 days with today.
- Supplier phones stay out here too: `wa_link` has no number.

## New customers' names

- `_read_name` in the engine reads every sentence before the offer and the parser. `names.told` finds "mera naam X hai", "main X" anywhere in a sentence; the rest of it ("do maggi de do") goes on as an order. `names.alone` takes a bare "Suresh" only while she is asking. `_thing()` says if a word is something to buy: "main maggi loonga" has no name, "mera naam Chini Lal hai" has. New words that are never a name go in `NOT_NAMES`; common names with their Hindi spelling in `COMMON`.
- `CounterSession.naming` is her open question about the name, `name` a name that is not saved yet, `unsaved` the walk-in's bills that go to the customer on Save, `asked_name` the bill after which she asked (once per session).
- A silence never repeats "Naam bata dijiye". After "Aur kuch chahiye?" the question is `quiet`: "haan" is the answer to that, but a name is still a name.
- A name she heard is checked; a name typed in the field and saved is not. In both cases a known name is asked about first. `not_them` keeps the ones they said no to.
- In the session of a named customer, another name gets "Ji X ji" and changes nothing.
- The "last order again" greeting is only for customers added at the counter (`added_here`) with one visit. Abdul also has one visit, and keeps his old greeting.
- `added_at` and `added_by` are NULL for the seeded customers. `added_by` is a hash of the browser's token (header `X-Device`, `web/src/device.ts`); it is always stored, and used only with NEW_CUSTOMERS=private. An unknown value means private.
- After a reset, a session of a customer who was added at the counter becomes a walk-in, because the id may be given again.
- Page: `state.naming` is shown by `NameField` only under the bill it belongs to. The first screen has 7 cards in a row; with more, 5 people, "New customer" and "All customers". On a phone the reorder links wait until the name is answered.

## Server decisions

- Typing = voice: `/api/turn` returns the customer caption, the engine's Shows and the agent caption, in the order a call sends them (a test compares both). `/api/session` also returns the greeting.
- Typing calls the engine with `copy=True`: it gets its Shows even while a call, or one that was cut off, still has `on_show`.
- Sessions live in the engine (`find_session`): 30 min after the last use they expire, max 200, unused for longest goes first.
- `engine.reset()` waits for running turns, holds new ones, reseeds, and clears every open bill. Whatever else uses the DB goes inside `engine.working()`, never nested.
- Prices, stock and customers for the page come from the MCP tools `list_catalog` and `list_customers` (no phones or notes; hidden from the Streamlit LLM). `order_confirmed` has no supplier phone either: `wa_link` is `https://wa.me/?text=...`, and the owner picks the contact. Only the Streamlit dashboard still links to the number.
- Voice status is read from the SDK's own log lines, because `serve()` does not tell. A test runs the real `serve()` against a local WebSocket server, so an SDK update that changes them fails it.
- `/api/voice/start`: voice not connected = `voice_off`. Voqalize documents no error code for the one-call limit, so `refusal()` guesses `busy` from 429, the words, or any 402/403/409 while a call is open here. Not seen live yet.
- loguru runs with `diagnose=False`, or tracebacks would print the key.
- Run one process only. `BEHIND_PROXY` = number of proxies; the address is taken from the end of X-Forwarded-For.
- Errors: `{error, message}`, all in `MESSAGES`. Env: HOST, PORT, DEMO_KEY, RESET_ON_START, BEHIND_PROXY, NEW_CUSTOMERS.

## Page design (second look, 2027-01-02: the owner found the first one childish)

- Look: a deep green-black stage she talks on, silk in spice colours, white rounded sheets on a pale grey page, drawn packs with light and shadow. Colours and sizes are the variables in `theme.css`; use nothing else. Haldi (turmeric) = the microphone and "this just changed". Leaf green = confirm and done. Chilli red = out of stock and errors. Goods have their own colours (`--goods-*`).
- Instrument Sans for English and numbers, Anek Devanagari for Hindi, joined as one family "Saathi" by `unicode-range` in `fonts.css` (the rupee sign is in the latin-ext file). Weights 450 to 600. Smallest text 15 px: judges read it from a projector.
- `Silk` is the voice picture, a canvas of 64 threads. It reads `src/voice/level.ts` on every frame (`level.customer` while listening, `level.agent` while speaking, 0 to 1), keeps to the room above the words, and turns green with one shake when the order is confirmed. Half the frames while nobody talks, one still picture with reduced motion. It starts 60 ms after the screen, and shelf tiles out of sight are not drawn (`content-visibility`): without these the first tap answered 15 ms later, and a test allows 100 ms. Never put these levels in React state.
- `state.mic` (`off`, `ready`, `connecting`, `listening`, `thinking`, `speaking`, `muted`) is set with `{page: "mic", mic}`, only by `Call.show()`. `Composer` shows all seven. A typed turn that waits shows as `thinking`.
- Every tile on the shelf can be tapped: `add()` sends `qty_set` with `bill_id` 0. What she fetches moves to the front of the shelf (`shelfOrder`), then the customer's usual things.
- At quantity 1 the minus becomes a bin. After confirming, the panel turns green, the silk shakes once, and `Happened` replaces the shelf with stock and the WhatsApp messages.
- Phone: what was said, the bill, the shelf, and the microphone under the thumb. The shelf leaves when there is a bill, and the silk too up to 740 px high. A long bill scrolls inside the paper.
- `Pack.tsx` draws every product from flat shapes; the light comes from the shared gradients in `PackPaint` (once on the page, in `App`). Names on packs are plain letters, never a logo, and hidden where they are too small to read. The tile's button covers the tile with `::after`, so neither it nor anything between them may be positioned or transformed.
- `Mark.tsx` and `public/icon.svg` are the same drawing (क).
- Avoid: purple, glass blur, emoji as icons, glowing orbs, ALL-CAPS labels, a third font.

## Page decisions

- Every screen action gets the id `turn:index`; the same id again returns the same state object. The customer's own line is shown at once as `turn:0`, the id of the server's echo. Actions from a call get `call:n`. While an HTTP request is open, the call's `tool_called` is dropped, because the HTTP answer brings it too.
- Turns and taps go through one queue. Quick taps on + add up before they are sent. After a tap the agent's last reply shows an old total, so the page says the new one itself.
- The language switch sets the language the session starts in. With a bill open it changes only the page's words, because the engine follows what the customer types.
- A new product should get an entry in `goods.ts`; without one it gets a plain pack.
- DEMO_KEY is asked for once and kept in memory only. Never build it into the page.
- Key M shows the MCP strip, but not while typing (Esc first).
- After a server answer changes shape, record `e2e/recorded.json` again (PARSER_MODE=rules, temp DB).

## Store page

- Without a customer the page needs no session until somebody asks something: `forOwner()` in `useShop.ts` opens one for customer 0 and drops its greeting. Going to Counter without an order throws it away; an order said there makes it the new customer's.
- `state.asked` is the last `store_card` with its id: the same question again marks the section again. `state.since` is the caption from which the talk panel shows the conversation there.
- New numbers: when the page opens, after each answer, confirmed order and "Mark as sent", and every minute.
- All rules in `StorePage.css` and `StoreBooks.css` start with `.numbers` or `.store`, because the CSS of every component is global: `.rows` is the bill's.
- `Bars.tsx` is the chart: no numbers on the bars except today's, the rest in the tip (pointer, arrow keys) and a hidden table.
- The texts of "How is this calculated?" are `HOW` in `words.ts`. Change them together with `common/report.py`.

## The menu

- `state.menu` (`{category}` or null) opens the whole shop in `Shelf` (`Menu.css`): at once for "New customer", by the "Poora saamaan dekhein" button for the others, and by voice with the screen action `menu_opened` ("menu dikhao", "kya kya milta hai" = everything, "biscuit dikhao" = one category). It closes with X, a confirmed order or the next customer. On a phone it takes the place of the bill.
- Without hands: `menu_moved` ("neeche dikhao", "upar dikhao", "menu band karo"). `CounterSession.menu` is what she knows about it; while it is open she also takes "neeche jao" as said to her.
- `Pointer.tsx` is her cursor. It follows the screen actions only (items fetched, the walk through the menu, the total, the number on the store page), takes no clicks, and leaves when the customer talks, scrolls or touches the page. Not shown with reduced motion. Voqalize's own way to do this is `@voqalize/stage`, which times moves to her words; not used yet.

## Call in the page

- `useShop` hands everything typed and tapped to `link.current.take()`. True = the call takes it, false = HTTP as without a call. While the call connects it waits up to 5 s, then goes to HTTP.
- `typed {text}` is sent before `sendText`: the brain cannot tell typing from speech, and would ignore a typed sentence it takes for chatter. The page shows the customer's line at once and drops the brain's copy of it.
- `RemoteAudioLevel` never comes from this transport (only Daily's sends it), so `client.ts` measures her voice on the audio track. `LocalAudioLevel` goes on while muted, so `Call` sets the level to 0 itself.
- `onCallHealthChanged` does not know before a call that the microphone is blocked; `navigator.permissions` does.
- Voqalize sends no words while the customer still talks: `UserTranscript` came only once per sentence, about 0.4 s after its end (4 test calls). Unfinished ones are handled if they ever come.
- The microphone is asked for in the same tap, while `/api/session` is under way. A call that ends by itself: `BotDisconnected` before `Disconnected` = she hung up; `Disconnected` alone = the line was lost, one new call with the same session, then typing.
- `busy` is tried again every 10 s with nothing on the page changing. A refused start does not count for the limit (20 calls in 10 min per address).
- Language switch in a call = a new call with `lang` and the same session; measured 0.9 s.
- `too_noisy` (`_count_noise`): 2 replies cut off by noise or 3 ignored sentences within 60 s. "Use the button" is for this customer; "Hold to talk" in the gear menu is kept in localStorage.
- To try a call without a person: Chromium with `getUserMedia` replaced by a Web Audio stream that plays `say -v Lekha` recordings. Chrome's own fake microphone hangs here in headless mode. The laptop's speaker, echo and noise are not in such a test.

## Her face (`Face.tsx`, `@voqalize/avatar` 0.9.5, pinned exactly)

- Nothing to turn on at Voqalize and no extra credits (pricing page: "the character's face" is in every plan; only custom characters cost). Character `ananya`, the one whose `suggestedVoices` has `aurivox-1/ananya`.
- `preloadAvatar` on the first screen of the counter, `createAvatar` once she has begun to speak (`met` in `useVoice.ts`; 1.5 s into a call without a greeting), `destroy` when the call ends. Never mount it while the call connects: that blocks the page for 0.4 s and made her first word about 0.6 s later (1.70 s against 1.09 s, 4 calls each).
- The package does not tell whether there is a face. Without WebGL 2 it shows a grey tile "Avatar isn't supported on this device". So `Face` looks at what it puts in the element: one visible canvas, alone, is a face, and only then the panel gets `with-face`. Check this again with every new version (`e2e` uses a stub).
- Width: `min(260px, 40% - 32px)`, so her words always keep 60%. Counter only: the store's panel is 350 to 420 px wide. Not at 900 px and below, where nothing is fetched for it either.
- The silk is behind her. The line on top of the composer is the counter she stands behind; without it she looks cut off.
- `globalThis.__avatarDraws = []` before the page loads makes the runtime write down the time of each drawn frame.
- A public page with a Content-Security-Policy would need `'wasm-unsafe-eval'` and `https://cdn.voqalize.com` (script, connect, img). We send none.

## Voice decisions

- A brain may speak only in `greet`, `on_user_message` and `on_user_idle`. Taps (`on_rtvi`) are silent: what the engine would say becomes a caption.
- `CounterSession.on_show` is set to the brain during a call: every Show goes straight to the page, even after an interruption, and `handle()` yields only Say. It is unset when the call ends, so typing gets its Shows back.
- `engine.sessions` holds sessions by id. `session.init`: `session_id` (attach, the open bill survives), `customer_id` (missing = Rohan, unknown = walk-in), `lang`.
- A reply counts as heard only if its audio played to the end: `on_finalize` corrects the engine's `heard` after an interruption.
- Reply language comes from the parser, never from `msg.language`. Voice switches after 2 turns in a row (`switch_after`), typing after 1.
- The voice (Ananya, env `VOICE_ID`) is a woman: feminine forms in `phrases.py` (a test checks). didi and behenji are filler words like bhaiya.
- After 6 minutes the next sentence is still carried out (it may be the "haan"), then a goodbye ends the call.
- Silence: after 8 s `engine.reminder()` repeats her open question, then she is quiet, and after 60 s she says goodbye and ends the call. The brain measures this with its own clock, not `idle.level`, and sets the idle timer to the time that is left.
- A reply that is cut off sets the idle time to 4 s, so if it was only noise she asks again (at most twice in one silence). The next sentence sets it back to 8 s.
- Patience is 5 while the customer lists items and 3 after a question to confirm (`ASKS_TO_CONFIRM`); env `STT_PATIENCE` fixes it. Env `VOICE_ACK` (default off) is Voqalize's own acknowledgement. With it on, Voqalize would also acknowledge chatter.
- Chatter: before anything is shown, the brain asks `engine.meant_for_her` (`listening.judge`, then the product search). Not for her = no caption, no speech, no change, and the silence starts again. In doubt she answers. New chatter that gets an answer: add its verb or person to `DOING`. Typing never goes through this.
- "ruko" and "ek minute" are ignored in a call, but if they cut her off she says only "Ji, boliye" and waits; typed they always get that. "kuch aur" is answered.
- If chatter cut her off, she repeats her question at once; if it came before her first word, she carries out the customer's sentence again (`lost`). Two ignored sentences in a row without a bill: "Bataiye, kya chahiye?" once, which also ends the offer.
- A plain "haan" or "theek hai" confirms only within 8 s (`YES_SECONDS`) after her confirm question was heard to the end (`may_confirm_at`, set in `on_finalize`). Otherwise she asks again. "confirm" and "pakka" always confirm (`says_confirm`). "Heard" means the price was heard: a "haan" spoken over the last words of the question counts.
- The late line (after 6 s) is spoken by the brain itself. Voqalize's own (`Config.late`) is off: it fires on every turn without speech, so also on ignored ones, and it cannot be stopped for one turn.
- A turn that crashes is as silent as an ignored one: a test for silence must also check the log (`no_hidden_errors`).
- `_tune` sends these in the background. Never await `configure` in `on_finalize`: the answer waits behind it.
- Script the recogniser sends (`audira-multi`, four short live calls): mostly Devanagari, but brand names are spelled differently each time: मैगी, ਮੈਗੀ (Gurmukhi, read by `norm`), महगी, मॅगी, "Team Maggie." (team = teen). `norm` reads other Indian scripts and Marathi signs as Hindi; when no spelling matches, the parser (`_known`) and `search_products` match by sound (`common/text.py`: `sound` for Roman, `sound_hi` for Devanagari), and the engine searches again with the exact words heard. Voqalize has no word list or hint setting. In Devanagari: no commas, number words instead of digits, and English loanwords in Devanagari too ("दीदी दो मैगी एक दूध और वो वाला बिस्किट जो पिछली बार लिया था", "हाँ कर दो"). So live parsing must not rely on commas or digits. English sentences are not tried live yet. The call record does not show the language tag.
- Env `STT_MODEL`: `audira-multi` (default, Hindi and English) or `audira` (only the language the call is in). The call starts in Hindi unless `session.init` says `lang: en`, so with `audira` an English sentence is heard by a Hindi recogniser.
- Brain tests use Voqalize's text driver: `uv run pytest -q tests/test_brain.py` (no network, no LLM).

## Working rules

- Push every change to https://github.com/Harish24-S/kirana-store-agent (public). Keep README.md matching the code.
- LLMs: Groq + Gemini free tiers, not Ollama.

## Status (update at the end of every session)

- 2027-01-01: spec written, moved to Python 3.12, six bugs fixed (Devanagari, wrong matches, half-finished confirms, stock limit, server settings, SQLite locking), each with its own test file.
- 2027-01-02: turn engine, parser, phrases and the free-tier budget built and tested. Live check with gpt-oss-20b: 16/20 at first; after a prompt fix 3 of the 4 misses passed (the other 16 were not rerun with the new prompt), and a code check now covers the last one. Median about 0.6 s and 610 tokens per call. 24 requests used.
- 2027-01-02: voice brain built and tested with the text driver. First live call (PARSER_MODE=rules): demo order and confirm right, no errors. From end of speech to first audio 1.27 s and 1.10 s, of which about 0.94 s and 0.74 s is Voqalize deciding the customer has finished, and 0.16 s and 0.22 s is us including the network.
- 2027-01-02: second live call (talking over her): nothing was billed, because of Gurmukhi letters, "Team Maggie." and chatter read as an item. Fixed the letters and the chatter, and eggs are now counted in pieces. Tested with the rules parser and fake models only.
- 2027-01-02: two more live calls: chatter and Gurmukhi letters worked, but महगी and मॅगी were refused. Added matching by sound.
- 2027-01-02: owner's hearing patch applied: sound matching in any Indian script, and `STT_MODEL`. The owner runs `audira`.
- 2027-01-02: fifth live call (`audira`, PARSER_MODE=rules): `audira`, chatter and eggs in pieces all worked, with matching by sound switched on, and the order was confirmed. Every word came in its normal spelling, so the sound fallback itself was not needed; only tests have used it. "हाँ कर दो" was heard as "हाँ कर दो दो" and made the milk 2; it now confirms (`quick_parse`).
- 2027-01-02: product questions and offers added, supplier phones taken out of `order_confirmed`. Tested with rules and fake parsers only, no live call.
- Not tried live yet: product questions, English, silence (idle), noise, patience, the offer in the greeting, PARSER_MODE=auto.
- 2027-01-02: web server built and tested. Curl run with the real model: demo order 579 ms (538 of it gpt-oss-20b), confirm 25 ms, voice connected. 25 requests used. Not tried: a call started through `/api/voice/start`, and what Voqalize answers when a call is already on.
- 2027-01-02: counter page built, working by typing. Tests: 749 Python, 26 reducer, 55 in the browser. Run the browser tests alone: next to pytest they time out (every Python test starts four servers). One demo order typed in the browser against the real server and confirmed (bill 254, ₹85); its sentence came from the parse cache, so no model request was used. Not tried: a new sentence with a real model from the page, a real phone, the reset dialog against the real server.
- 2027-01-02: page redesigned (owner's patch): brinjal and marigold, tappable shelf, garland that moves with the voice. Only the look and `qty_set` changed; the reducer and the requests are the same. Tests: 750 Python, 26 reducer, 57 in the browser. Order, shelf tap, bin and confirm tried on the real server (PARSER_MODE=rules) at 1440x900 and 1280x720, and the order on 390x844.
- 2027-01-02: smarter and calmer conversation: regulars, second substitutes, small talk, silence and noise. Rules only, no model requests and no live call. Tests: 813 Python, 26 reducer, 57 in the browser. In the page only the recorded greeting changed.
- 2027-01-02: misheard names are asked about, "yeh/isko/iska" after a touch, and chatter in a call is ignored. 144 names with one wrong sound: before 119 right, 0 asked, 25 refused, 0 wrong; now 119 right, 19 asked, 6 refused, 0 wrong. Rules only, no model requests and no live call. Tests: 914 Python, 26 reducer, 57 in the browser. Not tried live: real shop noise, and whether the 8 seconds feel right.
- 2027-01-02: answers for customers who do not know the shop: other brands, "kya kya milta hai", needs, things we do not sell (saved for the owner). Rules only, no model requests and no live call. Tests: 1023 Python, 26 reducer, 57 in the browser. Not tried live yet: how the recogniser writes brands we do not have. Nothing shows the saved requests yet.
- 2027-01-02: voice in the page. Four test calls against the real Voqalize with a recorded Hindi voice (PARSER_MODE=rules, temp DB, no model requests): demo order ₹85, a change while she talked, chatter ignored, confirm, typing, shelf tap, language switch, too_noisy and hold to talk all worked. She stopped 0.36 and 0.75 s after the customer began to talk over her, and the first words were kept. "भैया" heard as "या" or "भैरया" is no longer an item. Tests: 1032 Python, 53 unit, 96 in the browser. Not tried: a person at the laptop's own microphone and speaker (echo, noise), a real phone.
- 2027-01-02: new customers are remembered by name: asked once after the order, a known name is asked about, the order moves to the customer, and the next visit offers it again. Private mode for a public link. Rules only, no model requests and no live call. Tests: 1106 Python, 56 unit, 127 in the browser. On a busy computer the browser tests time out with 6 workers; `npx playwright test --workers=3` is steadier. Not tried live: how the recogniser writes names.
- 2027-01-02: owner's side: questions about sales, stock, reorders, regulars and lost sales, and the Store page (numbers, messages, four tabs). Rules only, no model requests and no live call. Demo order on the real server and page: sales ₹326 to ₹411, Maggi 3 left, Amul under lost sales, 2 messages, then "aaj kitna bika?". Tests: 1163 Python, 64 unit, 163 in the browser. On the busy computer some timed out or failed on timing and passed when run again. Not tried live: the owner's questions by voice.
- 2027-01-02: Ananya's face in the talk panel. About 50 short real calls with a recorded voice (PARSER_MODE=rules, temp DB, no model requests): first word 1.02 s with and without the face, in a browser just started 1.62 s against 1.50 s; page 58.6 against 59.7 frames per second. On by default. Tests: 1163 Python, 64 unit, 176 in the browser. Not tried: a laptop weaker than an M1, a person at the microphone.
- 2027-01-02: owner's `polish.css`. Its bigger replies were cut off beside her face; `Face.css` now goes over it (a test checks the longest reply, also after confirming and while the name is asked). The sales test no longer depends on the time of day. Tests: 1163 Python (only test_report.py run again), 64 unit, 178 in the browser.
- 2027-01-02: owner's menu patch (`menu_opened`, `Menu.css`). On a phone the menu covers a new customer's bill, so the browser tests open the bill before confirming. Tests: 1181 Python, 64 unit, 179 in the browser. Rules only, no live call.
- 2027-01-02: the whole page redesigned (the owner asked for a modern look): silk instead of the garland, new packs, colours, fonts and sign; `polish.css` is gone, its sizes are in the components. No change to the server, the reducer or the requests. Tests: 64 unit, 179 in the browser. This computer was very busy (load about 40): up to 22 browser tests timed out in one run, and all passed when run again; use `--workers=1` for those. Then put on top of the hands-free menu and the cursor (`Pointer.css` has the new colours): 64 unit tests passed, but the browser run was stopped after 39 of 181 (none failed) and the Python tests were not run on the two together. Not tried: a live call, the real face in front of the silk, a real phone.
- Next: the owner's voice test and noise test (scores go in README), then fix the slowest thing in those calls.
