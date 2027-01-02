// The server's answers, recorded from the real one with PARSER_MODE=rules. Nothing here reaches a server or a model.
import type { Page, Route } from "@playwright/test";
import recorded from "./recorded.json" with { type: "json" };

type Reply = { status?: number; body: unknown; wait?: number } | "down";
export interface Mock {
  /** What the next turns answer, in order. */
  turns: Reply[];
  /** Answers every tap. */
  tap: (body: { event: string; payload: { qty?: number } }) => Reply;
  down: boolean;
  customers: unknown[];
  session: unknown;
  /** What /api/store answers. A message that is marked as sent is sent in it from then on. */
  store: typeof recorded.store.after;
  /** Voqalize is connected. What a call needs in the page: voice.ts. */
  voice: boolean;
  /** Answers /api/voice/start. */
  start: Reply;
  seen: { path: string; body: any; device?: string }[];
}
export { recorded };

export async function mockApi(page: Page, change: Partial<Mock> = {}): Promise<Mock> {
  const mock: Mock = {
    turns: [{ body: recorded.order }, { body: recorded.confirm }],
    tap: () => ({ body: recorded.tap }),
    down: false,
    customers: recorded.bootstrap.customers,
    session: recorded.session,
    store: structuredClone(recorded.store.after),
    voice: false,
    start: { body: {} },
    seen: [],
    ...change,
  };
  const answer = async (route: Route, reply: Reply) => {
    if (reply === "down") return route.abort("connectionrefused");
    if (reply.wait) await new Promise((r) => setTimeout(r, reply.wait));
    await route.fulfill({ status: reply.status ?? 200, json: reply.body }).catch(() => {});
  };
  await page.route(/\/(api\/|healthz)/, async (route) => {
    const path = new URL(route.request().url()).pathname;
    const body = route.request().postDataJSON();
    mock.seen.push({ path, body, device: route.request().headers()["x-device"] });
    if (mock.down) return answer(route, "down");
    if (path === "/healthz") return answer(route, { body: { ok: true, voice: "off" } });
    if (path === "/api/bootstrap") return answer(route, { body: { ...recorded.bootstrap, customers: mock.customers, voice: mock.voice } });
    if (path === "/api/session") return answer(route, { body: body.customer_id || mock.session !== recorded.session ? mock.session : recorded.store.session });
    if (path === "/api/store") return answer(route, { body: mock.store });
    if (path === "/api/store/sent") {
      const draft = mock.store.reorders.drafts.find((d) => d.draft_id === body.draft_id)!;
      draft.status = "sent";
      mock.store.reorders.to_send--;
      return answer(route, { body: { ...recorded.store.sent, draft_id: draft.draft_id } });
    }
    if (path === "/api/voice/start") return answer(route, mock.start);
    if (path === "/api/turn") return answer(route, mock.turns.shift() ?? { body: recorded.order });
    if (path === "/api/tap") return answer(route, mock.tap(body));
    if (path === "/api/reset") {
      const good = route.request().headers()["x-demo-key"] === "test-key";
      return answer(route, good ? { body: { ok: true } } : { status: 403, body: { error: "forbidden", message: "Wrong or missing key." } });
    }
    return answer(route, { status: 404, body: { error: "not_found", message: "Not found." } });
  });
  return mock;
}

/** The first screen with this many cards, the one for a new customer included. */
export function cards(count: number) {
  const [walkIn, ...people] = [...recorded.bootstrap.customers].reverse();
  const names = ["Suresh", "S. Kumar", "Lakshmi Narayanan", "Chini Lal", "Jo", "Mohammad Imran Qureshi", "Farida", "Venkatasubramaniam"];
  const added = names.slice(0, count - people.length - 1).map((name, i) => (
    { id: 20 + i, name, type: "regular", last_visit: "2027-01-02", usual_items: ["Parle-G Biscuits", "Modern White Bread", "Maggi Noodles"].slice(0, 1 + (i % 3)) }));
  return [...added, ...people.reverse(), walkIn];
}
/** The store page, opened before anybody chose a customer. */
export async function openStore(page: Page, change: Partial<Mock> = {}) {
  const mock = await mockApi(page, { tap: () => ({ body: { actions: [] } }), ...change });
  await page.goto("/");
  await page.getByRole("button", { name: "Store", exact: true }).click();
  await page.getByText("Today's sales").waitFor();
  return mock;
}
const { newcomer } = recorded;
/** A new customer's order is confirmed, and she has asked for the name. */
export async function confirmedNew(page: Page, change: Partial<Mock> = {}) {
  const mock = await mockApi(page, { session: newcomer.session, turns: [newcomer.order, newcomer.confirm, newcomer.check].map((body) => ({ body })), ...change });
  await page.goto("/");
  await page.getByRole("button", { name: "New customer" }).click();
  await say(page, newcomer.order.actions[0].payload.text!);
  if (page.viewportSize()!.width <= 900) await page.getByRole("button", { name: /^Bill dekhein/ }).click(); // on a phone the open menu covers the bill
  await page.getByRole("button", { name: /^Confirm/ }).click();
  await page.getByText("What just happened").waitFor();
  return mock;
}

export const DEMO = recorded.order.actions[0].payload.text!;
export async function start(page: Page, customer = "Rohan Sharma") {
  await page.goto("/");
  await page.getByRole("button", { name: customer }).click();
  await page.getByText("Namaste Rohan ji").waitFor();
}
export async function say(page: Page, text: string, field = "Type the order") {
  await page.getByLabel(field).fill(text);
  await page.keyboard.press("Enter");
}
