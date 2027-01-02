// Uses real answers of the server, recorded with PARSER_MODE=rules (e2e/recorded.json).
import { describe, expect, it } from "vitest";
import recorded from "../../e2e/recorded.json";
import { steps } from "../components/Bars";
import { initial, reducer } from "./reducer";
import type { Bill, Bootstrap, Confirmed, ScreenAction, State, Store } from "./types";

const data = recorded.bootstrap as Bootstrap;
const batch = (answer: { actions: unknown[] }, turn: string) =>
  (answer.actions as ScreenAction[]).map((a, i) => ({ ...a, id: `${turn}:${i}` }));
const play = (s: State, actions: ScreenAction[]) => actions.reduce<State>(reducer, s);
const stock = (s: State, id: number) => s.products.find((p) => p.id === id)!.stock;

const rohan = data.customers[0];
const shop = play(
  reducer(reducer(reducer(initial, { page: "loaded", data }), { page: "opening", customer: rohan }), { page: "opened", session: "s1" }),
  batch(recorded.session, "hello"),
);
const ordered = play(shop, batch(recorded.order, "t1"));
const confirmed = play(ordered, batch(recorded.confirm, "t2"));
const bill = ordered.bill!;
const say = (who: "agent" | "customer", text: string): ScreenAction => ({ command: "caption", payload: { who, text } });

describe("the demo order", () => {
  it("puts three items on the bill, with the swap and the tags", () => {
    expect(bill.total).toBe(85);
    expect(bill.lines.map((l) => [l.product_id, l.qty, l.tag])).toEqual([[1, 2, "usual"], [5, 1, "substitute"], [8, 1, "last_time"]]);
    expect(ordered.swaps[5].from_name).toBe("Amul Taaza Milk 500ml");
    expect(ordered.focus.map((f) => [f.product_id, f.state])).toEqual([[1, "found"], [4, "out_of_stock"], [5, "found"], [8, "found"]]);
    expect(ordered.callCount).toBe(7);
  });

  it("confirms: bill closed, stock down, two reorder messages", () => {
    expect(confirmed.bill).toBeNull();
    expect(confirmed.done!.bill.status).toBe("confirmed");
    expect(confirmed.done!.reorders.map((r) => r.supplier)).toEqual(["Sharma Dairy", "Gupta Distributors"]);
    expect([stock(ordered, 1), stock(confirmed, 1), stock(confirmed, 4)]).toEqual([5, 3, 0]);
  });
});

describe("twice changes nothing", () => {
  const one: [string, State, ScreenAction][] = [
    ["bill_updated", shop, { command: "bill_updated", payload: { bill } }],
    ["bill_updated to nothing", ordered, { command: "bill_updated", payload: { bill: null } }],
    ["item_focus", shop, { command: "item_focus", payload: { product_id: 1, state: "found" } }],
    ["item_focus out of stock", shop, { command: "item_focus", payload: { product_id: 2, state: "out_of_stock" } }],
    ["item_swapped", shop, { command: "item_swapped", payload: { from_id: 4, from_name: "Amul", to_id: 5, to_name: "Mother Dairy" } }],
    ["order_confirmed", ordered, { command: "order_confirmed", payload: recorded.confirm.actions.find((a) => a.command === "order_confirmed")!.payload as Confirmed }],
    ["view_changed", shop, { command: "view_changed", payload: { view: "store" } }],
    ["store_card", shop, { command: "store_card", payload: { kind: "sales", title: "Sales", rows: [{ a: 1 }] } }],
    ["caption", shop, say("customer", "ek doodh")],
    ["tool_called", shop, { id: "x:1", command: "tool_called", payload: { server: "inventory", tool: "check_stock", ms: 4, ok: true } }],
  ];
  it.each(one)("%s", (_, before, action) => {
    const once = reducer(before, action);
    expect(once).not.toBe(before);
    expect(reducer(once, structuredClone(action))).toBe(once); // the same object: React does not even draw again
  });

  it("a whole answer that arrives twice", () => {
    expect(play(confirmed, batch(recorded.confirm, "t2"))).toBe(confirmed);
  });

  it("but two equal calls in one answer are two calls", () => {
    const call: ScreenAction = { command: "tool_called", payload: { server: "inventory", tool: "search_products", ms: 43, ok: true } };
    expect(play(shop, [{ ...call, id: "a:1" }, { ...call, id: "a:2" }]).callCount).toBe(2);
    expect(play(shop, batch(recorded.nine, "t9")).callCount).toBe(10);
  });
});

describe("bills that are over", () => {
  it("an old draft does not open the confirmed bill again", () => {
    expect(reducer(confirmed, { command: "bill_updated", payload: { bill } })).toBe(confirmed);
  });
  it("'no open bill' leaves the confirmed one on the counter", () => {
    expect(reducer(confirmed, { command: "bill_updated", payload: { bill: null } }).done).not.toBeNull();
  });
  it("the next order replaces it", () => {
    const next: Bill = { ...bill, bill_id: bill.bill_id + 1 };
    const s = reducer(confirmed, { command: "bill_updated", payload: { bill: next } });
    expect([s.bill?.bill_id, s.done]).toEqual([next.bill_id, null]);
  });
});

