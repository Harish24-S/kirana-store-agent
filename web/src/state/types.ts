// The screen actions are a fixed contract with the server: docs/VOICE_SPEC.md.

export type Lang = "hi" | "en";
/** What the call is doing. "thinking" also covers a typed sentence that waits for its answer. */
export type Mic = "off" | "ready" | "connecting" | "listening" | "thinking" | "speaking" | "muted";
/** Why there is no call, or what is wrong with it. The words are in words.ts. */
export type VoiceNote = "blocked" | "blocked-os" | "dismissed" | "in-use" | "missing" | "silent" | "no-mic" | "busy" | "voice-off" | "no-call" | "dropped";
export interface VoiceState {
  /** This shop has a voice. */
  available: boolean;
  /** A call is on, or starting. */
  on: boolean;
  /** The microphone is open only while the button is held. */
  hold: boolean;
  /** She was cut off or overheard the shop too often. */
  noisy: boolean;
  /** The customer talks over her last reply. */
  cut: boolean;
  /** What the customer is saying, before it is a caption. */
  hearing: string;
  weak: boolean;
  note: VoiceNote | null;
}
export type Tag = null | "usual" | "last_time" | "substitute";

export interface Line {
  product_id: number;
  name: string;
  qty: number;
  unit_price: number;
  line_total: number;
  tag: Tag;
  note: string | null;
}
export interface Bill {
  bill_id: number;
  status: string;
  customer_name: string;
  total: number;
  lines: Line[];
}
export interface Stock {
  product_id: number;
  name: string;
  stock: number;
}
export interface Reorder {
  draft_id: number;
  supplier: string;
  message: string;
  wa_link: string;
}
export interface Confirmed {
  bill: Bill;
  stock: Stock[];
  low: Stock[];
  reorders: Reorder[];
}
/** Where the question about a new customer's name stands. */
export interface NameStep {
  state: "ask" | "check" | "known" | "full" | "type" | "saved" | "closed";
  /** 0 = they said who they are before they ordered. */
  bill_id: number;
  name: string;
  /** Only when saved. */
  customer: { id: number; name: string } | null;
}
export type FocusState = "found" | "added" | "removed" | "out_of_stock";
export interface Focus {
  product_id: number;
  state: FocusState;
}
export interface Swap {
  from_id: number;
  from_name: string;
  to_id: number;
  to_name: string;
}
export interface StoreCard {
  kind: string;
  title: string;
  rows: Record<string, unknown>[];
}
export interface ToolCall {
  server: string;
  tool: string;
  ms: number;
  ok: boolean;
}
export interface Caption {
  who: "agent" | "customer";
  text: string;
  /** The id of the action that brought it. */
  id?: string;
}

/** id: one per delivery. Two tool calls, or two sentences, can look exactly
 * the same, so only the id tells a repeat from a second one. */
export type ScreenAction = { id?: string } & (
  | { command: "bill_updated"; payload: { bill: Bill | null } }
  | { command: "item_focus"; payload: Focus }
  | { command: "item_swapped"; payload: Swap }
  | { command: "order_confirmed"; payload: Confirmed }
  | { command: "name_step"; payload: NameStep }
  | { command: "view_changed"; payload: { view: "counter" | "store" } }
  | { command: "menu_opened"; payload: { category: string | null } }
  | { command: "menu_moved"; payload: { to: "down" | "up" | "closed" } }
  | { command: "store_card"; payload: StoreCard }
  | { command: "caption"; payload: Caption }
  | { command: "tool_called"; payload: ToolCall }
  | { command: "too_noisy"; payload: object }
);

