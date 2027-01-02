// The only place where the page's state changes. Actions come from typing today and from a call later: both look the same.
// Applying an action twice changes nothing: the second time returns the very same state object.
import type { Bill, PageEvent, Product, ScreenAction, State } from "./types";

const KEPT_CALLS = 60;

export const initial: State = {
  products: [],
  customers: [],
  bill: null,
  done: null,
  naming: null,
  captions: [],
  replyStale: false,
  focus: [],
  swaps: {},
  calls: [],
  callCount: 0,
  view: "counter",
  store: null,
  asked: null,
  since: 0,
  ready: false,
  serverDown: false,
  online: true,
  menu: null,
  customer: null,
  session: null,
  waiting: null,
  problem: null,
  lang: "hi",
  showCalls: false,
  mic: "off",
  voice: { available: false, on: false, hold: false, noisy: false, cut: false, hearing: "", weak: false, note: null },
};

/** A new customer, or nobody yet. The shop, the language and the strip of calls stay. */
const cleared = {
  menu: null,
  bill: null,
  done: null,
  naming: null,
  captions: [],
  asked: null,
  since: 0,
  replyStale: false,
  focus: [],
  swaps: {},
  session: null,
  waiting: null,
  problem: null,
} satisfies Partial<State>;

/** The next customer starts in the normal way again. */
const quiet = (s: State): State["voice"] => ({ ...s.voice, hold: false, noisy: false, cut: false, hearing: "", weak: false, note: s.voice.note?.startsWith("blocked") ? s.voice.note : null });

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

function withStock(products: Product[], stock: { product_id: number; stock: number }[]): Product[] {
  const left = new Map(stock.map((s) => [s.product_id, s.stock]));
  if (!products.some((p) => left.has(p.id) && left.get(p.id) !== p.stock)) return products;
  return products.map((p) => (left.has(p.id) ? { ...p, stock: left.get(p.id)! } : p));
}

function withFocus(s: State, product_id: number, state: State["focus"][number]["state"]): State["focus"] {
  const now = s.focus.find((f) => f.product_id === product_id);
  if (now?.state === state) return s.focus;
  return [...s.focus.filter((f) => f.product_id !== product_id), { product_id, state }];
}

function billUpdated(s: State, bill: Bill | null): State {
  // "No open bill" does not take the confirmed bill off the counter, and its old draft does not come back
  if (same(s.bill, bill) || (bill && s.done?.bill.bill_id === bill.bill_id)) return s;
  return { ...s, bill, done: bill ? null : s.done, naming: bill ? null : s.naming, swaps: bill ? s.swaps : {}, replyStale: true };
}