describe("captions", () => {
  it("the customer's line is shown at once, and the server's copy of it is not a second line", () => {
    const typed = reducer(shop, say("customer", recorded.order.actions[0].payload.text!));
    expect(play(typed, batch(recorded.order, "t1")).captions).toHaveLength(3); // greeting, customer, reply
  });
  it("the same sentence again after a reply is a new line", () => {
    const s = play(shop, [say("customer", "ek aur"), say("agent", "Theek hai"), say("customer", "ek aur")]);
    expect(s.captions).toHaveLength(4);
  });
  it("a tap on the bill makes the total in the last reply old, until the next reply", () => {
    expect(ordered.replyStale).toBe(false);
    const tapped = play(ordered, batch(recorded.tap, "p1"));
    expect([tapped.replyStale, tapped.bill!.total]).toEqual([true, 99]);
    expect(reducer(tapped, ordered.captions.at(-1)!.who === "agent" ? say("agent", ordered.captions.at(-1)!.text) : say("agent", "x")).replyStale).toBe(false);
  });
  it("a new sentence puts the shelf back", () => {
    expect(reducer(ordered, say("customer", "aur ek bread")).focus).toEqual([]);
  });
});

describe("the page itself", () => {
  it("an unknown action is ignored", () => {
    expect(reducer(shop, { command: "fireworks", payload: {} } as unknown as ScreenAction)).toBe(shop);
  });
  it("a failed turn keeps the bill and offers the sentence again", () => {
    const s = reducer(reducer(ordered, { page: "sending" }), { page: "failed", problem: { message: "No", retry: "ek doodh" } });
    expect([s.bill, s.waiting, s.problem?.retry, s.customer?.id]).toEqual([ordered.bill, null, "ek doodh", 1]);
  });
  it("a customer that could not be opened goes back to the question", () => {
    const s = reducer(reducer(shop, { page: "opening", customer: rohan }), { page: "failed", problem: { message: "No" } });
    expect([s.customer, s.problem?.message]).toEqual([null, "No"]);
  });
  it("the next customer starts clean, with the new stock", () => {
    const s = reducer(confirmed, { page: "pick_customer" });
    expect([s.customer, s.session, s.bill, s.done, s.captions.length]).toEqual([null, null, null, null, 0]);
    expect([stock(s, 1), s.callCount]).toEqual([3, 14]);
  });
  it("a reset forgets the calls too", () => {
    expect(reducer(confirmed, { page: "shop_reset" }).callCount).toBe(0);
  });
});

describe("the store page", () => {
  const sales = batch(recorded.store.sales, "q1");
  const owner = reducer(reducer(reducer(initial, { page: "loaded", data }), { command: "view_changed", payload: { view: "store" } }), { page: "opened", session: "s3" });

  it("a question opens it, with the question, and leaves the bill open", () => {
    const s = play(ordered, sales);
    expect([s.view, s.asked!.kind, s.bill]).toEqual(["store", "sales", ordered.bill]);
    expect(s.captions.slice(s.since).map((c) => c.who)).toEqual(["customer", "agent"]);
  });
  it("the button opens it without the old conversation", () => {
    const s = reducer(ordered, { command: "view_changed", payload: { view: "store" } });
    expect(s.captions.slice(s.since)).toEqual([]);
  });
  it("the same question again marks its place again, but the same answer twice does not", () => {
    const once = play(owner, sales);
    expect(play(once, sales.filter((a) => a.command === "store_card")).asked).toBe(once.asked);
    expect(play(once, batch(recorded.store.sales, "q2")).asked).not.toBe(once.asked);
  });
  it("an order said there, with no customer chosen, opens the counter for a new one", () => {
    const s = play(owner, [{ id: "o:1", command: "view_changed", payload: { view: "counter" } }, { id: "o:2", command: "bill_updated", payload: { bill } }]);
    expect([s.view, s.customer!.id, s.bill!.total]).toEqual(["counter", 0, 85]);
  });
  it("a reset takes the old numbers away", () => {
    const s = reducer(owner, { page: "store", data: recorded.store.after as Store });
    expect(s.store!.sales.total).toBe(411);
    expect(reducer(s, { page: "shop_reset" }).store).toBeNull();
  });
});

describe("the scale of the chart", () => {
  it.each([[411, [0, 200, 400, 600]], [4000, [0, 1000, 2000, 3000, 4000]], [0, [0, 1]]])("%i", (max, scale) => expect(steps(max)).toEqual(scale));
});

describe("a new customer's name", () => {
  const { newcomer } = recorded;
  const nobody = data.customers.at(-1)!;
  const opened = reducer(reducer(reducer(initial, { page: "loaded", data }), { page: "opening", customer: nobody }), { page: "opened", session: "s2" });
  const asked = play(opened, [...batch(newcomer.order, "n1"), ...batch(newcomer.confirm, "n2")]);
  const checked = play(asked, batch(newcomer.check, "n3"));
  const saved = play(checked, batch(newcomer.saved, "n4"));
  const step = (payload: object) => ({ command: "name_step", payload }) as ScreenAction;

  it("is asked under the confirmed order, filled in, and saved as the customer", () => {
    expect([asked.naming!.state, asked.naming!.name]).toEqual(["ask", ""]);
    expect([checked.naming!.state, checked.naming!.name]).toEqual(["check", "Suresh"]);
    expect([saved.naming, saved.customer!.name, saved.done!.bill.bill_id]).toEqual([null, "Suresh", asked.done!.bill.bill_id]);
  });

  it("twice changes nothing", () => {
    for (const s of [checked, saved]) {
      const last = newcomer[s === saved ? "saved" : "check"].actions.find((a) => a.command === "name_step") as ScreenAction;
      expect(reducer(s, last)).toBe(s);
    }
  });

  it("goes with No thanks, with a new bill and with the next customer, and an old bill's question is not shown", () => {
    const old = { state: "ask", bill_id: 1, name: "", customer: null };
    expect(reducer(checked, step({ ...old, state: "closed" })).naming).toBeNull();
    expect(reducer(checked, { command: "bill_updated", payload: { bill: { ...bill, bill_id: 999 } } }).naming).toBeNull();
    expect(reducer(checked, { page: "pick_customer" }).naming).toBeNull();
    expect(reducer(opened, step(old)).naming).toBeNull();
  });
});