export interface Customer {
  id: number;
  name: string;
  type: "regular" | "new";
  last_visit: string | null;
  usual_items: string[];
}
export interface Product {
  id: number;
  name: string;
  label: string;
  category: string;
  price: number;
  stock: number;
}
// GET /api/store: every number comes from common/report.py, as what she says does.
export interface Item {
  product_id: number;
  name: string;
  category: string;
}
export interface Sold extends Item {
  qty: number;
  amount: number;
}
/** out: none left. low: at or under the reorder level. fast: under 3 days left. */
export type StockStatus = "out" | "low" | "fast" | "ok";
export interface StockItem extends Item {
  status: StockStatus;
  stock: number;
  reorder_level: number;
  average_per_day: number;
  /** null: none sold in the last 14 days. */
  days_left: number | null;
  supplier: string;
}
export interface Draft extends Omit<Reorder, "draft_id"> {
  draft_id: number;
  status: "draft" | "sent";
  created_at: string;
}
export type Figure = "total" | "bills" | "average_bill" | "items_sold";
export interface Store {
  /** The shop's clock when this was read. */
  at: string;
  sales: Record<Figure, number> & { date: string; top_products: Sold[]; /** null: nothing to compare with. */ change_percent: Record<Figure, number | null> };
  daily: { date: string; total: number }[];
  categories: { category: string; amount: number }[];
  top_week: Sold[];
  outlook: { counts: Record<"out" | "low" | "fast", number>; items: StockItem[] };
  inventory: { products: (StockItem & { unit: string; price: number })[]; out: number; low: number; ok: number; value: number };
  reorders: { to_send: number; drafts: Draft[] };
  missed: { days: number; requests: number; value: number; products: (Item & { times: number; value: number })[]; substitutes: (Item & { times: number })[] };
  requests: { days: number; requests: number; items: { name: string; times: number }[] };
  due: { weekday: string; customers: { customer_id: number; name: string; usual_items: Item[]; usual: { product_id: number; name: string; qty: number } }[] };
  customers: { customer_id: number; name: string; visits: number; spend: number; last_visit: string; usual_items: Item[] }[];
  bills: { bill_id: number; status: string; customer: string | null; total: number; created_at: string; lines: { product_id: number; name: string; qty: number; amount: number }[] }[];
}
export interface Bootstrap {
  customers: Customer[];
  products: Product[];
  voice: boolean;
}

export interface Problem {
  message: string;
  /** The sentence to send again. */
  retry?: string;
  /** The session is over: only starting again helps. */
  restart?: boolean;
}

/** What happens on this page itself: waiting, failing, choosing a customer. Never prices, stock or the bill. */
export type PageEvent =
  | { page: "loaded"; data: Bootstrap }
  | { page: "server_down" }
  | { page: "server_up" }
  | { page: "online"; online: boolean }
  | { page: "opening"; customer: Customer }
  | { page: "opened"; session: string }
  | { page: "sending" }
  | { page: "slow" }
  | { page: "settled" }
  | { page: "failed"; problem: Problem }
  | { page: "pick_customer" }
  | { page: "put_back" }
  | { page: "menu"; open: boolean }
  | { page: "store"; data: Store }
  | { page: "shop_reset" }
  | { page: "lang"; lang: Lang }
  | { page: "calls"; show: boolean }
  | { page: "mic"; mic: Mic }
  | ({ page: "voice" } & Partial<VoiceState>);

/** Everything the shop sells, open on the counter. category: what she opened it at. */
export interface Menu {
  category: string | null;
  /** She opened it to answer, so she also walks through it. */
  shown?: number;
  /** Counts "neeche dikhao" and "upar dikhao". */
  moved?: { n: number; by: 1 | -1 };
}

export interface State {
  menu: Menu | null;
  // The shop, as the server tells it
  products: Product[];
  customers: Customer[];
  bill: Bill | null;
  done: Confirmed | null;
  /** The open question about the name, under a confirmed order. */
  naming: NameStep | null;
  captions: Caption[];
  /** The bill was changed by a tap after the last reply, so the total in that reply is old. */
  replyStale: boolean;
  focus: Focus[];
  /** By the product that came instead. */
  swaps: Record<number, Swap>;
  calls: (ToolCall & { id: string })[];
  callCount: number;
  view: "counter" | "store";
  /** The numbers on the store page, and the last question about them. id: of the action that brought it. */
  store: Store | null;
  asked: (StoreCard & { id?: string }) | null;
  /** The store page shows what was said from this caption on. */
  since: number;
  // This page
  ready: boolean;
  serverDown: boolean;
  online: boolean;
  customer: Customer | null;
  session: string | null;
  waiting: null | "sending" | "slow";
  problem: Problem | null;
  lang: Lang;
  showCalls: boolean;
  mic: Mic;
  voice: VoiceState;
}