function applyAction(s: State, a: ScreenAction): State {
  switch (a.command) {
    case "bill_updated":
      return billUpdated(s, a.payload.bill);

    case "item_focus": {
      const { product_id, state } = a.payload;
      const focus = withFocus(s, product_id, state);
      const products = state === "out_of_stock" ? withStock(s.products, [{ product_id, stock: 0 }]) : s.products;
      return focus === s.focus && products === s.products ? s : { ...s, focus, products };
    }

    case "item_swapped": {
      const swap = a.payload;
      const first = { ...s, focus: withFocus(s, swap.from_id, "out_of_stock") };
      const focus = withFocus(first, swap.to_id, "found");
      const products = withStock(s.products, [{ product_id: swap.from_id, stock: 0 }]);
      if (focus === s.focus && products === s.products && same(s.swaps[swap.to_id], swap)) return s;
      return { ...s, focus, products, swaps: { ...s.swaps, [swap.to_id]: swap } };
    }

    case "order_confirmed": {
      if (same(s.done, a.payload)) return s;
      const products = withStock(s.products, [...a.payload.low, ...a.payload.stock]);
      return { ...s, done: a.payload, bill: null, menu: null, products, voice: s.voice.noisy ? { ...s.voice, noisy: false } : s.voice };
    }

    case "name_step": {
      const { state, customer } = a.payload;
      if (state === "saved" && customer) {
        if (s.customer?.id === customer.id) return s.naming ? { ...s, naming: null } : s;
        const known = s.customers.find((c) => c.id === customer.id);
        return { ...s, naming: null, customer: known ?? { ...customer, type: "new", last_visit: null, usual_items: [] } };
      }
      const naming = state === "closed" || a.payload.bill_id !== s.done?.bill.bill_id ? null : a.payload;
      return same(naming, s.naming) ? s : { ...s, naming };
    }

    case "view_changed": {
      const { view } = a.payload;
      if (s.view === view) return s;
      // An order said to her on the store page, where nobody had chosen a customer: it belongs to somebody new
      if (view === "counter") return { ...s, view, asked: null, customer: s.customer ?? (s.session ? s.customers.find((c) => !c.id) ?? null : null) };
      // She opens the page to answer (then the question is part of it), or somebody tapped the button
      return { ...s, view, since: a.id ? Math.max(0, s.captions.findLastIndex((c) => c.who === "customer")) : s.captions.length };
    }

    case "menu_opened":
      return { ...s, menu: { category: a.payload.category, shown: (s.menu?.shown ?? 0) + 1 } };

    case "menu_moved":
      if (a.payload.to === "closed") return { ...s, menu: null };
      return { ...s, menu: { ...(s.menu ?? { category: null }), moved: { n: (s.menu?.moved?.n ?? 0) + 1, by: a.payload.to === "down" ? 1 : -1 } } };

    case "store_card":
      return s.asked && same(s.asked, { ...a.payload, id: a.id }) ? s : { ...s, asked: { ...a.payload, id: a.id } };

    case "caption": {
      if (a.id && s.captions.slice(0, -1).some((c) => c.id === a.id)) return s;
      const last = s.captions.at(-1);
      // The sentence is complete, so the words heard so far go. Her next reply is not the one that was cut off
      const voice = a.payload.who === "customer" ? { ...s.voice, hearing: "" } : { ...s.voice, cut: false };
      if (!same(voice, s.voice)) s = { ...s, voice };
      if (last?.who === a.payload.who && last.text === a.payload.text) return s.replyStale ? { ...s, replyStale: false } : s;
      const captions = [...s.captions, a.id ? { ...a.payload, id: a.id } : a.payload];
      // A new sentence from the customer: whatever was lifted on the shelf goes back
      return { ...s, captions, replyStale: false, focus: a.payload.who === "customer" ? [] : s.focus };
    }

    case "tool_called": {
      if (a.id && s.calls.some((c) => c.id === a.id)) return s;
      const call = { ...a.payload, id: a.id ?? `n${s.callCount}` };
      return { ...s, calls: [...s.calls, call].slice(-KEPT_CALLS), callCount: s.callCount + 1 };
    }

    case "too_noisy":
      return s.voice.noisy || !s.voice.on ? s : { ...s, voice: { ...s.voice, noisy: true } };

    default: // an action this page does not know yet
      return s;
  }
}

function applyPage(s: State, e: PageEvent): State {
  switch (e.page) {
    case "loaded":
      return { ...s, ready: true, serverDown: false, products: e.data.products, customers: e.data.customers, voice: e.data.voice ? { ...s.voice, available: true } : s.voice };
    case "server_down":
      return { ...s, serverDown: true };
    case "server_up":
      return { ...s, serverDown: false };
    case "online":
      return s.online === e.online ? s : { ...s, online: e.online };
    case "opening":
      return { ...s, ...cleared, voice: quiet(s), customer: e.customer, waiting: "sending", menu: e.customer.id ? null : { category: null } }; // somebody new does not know the shop
    case "opened":
      return { ...s, session: e.session, waiting: null };
    case "sending":
      return { ...s, waiting: "sending", problem: null };
    case "slow":
      return s.waiting ? { ...s, waiting: "slow" } : s;
    case "settled":
      return { ...s, waiting: null };
    case "failed":
      // Without a session the customer could not be opened: back to the question who is here
      return { ...s, waiting: null, problem: e.problem, customer: s.session ? s.customer : null };
    case "pick_customer":
      return { ...s, ...cleared, voice: quiet(s), customer: null };
    case "put_back": // what she fetched goes back to its place on the shelf
      return { ...s, focus: [] };
    case "menu":
      return { ...s, menu: e.open ? { category: null } : null };
    case "store":
      return { ...s, store: e.data };
    case "shop_reset":
      return { ...s, ...cleared, voice: quiet(s), customer: null, calls: [], callCount: 0, store: null, view: "counter" };
    case "lang":
      return { ...s, lang: e.lang };
    case "calls":
      return { ...s, showCalls: e.show };
    case "mic":
      return s.mic === e.mic ? s : { ...s, mic: e.mic };
    case "voice": {
      const { page: _, ...change } = e;
      const voice = { ...s.voice, ...change };
      return same(voice, s.voice) ? s : { ...s, voice };
    }
  }
}

export function reducer(s: State, e: ScreenAction | PageEvent): State {
  return "page" in e ? applyPage(s, e) : applyAction(s, e);
}
