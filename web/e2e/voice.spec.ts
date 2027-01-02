// A call, as the page sees it. The voice package is a stub (voice.ts): no microphone, no Voqalize.
import { expect, test } from "@playwright/test";
import { DEMO, recorded, say } from "./mock";
import { callStarts, hum, mockVoice, plays, sent, tell } from "./voice";

test.use({ viewport: { width: 1280, height: 720 } });
const status = ".status";

test("one tap on a customer starts the call, and it says Connecting within 100 ms", async ({ page }) => {
  const mock = await mockVoice(page);
  await page.goto("/");
  await page.waitForFunction(() => "call" in window);
  const took = await page.evaluate(async () => {
    const t = performance.now();
    (document.querySelector(".who li button") as HTMLElement).click();
    while (document.querySelector(".status")?.textContent !== "Connecting") await new Promise(requestAnimationFrame);
    return performance.now() - t;
  });
  expect(took).toBeLessThan(100);
  await expect(page.locator(status)).toHaveText("Listening");
  expect(mock.seen.filter((s) => s.path === "/api/voice/start").map((s) => s.body)).toEqual([{ session_id: recorded.session.session_id, lang: "hi" }]);
  expect((await sent(page)).map((s) => s[0])).toEqual(["openMic", "mic", "connect"]);
});

test("the demo by voice: the same reducer, and Confirm is said aloud", async ({ page }) => {
  const mock = await mockVoice(page);
  await callStarts(page);
  await plays(page);
  await expect(page.getByText("Amul khatam, isliye")).toBeVisible();
  await page.getByRole("button", { name: "One Maggi Noodles more" }).click();
  await page.locator('[data-product="25"]').click({ position: { x: 30, y: 60 } });
  await page.getByRole("button", { name: "Confirm ₹85" }).click();
  await plays(page, recorded.confirm);
  await expect(page.getByText("What just happened")).toBeVisible();
  const bill_id = recorded.order.actions.find((a) => a.command === "bill_updated")!.payload.bill!.bill_id;
  expect((await sent(page)).slice(3)).toEqual([
    ["qty_set", { bill_id, product_id: 1, qty: 3 }], ["qty_set", { bill_id: 0, product_id: 25, qty: 1 }],
    ["typed", { text: "haan, confirm kar do" }], ["text", "haan, confirm kar do"]]);
  expect(mock.seen.filter((s) => s.path === "/api/turn" || s.path === "/api/tap")).toEqual([]);
  await page.getByRole("button", { name: "Next customer" }).click();
  await expect(page.getByText("Who's at the counter?")).toBeVisible();
  expect((await sent(page)).at(-1)).toEqual(["end"]);
});

test("an interruption shows at once: her line fades and it listens", async ({ page }) => {
  await mockVoice(page);
  await callStarts(page);
  await plays(page);
  await tell(page, "agentStarted");
  await expect(page.locator(status)).toHaveText("Ananya is speaking");
  await tell(page, "customerStarted");
  await expect(page.locator(status)).toHaveText("Listening");
  await expect(page.locator(".reply")).toHaveCSS("opacity", "0.5");
  await hum(page, "customer", 0.3);
  const drop = () => page.evaluate(() => [...document.querySelectorAll<SVGGElement>(".stage .garland > g")].reduce((a, g) => a + new DOMMatrix(getComputedStyle(g).transform).f, 0));
  const before = await drop();
  await expect.poll(drop).toBeGreaterThan(before + 50); // longer strings
  await tell(page, "transcript", "नहीं तीन मैगी", false);
  await expect(page.locator(".from-customer")).toHaveText("नहीं तीन मैगी");
});

test("the button mutes, hold to talk works with Space, but not while typing", async ({ page }) => {
  await mockVoice(page);
  await callStarts(page);
  const mics = async () => (await sent(page)).filter((s) => s[0] === "mic").map((s) => s[1]);
  await page.getByRole("button", { name: "Listening" }).click();
  await expect(page.locator(status)).toHaveText("Mic is off");
  await page.getByRole("button", { name: "Mic is off" }).click();
  expect(await mics()).toEqual([true, false, true]);

  await tell(page, "command", "too_noisy", {});
  await expect(page.getByText("Bahut shor hai? Button daba kar boliye")).toBeVisible();
  await page.getByRole("button", { name: "Use the button" }).click();
  await expect(page.locator(status)).toHaveText("Hold to talk");
  await page.keyboard.down("Space");
  await expect(page.locator(status)).toHaveText("Listening");
  await page.keyboard.up("Space");
  await expect.poll(mics).toEqual([true, false, true, false, true, false]);
  const box = (await page.locator(".mic").boundingBox())!;
  await page.mouse.move(box.x + 30, box.y + 30);
  await page.mouse.down();
  await expect(page.locator(status)).toHaveText("Listening");
  await page.mouse.move(box.x + 300, box.y + 30); // the finger slips off
  await page.mouse.up();
  await expect.poll(mics).toEqual([true, false, true, false, true, false, true, false]);

  await page.getByLabel("Type the order").pressSequentially("do maggi");
  await expect(page.getByLabel("Type the order")).toHaveValue("do maggi");
  await page.getByRole("button", { name: "Keep listening" }).click();
  expect((await mics()).length).toBe(9);
  await expect(page.locator(status)).toHaveText("Listening");
});

