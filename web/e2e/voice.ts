// A call without Voqalize: the page's own voice chunk is replaced by a stub that the test drives through window.call.
import type { Page } from "@playwright/test";
import { type Mock, mockApi, recorded } from "./mock";

const STUB = `export function makeClient(on) {
  const sent = [];
  let meter = 0;
  window.call = {
    on, sent, blocked: false, refuse: null,
    hum(who, peak) { clearInterval(meter); meter = setInterval(() => on[who + "Level"](peak), 50); },
  };
  return {
    async openMic() { sent.push(["openMic"]); on.health({ trouble: window.call.blocked ? "blocked" : null, micOpen: true, weak: false, reconnecting: false }); },
    async connect() { sent.push(["connect"]); await window.call.hold; },
    async end() { clearInterval(meter); sent.push(["end"]); },
    setMic(open) { sent.push(["mic", open]); },
    sendText(text) { sent.push(["text", text]); },
    sendEvent(name, payload) { sent.push([name, payload]); },
    async mics() { return [{ id: "a", label: "MacBook Pro Microphone" }, { id: "b", label: "USB Headset" }]; },
    micId() { return "a"; },
    useMic(id) { sent.push(["useMic", id]); },
  };
}`;

/** The shop with a voice. */
export async function mockVoice(page: Page, change: Partial<Mock> = {}) {
  const mock = await mockApi(page, { voice: true, ...change });
  await page.route(/assets\/client-.*\.js/, (r) => r.fulfill({ contentType: "text/javascript", body: STUB }));
  return mock;
}
export async function callStarts(page: Page, customer = "Rohan Sharma") {
  await page.goto("/");
  await page.waitForFunction(() => "call" in window);
  await page.getByRole("button", { name: customer }).click();
  await page.locator(".mic.listening").waitFor();
}
/** What the call tells the page: tell(page, "customerStarted") or tell(page, "transcript", "दो मैगी", false). */
export const tell = (page: Page, event: string, ...args: unknown[]) =>
  page.evaluate(([e, a]) => (window as any).call.on[e as string](...(a as unknown[])), [event, args] as const);
export const hum = (page: Page, who: "customer" | "agent", peak: number) => page.evaluate(([w, p]) => (window as any).call.hum(w, p), [who, peak] as const);
export const sent = (page: Page): Promise<unknown[][]> => page.evaluate(() => (window as any).call.sent);
/** A recorded answer of the server, as a call sends it. */
export async function plays(page: Page, answer: { actions: unknown[] } = recorded.order) {
  for (const a of answer.actions as { command: string; payload: unknown }[]) await tell(page, "command", a.command, a.payload);
}
