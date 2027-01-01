// Every screen at the three sizes, to be looked at by a person: npm run shots, then open e2e/shots/.
import { expect, type Page, test } from "@playwright/test";
import { DEMO, mockApi, recorded, say, start } from "./mock";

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
  "d-store": async (page) => {
    await mockApi(page);
    await page.goto("/");
    await page.getByRole("button", { name: "Store", exact: true }).click();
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
