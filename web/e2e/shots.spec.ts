// Every screen at the three sizes, to be looked at by a person: npm run shots, then open e2e/shots/.
import { expect, type Page, test } from "@playwright/test";
import { cards, confirmedNew, DEMO, mockApi, openStore, recorded, say, start } from "./mock";
import { callStarts, hum, mockVoice, plays, tell } from "./voice";

const SIZES = [[1440, 900], [1280, 720], [390, 844]] as const;
/** The lines have printed and the highlights are gone. */
async function settled(page: Page) {
  await page.waitForTimeout(150);
  await expect(page.locator(".struck")).toHaveCount(0);
  await page.evaluate(async () => {
    const ending = () => document.getAnimations().filter((a) => a.playState !== "finished" && a.effect?.getTiming().iterations !== Infinity);
    while (ending().length) await Promise.all(ending().map((a) => a.finished.catch(() => {})));
  });
  await page.waitForTimeout(150); // a long bill may still be scrolling
}

const SCREENS: Record<string, (page: Page) => Promise<void>> = {
  "1-who": async (page) => {
    await mockApi(page);
    await page.goto("/");
    await page.getByText("Who's at the counter?").waitFor();
  },
  "2-empty": async (page) => {
    await mockApi(page);
    await start(page);
  },
  "3-swap": async (page) => {
    await mockApi(page);
    await start(page);
    // Stop the page's own timers once the old name is being struck through
    await page.evaluate(() => {
      const real = window.setTimeout;
      window.setTimeout = ((f: () => void, ms?: number, ...rest: []) => real(f, document.querySelector(".struck.cut") ? 60_000 : ms, ...rest)) as typeof setTimeout;
    });
    await say(page, DEMO);
    await page.locator(".struck.cut").waitFor();
    await page.waitForTimeout(450);
  },
  "4-draft": async (page) => {
    await mockApi(page);
    await start(page);
    await say(page, DEMO);
    await settled(page);
  },
  "5-nine": async (page) => {
    await mockApi(page, { turns: [{ body: recorded.nine }] });
    await start(page);
    await say(page, recorded.nine.actions[0].payload.text!);
    await settled(page);
    await page.waitForTimeout(600);
  },
  "6-confirmed": async (page) => {
    await mockApi(page);
    await start(page);
    await say(page, DEMO);
    await page.getByRole("button", { name: "Confirm ₹85" }).click();
    await page.getByText("What just happened").waitFor();
    await settled(page);
  },
  "7-error": async (page) => {
    await mockApi(page, { turns: [{ body: recorded.order }, { status: 500, body: { error: "server_error", message: "Something went wrong. Please try again." } }] });
    await start(page);
    await say(page, DEMO);
    await settled(page);
    await say(page, "aur ek bread dena");
    await page.getByRole("button", { name: "Try again" }).waitFor();
  },
  "8-waking": async (page) => {
    await mockApi(page, { down: true });
    await page.goto("/");
    await page.getByText("Dukaan khul rahi hai").waitFor();
  },
  "9-calls": async (page) => {
    await mockApi(page);
    await start(page);
    await page.keyboard.press("Escape"); // out of the text field, so that M is not typed
    await page.keyboard.press("m");
    await say(page, DEMO);
    await settled(page);
  },
  "a-slow": async (page) => {
    await mockApi(page, { turns: [{ body: recorded.order, wait: 20_000 }] });
    await start(page);
    await say(page, DEMO);
    await page.getByText("Still checking").waitFor();
  },
  "b-history": async (page) => {
    await mockApi(page);
    await start(page);
    await say(page, DEMO);
    await settled(page);
    await page.getByRole("button", { name: "See all" }).click();
  },
  "c-reset": async (page) => {
    await mockApi(page);
    await start(page);
    await page.getByRole("button", { name: "Settings" }).click();
    await page.getByRole("button", { name: "Reset demo" }).click();
  },
  "e-confirmed-nine": async (page) => {
    const done = structuredClone(recorded.confirm);
    const nine = recorded.nine.actions.find((a) => a.command === "bill_updated")!.payload.bill!;
    for (const a of done.actions) if (a.command === "order_confirmed") Object.assign(a.payload, { bill: { ...nine, status: "confirmed" } });
    await mockApi(page, { turns: [{ body: recorded.nine }, { body: done }] });
    await start(page);
    await say(page, "nine things");
    await page.getByRole("button", { name: "Confirm ₹395" }).click();
    await settled(page);
  },
  "v1-connecting": async (page) => {
    await mockVoice(page, { start: { body: {}, wait: 20_000 } });
    await page.goto("/");
    await page.waitForFunction(() => "call" in window);
    await page.getByRole("button", { name: "Rohan Sharma" }).click();
    await page.locator(".mic.connecting").waitFor();
    await page.getByText("Namaste Rohan ji").waitFor();
  },
  "v2-listening": async (page) => {
    await mockVoice(page);
    await callStarts(page);
    await tell(page, "customerStarted");
    await tell(page, "transcript", "भैया दो मैगी एक दूध और वो वाला", false);
    await hum(page, "customer", 0.2);
    await page.waitForTimeout(700);
  },
  "v3-speaking": async (page) => {
    await mockVoice(page);
    await callStarts(page);
    await plays(page);
    await tell(page, "agentStarted");
    await hum(page, "agent", 0.5);
    await settled(page);
    await page.waitForTimeout(400);
  },
  "vb-face": async (page) => { // a drawing in her place: the real one comes from Voqalize's server
    await mockVoice(page, { face: "drawn" });
    await callStarts(page);
    await plays(page);
    await tell(page, "agentStarted");
    await hum(page, "agent", 0.5);
    if (page.viewportSize()!.width > 900) await page.locator(".with-face").waitFor();
    await settled(page);
    await page.waitForTimeout(400);
  },
  "vc-face-confirmed": async (page) => {
    await mockVoice(page, { face: "drawn" });
    await callStarts(page);
    await plays(page);
    await tell(page, "agentStarted");
    await plays(page, recorded.confirm);
    await settled(page);
    await page.waitForTimeout(400);
  },
  "v4-interrupted": async (page) => {
    await mockVoice(page);
    await callStarts(page);
    await plays(page);
    await tell(page, "agentStarted");
    await settled(page);
    await tell(page, "customerStarted");
    await tell(page, "interrupted");
    await tell(page, "transcript", "नहीं तीन मैगी", false);
    await hum(page, "customer", 0.3);
    await page.waitForTimeout(400);
  },
  "v5-muted": async (page) => {
    await mockVoice(page);
    await callStarts(page);
    await page.getByRole("button", { name: "Listening" }).click();
    await page.locator(".mic.muted").waitFor();
  },
  "v6-noisy": async (page) => {
    await mockVoice(page);
    await callStarts(page);
    await plays(page);
    await tell(page, "command", "too_noisy", {});
    await page.getByRole("button", { name: "Use the button" }).waitFor();
    await settled(page);
  },
  "v7-hold": async (page) => {
    await mockVoice(page);
    await callStarts(page);
    await plays(page);
    await tell(page, "command", "too_noisy", {});
    await page.getByRole("button", { name: "Use the button" }).click();
    await page.getByText("Keep listening").waitFor();
    await settled(page);
  },
  "v8-busy": async (page) => {
    await mockVoice(page, { start: { status: 409, body: { error: "busy", message: "x" } } });
    await page.goto("/");
    await page.waitForFunction(() => "call" in window);
    await page.getByRole("button", { name: "Rohan Sharma" }).click();
    await page.getByText("Voice is in use right now").waitFor();
  },
  "v9-settings": async (page) => {
    await mockVoice(page);
    await callStarts(page);
    await hum(page, "customer", 0.15);
    await page.getByRole("button", { name: "Settings" }).click();
    await page.getByText("USB Headset").waitFor();
  },
  "va-blocked": async (page) => {
    await mockVoice(page);
    await page.goto("/");
    await page.waitForFunction(() => "call" in window);
    await page.evaluate(() => { (window as any).call.blocked = true; });
    await page.getByRole("button", { name: "Rohan Sharma" }).click();
    await page.getByText("The microphone is blocked").waitFor();
  },
  ...Object.fromEntries([7, 8, 15].map((count) => [`n1-${count}-customers`, async (page: Page) => {
    await mockApi(page, { customers: cards(count) });
    await page.goto("/");
    await page.getByText("Who's at the counter?").waitFor();
  }])),
  "n2-all-customers": async (page) => {
    await mockApi(page, { customers: cards(15) });
    await page.goto("/");
    await page.getByRole("button", { name: "All customers" }).click();
    await page.getByLabel("Search by name").waitFor();
  },
  "n3-name": async (page) => {
    await confirmedNew(page);
    await page.getByLabel("Naam bata dijiye").waitFor();
    await settled(page);
  },
  "n4-check": async (page) => {
    await confirmedNew(page);
    await say(page, "Suresh");
    await page.getByLabel("Suresh ji, sahi hai?").waitFor();
    await settled(page);
  },
  "n5-known": async (page) => {
    await confirmedNew(page, { turns: [recorded.newcomer.order, recorded.newcomer.confirm, recorded.newcomer.known].map((body) => ({ body })) });
    await say(page, "Suresh");
    await page.getByRole("button", { name: "Yes, that's me" }).waitFor();
    await settled(page);
  },
  "n7-known-at-once": async (page) => { // the longest of these replies: the name was told before the order
    const known = recorded.newcomer.known.actions.find((a) => a.command === "name_step")!;
    const text = "Shukriya, order pakka ho gaya. Ek Suresh pehle aa chuke hain. Aap wahi hain?";
    const actions = recorded.newcomer.confirm.actions.map((a) => a.command === "name_step" ? known : a.command === "caption" && a.payload.who === "agent" ? { ...a, payload: { ...a.payload, text } } : a);
    await confirmedNew(page, { turns: [{ body: recorded.newcomer.order }, { body: { ...recorded.newcomer.confirm, actions } }] });
    await settled(page);
  },
  "n6-saved": async (page) => {
    await confirmedNew(page, { tap: () => ({ body: recorded.newcomer.saved }) });
    await page.getByLabel("Naam bata dijiye").fill("Suresh");
    await page.getByRole("button", { name: "Save" }).click();
    await page.getByText("Saved to Suresh's history").waitFor();
    await settled(page);
  },
  "s1-store": async (page) => { await openStore(page); await settled(page); },
  ...Object.fromEntries((["sales", "low", "reorders", "requests"] as const).map((kind, i) => [`s${i + 2}-asked-${kind}`, async (page: Page) => {
    const answer = recorded.store[kind];
    await openStore(page, { turns: [{ body: answer }] });
    await say(page, answer.actions[0].payload.text!, "Type a question");
    await page.locator(".numbers .marked").waitFor();
    await page.waitForTimeout(900); // the page scrolls there
  }])),
  ...Object.fromEntries(["Products", "Customers", "Bills", "Reorders"].map((tab, i) => [`s${i + 6}-${tab.toLowerCase()}`, async (page: Page) => {
    await openStore(page);
    await page.getByRole("tab", { name: tab }).click();
    if (tab === "Bills") await page.locator(".bills button").first().click();
    await page.locator(".books").evaluate((e) => e.scrollIntoView());
    await settled(page);
  }])),
  "sa-tip": async (page) => {
    await openStore(page);
    await page.locator(".bars rect").nth(5).hover();
    await page.locator(".bars .tip").waitFor();
  },
  "sb-no-messages": async (page) => {
    await openStore(page, { store: recorded.store.before as typeof recorded.store.after });
    await page.locator("[data-place=messages]").evaluate((e) => e.scrollIntoView());
    await settled(page);
  },
};

for (const [width, height] of SIZES) {
  test.describe(`${width}x${height}`, () => {
    test.use({ viewport: { width, height }, hasTouch: width < 500, isMobile: width < 500 });
    for (const [name, open] of Object.entries(SCREENS)) {
      test(name, async ({ page }) => {
        await open(page);
        await page.evaluate(() => document.fonts.ready);
        await page.screenshot({ path: `e2e/shots/${width}-${name}.png` });
        // The page itself never scrolls, and nothing sticks out at the side
        const size = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]);
        expect(size).toEqual([width, height]);
      });
    }
  });
}