test("hold to talk from the settings is remembered", async ({ page }) => {
  await mockVoice(page);
  await callStarts(page);
  await page.getByRole("button", { name: "Settings" }).click();
  await page.getByRole("radio", { name: "USB Headset" }).click();
  await page.getByRole("switch", { name: "Hold to talk" }).click();
  await expect(page.locator(status)).toHaveText("Hold to talk");
  expect(await sent(page)).toContainEqual(["useMic", "b"]);
  await page.reload();
  await page.waitForFunction(() => "call" in window);
  await page.getByRole("button", { name: "Priya Iyer" }).click();
  await expect(page.locator(status)).toHaveText("Hold to talk");
  expect((await sent(page)).at(-1)).toEqual(["connect"]);
  expect((await sent(page)).at(-2)).toEqual(["mic", false]);
});

test("the language switch starts the call again with the same session, and keeps the bill", async ({ page }) => {
  const mock = await mockVoice(page);
  await callStarts(page);
  await plays(page);
  await page.getByRole("button", { name: "English" }).first().click();
  await expect.poll(() => mock.seen.filter((s) => s.path === "/api/voice/start").map((s) => s.body.lang)).toEqual(["hi", "en"]);
  await expect(page.locator(status)).toHaveText("Listening");
  await expect(page.getByRole("button", { name: "Confirm ₹85" })).toBeVisible();
  expect(mock.seen.filter((s) => s.path === "/api/session")).toHaveLength(1);
});

test("busy, blocked or lost: the order goes on by typing", async ({ page }) => {
  const mock = await mockVoice(page, { start: { status: 409, body: { error: "busy", message: "x" } } });
  await page.goto("/");
  await page.waitForFunction(() => "call" in window);
  await page.getByRole("button", { name: "Rohan Sharma" }).click();
  await expect(page.getByText("Voice is in use right now. Type your order, it works the same.")).toBeVisible();
  await say(page, DEMO);
  await expect(page.getByRole("button", { name: "Confirm ₹85" })).toBeVisible();
  expect(mock.seen.filter((s) => s.path === "/api/turn")).toHaveLength(1);

  mock.start = { body: {} };
  await page.locator(".mic").click();
  await expect(page.locator(status)).toHaveText("Listening");
  await tell(page, "closed", false);
  await expect.poll(() => mock.seen.filter((s) => s.path === "/api/voice/start").length).toBe(3);
  await expect(page.locator(status)).toHaveText("Listening");
  await tell(page, "closed", false);
  await expect(page.getByText("The call was lost. The bill is safe")).toBeVisible();
  await page.getByRole("button", { name: "Confirm ₹85" }).click();
  await expect(page.getByText("What just happened")).toBeVisible();
  expect(new Set(mock.seen.map((s) => s.body?.session_id).filter(Boolean)).size).toBe(1);
});

test("a blocked microphone: one line how to allow it, and the cursor in the text field", async ({ page }) => {
  await mockVoice(page);
  await page.goto("/");
  await page.waitForFunction(() => "call" in window);
  await tell(page, "permission", false);
  await expect(page.getByRole("alert")).toContainText("The microphone is blocked"); // already on the first screen
  await page.getByRole("button", { name: "Rohan Sharma" }).click();
  await expect(page.locator(".aside")).toContainText("allow it, or type here");
  await expect(page.getByLabel("Type the order")).toBeFocused();
});

test("End call ends it, and the button starts a new one", async ({ page }) => {
  await mockVoice(page);
  await callStarts(page);
  await page.getByRole("button", { name: "End call" }).click();
  await expect(page.locator(status)).toHaveText("Tap to talk");
  await page.locator(".mic").click();
  await expect(page.locator(status)).toHaveText("Listening");
});

test("the owner asks by voice: the store page opens, marks the place, and a tap on Counter reaches the call", async ({ page }) => {
  await mockVoice(page);
  await callStarts(page);
  await plays(page, recorded.store.sales);
  await expect(page.getByText("Maggi sabse zyada biki")).toBeVisible();
  await expect(page.locator(".sales.marked")).toBeVisible();
  await expect(page.getByRole("button", { name: "End call" })).toBeVisible();
  await page.getByRole("button", { name: "Counter", exact: true }).click();
  await expect.poll(async () => JSON.stringify(await sent(page))).toContain("view_opened");
});

test("the microphone on the store page starts a call before anybody chose a customer", async ({ page }) => {
  const mock = await mockVoice(page, { tap: () => ({ body: { actions: [] } }) });
  await page.goto("/");
  await page.waitForFunction(() => "call" in window);
  await page.getByRole("button", { name: "Store", exact: true }).click();
  await page.getByRole("button", { name: "Tap to talk" }).click();
  await expect(page.getByRole("button", { name: "End call" })).toBeVisible();
  expect(mock.seen.find((s) => s.path === "/api/session")!.body.customer_id).toBe(0);
});
