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
  | { page: "shop_reset" }
  | { page: "lang"; lang: Lang }
  | { page: "calls"; show: boolean }
  | { page: "mic"; mic: Mic }
  | ({ page: "voice" } & Partial<VoiceState>);

export interface State {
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
  cards: Record<string, StoreCard>;
  view: "counter" | "store";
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
