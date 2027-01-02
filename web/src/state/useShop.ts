// Talks to the server and turns what comes back into actions for the reducer. No component calls the API itself.
import { useCallback, useEffect, useReducer, useRef } from "react";
import { api, ApiError } from "../api";
import { initial, reducer } from "./reducer";
import type { Customer, Lang, Problem, ScreenAction } from "./types";

const SLOW_AFTER = 4000;
const RETRY_EVERY = 3000;
const STORE_EVERY = 60_000;
const SETTLED_BY = 1500; // a tap that went through a call has changed the bill by then

/** A call, if one is on: it takes what is typed and tapped. True: it will. False: the HTTP API has to. otherwise: the line was lost first. */
interface Link {
  on: boolean;
  take(item: { text: string } | { event: string; payload: object }, otherwise: () => void): boolean;
}

export function useShop() {
  const [state, dispatch] = useReducer(reducer, initial);
  const now = useRef(state);
  now.current = state;
  const turns = useRef(0);
  const line = useRef<Promise<unknown>>(Promise.resolve()); // turns and taps reach the server in the order they were made
  const wanted = useRef(new Map<number, number>()); // what the + and - buttons asked for and the server has not answered yet
  const key = useRef(""); // the demo key: in memory only, never in the page or in storage

  const link = useRef<Link | null>(null);
  const posting = useRef(0); // requests that are open

  const show = useCallback((actions: ScreenAction[]) => {
    const turn = ++turns.current;
    actions.forEach((a, i) => dispatch({ ...a, id: `${turn}:${i}` }));
  }, []);

  const fail = useCallback((e: unknown, more: Partial<Problem> = {}) => {
    const error = e instanceof ApiError ? e : new ApiError("page", "Something went wrong. Please try again.");
    if (error.code === "down") dispatch({ page: "server_down" });
    dispatch({ page: "failed", problem: { message: error.message, restart: error.code === "session_gone", ...more } });
  }, []);

  const load = useCallback(async () => {
    try {
      dispatch({ page: "loaded", data: await api.bootstrap() });
    } catch (e) {
      if (!now.current.ready) dispatch({ page: "server_down" }); // later on, the old names and prices still do
      if (!(e instanceof ApiError)) throw e;
    }
  }, []);

  useEffect(() => void load(), [load]);

  // The server is waking up: ask every 3 seconds
  useEffect(() => {
    if (!state.serverDown) return;
    let over = false;
    let timer = 0;
    const ask = async () => {
      const awake = await api.awake().then((r) => r.ok, () => false);
      if (over) return;
      if (!awake) timer = window.setTimeout(ask, RETRY_EVERY);
      else if (now.current.ready) dispatch({ page: "server_up" });
      else {
        await load();
        if (!over && !now.current.ready) timer = window.setTimeout(ask, RETRY_EVERY);
      }
    };
    timer = window.setTimeout(ask, RETRY_EVERY);
    return () => {
      over = true;
      clearTimeout(timer);
    };
  }, [state.serverDown, load]);

  useEffect(() => {
    const tell = () => dispatch({ page: "online", online: navigator.onLine });
    tell();
    window.addEventListener("online", tell);
    window.addEventListener("offline", tell);
    return () => {
      window.removeEventListener("online", tell);
      window.removeEventListener("offline", tell);
    };
  }, []);

  useEffect(() => {
    if (state.waiting !== "sending") return;
    const timer = setTimeout(() => dispatch({ page: "slow" }), SLOW_AFTER);
    return () => clearTimeout(timer);
  }, [state.waiting]);

  /** Runs after everything asked before it. An answer for a customer who has left is dropped. */
  const inLine = useCallback(<T,>(session: string, work: () => Promise<T>, done: (r: T) => void, failed: (e: unknown) => void) => {
    const mine = () => now.current.session === session;
    const run = async () => {
      if (!mine()) return;
      posting.current++;
      try {
        const r = await work();
        if (mine()) done(r);
      } catch (e) {
        if (mine()) failed(e);
      } finally {
        posting.current--;
      }
    };
    line.current = line.current.then(run);
  }, []);

  /** Returns the id of the new session, or null. */
  const choose = useCallback(async (customer: Customer, lang: Lang = now.current.lang): Promise<string | null> => {
    if (now.current.waiting) return null;
    dispatch({ page: "opening", customer });
    try {
      const r = await api.session(customer.id, lang);
      dispatch({ page: "opened", session: r.session_id });
      show(r.actions);
      return r.session_id;
    } catch (e) {
      fail(e);
      return null;
    }
  }, [fail, show]);

  /** The store page works before anybody has chosen a customer. To ask something there, a session is needed: nobody's yet. */
  const forOwner = useCallback(async (): Promise<string | null> => {
    const { session, lang } = now.current;
    if (session) return session;
    try {
      const id = (await api.session(0, lang)).session_id; // its "Namaste, what would you like?" is for a customer
      await api.tap(id, "view_opened", { view: "store" });
      if (now.current.session || now.current.view !== "store") return now.current.session;
      now.current = { ...now.current, session: id }; // what follows in this moment needs it, before the page is drawn again
      dispatch({ page: "opened", session: id });
      return id;
    } catch (e) {
      fail(e);
      return null;
    }
  }, [fail]);

  const send = useCallback((text: string) => {
    const { session, waiting, view } = now.current;
    if (waiting || !text.trim()) return;
    if (!session) {
      if (view !== "store") return;
      dispatch({ page: "sending" });
      void forOwner().then((id) => {
        if (!id) return dispatch({ page: "settled" });
        now.current = { ...now.current, waiting: null };
        say.current(text);
      });
      return;
    }
    const turn = ++turns.current;
    const withIds = (actions: ScreenAction[]) => actions.forEach((a, i) => dispatch({ ...a, id: `${turn}:${i}` }));
    dispatch({ page: "sending" });
    // At once, before the server has it. The answer starts with this same caption, which then changes nothing.
    withIds([{ command: "caption", payload: { who: "customer", text: text.trim() } }]);
    const post = () => inLine(session, () => api.turn(session, text.trim()),
      (r) => { withIds(r.actions); dispatch({ page: "settled" }); },
      (e) => fail(e, { retry: text.trim() }));
    if (!link.current?.take({ text: text.trim() }, post)) post();
  }, [fail, forOwner, inLine]);
  const say = useRef(send);
  say.current = send;

  const tap = useCallback((event: string, payload: object, after?: () => void) => {
    const { session } = now.current;
    if (!session) return;
    const post = () => inLine(session, () => api.tap(session, event, payload), (r) => { after?.(); show(r.actions); }, (e) => { after?.(); fail(e); });
    if (!link.current?.take({ event, payload }, post)) post();
    else if (after) setTimeout(after, SETTLED_BY);
  }, [fail, inLine, show]);

  const setQty = useCallback((product_id: number, change: 1 | -1) => {
    const bill = now.current.bill;
    const item = bill?.lines.find((l) => l.product_id === product_id);
    if (!bill || !item) return;
    const qty = (wanted.current.get(product_id) ?? item.qty) + change; // two quick taps are two steps
    if (qty < 1) return;
    wanted.current.set(product_id, qty);
    tap("qty_set", { bill_id: bill.bill_id, product_id, qty }, () => {
      if (wanted.current.get(product_id) === qty) wanted.current.delete(product_id);
    });
  }, [tap]);

  /** A tap on the shelf. bill_id 0 = the bill that is open when it arrives, or a new one. */
  const add = useCallback((product_id: number) => {
    const { bill, done, products } = now.current;
    if (done) return;
    const left = products.find((p) => p.id === product_id)?.stock ?? 0;
    const qty = (wanted.current.get(product_id) ?? bill?.lines.find((l) => l.product_id === product_id)?.qty ?? 0) + 1;
    if (qty > left) return;
    wanted.current.set(product_id, qty);
    tap("qty_set", { bill_id: 0, product_id, qty }, () => {
      if (wanted.current.get(product_id) === qty) wanted.current.delete(product_id);
    });
  }, [tap]);

  const removeItem = useCallback((product_id: number) => {
    if (now.current.bill) tap("item_removed", { bill_id: now.current.bill.bill_id, product_id });
  }, [tap]);

  const cancelBill = useCallback(() => {
    if (now.current.bill) tap("bill_cancelled", { bill_id: now.current.bill.bill_id });
  }, [tap]);

  /** Save, yes or no, and "No thanks", under a confirmed order. after: the answer is there. */
  const answerName = useCallback((answer: { name: string } | { yes: boolean } | null, after: () => void) => {
    const bill_id = now.current.naming?.bill_id;
    if (bill_id === undefined) return;
    tap(!answer ? "name_skipped" : "name" in answer ? "name_set" : "name_known", { bill_id, ...answer }, after);
  }, [tap]);

  const nextCustomer = useCallback(() => {
    dispatch({ page: "pick_customer" });
    void load(); // stock and "usually buys" after the last order
  }, [load]);

  /** The Counter and Store buttons. The agent is told, so that an order said on the store page brings the counter back. */
  const open = useCallback((view: "counter" | "store") => {
    const { session, customer, view: before } = now.current;
    if (view === before) return;
    if (session && !customer) nextCustomer(); // only the owner's questions so far
    else tap("view_opened", { view });
    dispatch({ command: "view_changed", payload: { view } });
  }, [nextCustomer, tap]);

  const readStore = useCallback(async () => {
    try {
      dispatch({ page: "store", data: await api.store() });
      return true;
    } catch (e) {
      if (!(e instanceof ApiError)) throw e;
      return false; // the last numbers stay
    }
  }, []);

  /** The owner has sent the message in WhatsApp. Returns what went wrong, or null. */
  const markSent = useCallback(async (draft_id: number): Promise<string | null> => {
    try {
      show((await api.sent(draft_id, now.current.session)).actions);
      await readStore();
      return null;
    } catch (e) {
      return e instanceof ApiError ? e.message : "Something went wrong. Please try again.";
    }
  }, [readStore, show]);

  // The store page: new numbers when it opens, after each question and order, and every minute while it is open
  const atStore = state.view === "store" && state.ready;
  const sold = state.done?.bill.bill_id;
  useEffect(() => {
    if (!atStore && sold === undefined) return;
    void readStore();
    if (!atStore) return;
    const timer = setInterval(readStore, STORE_EVERY);
    return () => clearInterval(timer);
  }, [atStore, sold, state.asked, readStore]);

  /** The agent answers in the language the customer uses. This only sets how it starts, so an open bill is left alone. */
  const setLang = useCallback((lang: Lang) => {
    const s = now.current;
    if (lang === s.lang) return;
    dispatch({ page: "lang", lang });
    if (link.current?.on) return; // the call starts again in that language, with the same session
    if (s.customer && s.session && !s.bill && !s.done && !s.waiting && !s.captions.some((c) => c.who === "customer")) void choose(s.customer, lang);
  }, [choose]);

  /** Returns what went wrong, or null. */
  const reset = useCallback(async (given?: string): Promise<string | null> => {
    try {
      await api.reset(given ?? key.current);
      key.current = given ?? key.current;
      dispatch({ page: "shop_reset" });
      await load();
      return null;
    } catch (e) {
      key.current = "";
      return e instanceof ApiError ? e.message : "Something went wrong. Please try again.";
    }
  }, [load]);

  const retry = useCallback(() => {
    const { problem, customer } = now.current;
    if (problem?.restart && customer) void choose(customer);
    else if (problem?.restart) dispatch({ page: "pick_customer" }); // the owner's questions: the next one opens a new session
    else if (problem?.retry) send(problem.retry);
  }, [choose, send]);

  return { state, dispatch, choose, send, add, setQty, removeItem, cancelBill, answerName, nextCustomer, open, forOwner, readStore, markSent, setLang, reset, retry, link, posting, hasKey: () => key.current !== "" };
}
export type Shop = ReturnType<typeof useShop>;
