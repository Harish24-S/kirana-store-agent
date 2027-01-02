// How the page behaves when it is used, with the same recorded answers as the screenshots.
import { expect, test } from "@playwright/test";
import { cards, confirmedNew, DEMO, mockApi, openStore, recorded, say, start } from "./mock";

test.use({ viewport: { width: 1280, height: 720 } });

test("the demo: order, confirm, next customer", async ({ page }) => {
  const away: string[] = [];
  page.on("request", (r) => !r.url().startsWith("http://127.0.0.1:4179") && !r.url().startsWith("data:") && away.push(r.url()));
  const mock = await mockApi(page);
  await start(page);
  await page.getByRole("button", { name: DEMO }).click(); // the example on the empty bill
  await expect(page.getByText("Amul khatam, isliye")).toBeVisible();
  await page.getByRole("button", { name: "Confirm ₹85" }).click();
  await expect(page.getByRole("img", { name: /Pakka/ })).toBeVisible();
  await expect(page.getByText("2 reorder messages ready")).toBeVisible();
  expect(mock.seen.filter((s) => s.path === "/api/turn").map((s) => s.body.text)).toEqual([DEMO, "haan, confirm kar do"]);
  await page.getByRole("button", { name: "Next customer" }).click();
  await expect(page.getByText("Who's at the counter?")).toBeVisible();
  expect(away).toEqual([]); // nothing loads from the internet
});

test("a new customer's name: the field fills from what she heard, and Save saves it", async ({ page }) => {
  const mock = await confirmedNew(page, { tap: () => ({ body: recorded.newcomer.saved }) });
  await say(page, "Suresh");
  await expect(page.getByLabel("Suresh ji, sahi hai?")).toHaveValue("Suresh");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Saved to Suresh's history")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Suresh" })).toBeVisible(); // on the bill
  await expect(page.getByRole("button", { name: "Save" })).toHaveCount(0);
  const bill = recorded.newcomer.confirm.actions.find((a) => a.command === "name_step")!.payload.bill_id;
  expect(mock.seen.filter((s) => s.path === "/api/tap").map((s) => s.body)).toMatchObject([{ event: "name_set", payload: { bill_id: bill, name: "Suresh" } }]);
});

test("No thanks closes the name field, and the next customer starts without it", async ({ page }) => {
  const closed = { command: "name_step", payload: { state: "closed", bill_id: 0, name: "", customer: null } };
  const mock = await confirmedNew(page, { tap: () => ({ body: { actions: [closed] } }) });
  await expect(page.getByRole("button", { name: "Save" })).toBeDisabled();
  await page.getByRole("button", { name: "No thanks" }).click();
  await expect(page.getByRole("button", { name: "No thanks" })).toHaveCount(0);
  expect(mock.seen.at(-1)!.body.event).toBe("name_skipped");
  await expect(page.getByText("Saved as a new customer's order")).toBeVisible();
});

test("a name we know: yes and no are buttons", async ({ page }) => {
  const mock = await confirmedNew(page, {
    turns: [recorded.newcomer.order, recorded.newcomer.confirm, recorded.newcomer.known].map((body) => ({ body })), tap: () => ({ body: recorded.newcomer.saved }) });
  await say(page, "Suresh");
  await page.getByRole("button", { name: "Yes, that's me" }).click();
  await expect(page.getByText("Saved to Suresh's history")).toBeVisible();
  expect(mock.seen.filter((s) => s.path === "/api/tap").at(-1)!.body).toMatchObject({ event: "name_known", payload: { yes: true } });
});

test("more customers than fit: five, a new one, and a search for the others", async ({ page }) => {
  const mock = await mockApi(page, { customers: cards(15) });
  await page.goto("/");
  await expect(page.locator(".who > ul > li")).toHaveCount(7);
  await expect(page.locator(".who > ul strong").first()).toContainText("Suresh"); // the newest first
  await page.getByRole("button", { name: "All customers" }).click();
  await expect(page.getByLabel("Search by name")).toBeFocused();
  await expect(page.locator(".everyone li")).toHaveCount(14);
  await page.keyboard.type("zzz");
  await expect(page.getByText("Nobody by that name yet.")).toBeVisible();
  await page.getByLabel("Search by name").fill("roh");
  await expect(page.locator(".everyone li")).toHaveCount(1);
  await page.keyboard.press("Enter");
  await expect(page.getByText("Namaste Rohan ji")).toBeVisible();
  const [bootstrap, session] = ["/api/bootstrap", "/api/session"].map((path) => mock.seen.find((s) => s.path === path)!.device);
  expect(bootstrap).toMatch(/^[\w-]{16,64}$/);
  expect(session).toBe(bootstrap);
  await page.reload();
  await expect.poll(() => mock.seen.filter((s) => s.path === "/api/bootstrap").at(-1)!.device).toBe(bootstrap); // kept in this browser
});

test("the customer's line is there at once, and Send waits", async ({ page }) => {
  await mockApi(page, { turns: [{ body: recorded.order, wait: 1500 }] });
  await start(page);
  await say(page, DEMO);
  await expect(page.locator(".from-customer")).toHaveText(DEMO, { timeout: 500 });
  await expect(page.locator(".status")).toHaveText("One moment");
  await expect(page.getByRole("button", { name: "Confirm ₹85" })).toBeVisible();
});

test("two quick taps on + ask for two more, and the old total in the reply goes", async ({ page }) => {
  const mock = await mockApi(page);
  await start(page);
  await say(page, DEMO);
  await page.getByRole("button", { name: "One Maggi Noodles more" }).dblclick();
  await expect(page.locator(".reply")).toHaveText("Bill badal gaya. Kul ₹99.");
  await expect.poll(() => mock.seen.filter((s) => s.path === "/api/tap").map((s) => s.body.payload.qty)).toEqual([3, 4]);
});

test("a tap on the shelf adds the product, and a sold-out one cannot be tapped", async ({ page }) => {
  const mock = await mockApi(page);
  await start(page);
  await page.locator('[data-product="1"]').click({ position: { x: 30, y: 90 } }); // anywhere on the tile, not only the +
  await expect(page.getByText("Kul").first()).toBeVisible();
  expect(mock.seen.filter((s) => s.path === "/api/tap").map((s) => s.body)).toMatchObject([{ event: "qty_set", payload: { bill_id: 0, product_id: 1, qty: 1 } }]);
  await expect(page.locator('[data-product="4"]')).toContainText("khatam");
  await expect(page.locator('[data-product="4"] button')).toHaveCount(0);
});

test("the shelf shows one group at a time, and the customer's usual things first", async ({ page }) => {
  await mockApi(page);
  await start(page);
  await expect(page.locator(".tile .name").first()).toHaveText("Maggi");
  await page.getByRole("button", { name: "Soap", exact: true }).click();
  await expect(page.locator(".tile")).toHaveCount(3);
});

test("a failed turn keeps the bill, and Try again sends the same words", async ({ page }) => {
  const mock = await mockApi(page, { turns: [{ body: recorded.order }, { status: 500, body: { error: "server_error", message: "Something went wrong. Please try again." } }, { body: recorded.confirm }] });
  await start(page);
  await say(page, DEMO);
  await page.getByRole("button", { name: "Confirm ₹85" }).click();
  await expect(page.getByRole("alert")).toContainText("Something went wrong");
  await expect(page.getByText("Mother Dairy Toned Milk", { exact: false }).first()).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("What just happened")).toBeVisible();
  expect(mock.seen.filter((s) => s.path === "/api/turn").at(-1)!.body.text).toBe("haan, confirm kar do");
});

test("a server that wakes up: the page opens by itself", async ({ page }) => {
  const mock = await mockApi(page, { down: true });
  await page.goto("/");
  await expect(page.getByText("Dukaan khul rahi hai, one minute")).toBeVisible();
  mock.down = false;
  await expect(page.getByText("Who's at the counter?")).toBeVisible({ timeout: 5000 });
  expect(mock.seen.some((s) => s.path === "/healthz")).toBe(true);
});

test("a session that is over starts again for the same customer", async ({ page }) => {
  await mockApi(page, { turns: [{ status: 404, body: { error: "session_gone", message: "This session has ended. Please start again." } }] });
  await start(page);
  await say(page, DEMO);
  await page.getByRole("button", { name: "Start again" }).click();
  await expect(page.locator(".reply")).toHaveText("Namaste Rohan ji! Hamesha wali Maggi Noodles doon, ya kuch aur?");
});

test("offline is said, and M shows the calls but not while typing", async ({ page, context }) => {
  await mockApi(page);
  await start(page);
  await page.keyboard.press("m");
  await expect(page.getByLabel("Type the order")).toHaveValue("m");
  await page.keyboard.press("Escape");
  await page.keyboard.press("m");
  await expect(page.getByLabel("MCP calls")).toBeVisible();
  await context.setOffline(true);
  await expect(page.getByText("No internet right now")).toBeVisible();
});

test("reset asks for the key once, and keeps it nowhere but in memory", async ({ page }) => {
  await mockApi(page);
  await start(page);
  const open = async () => {
    await page.getByRole("button", { name: "Settings" }).click();
    await page.getByRole("button", { name: "Reset demo" }).click();
  };
  await open();
  await expect(page.getByLabel("Demo key")).toBeFocused();
  await page.keyboard.type("wrong");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alert")).toHaveText("Wrong or missing key.");
  await page.getByLabel("Demo key").fill("test-key");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Who's at the counter?")).toBeVisible();
  await open();
  await expect(page.getByLabel("Demo key")).toHaveCount(0);
  expect(await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie]))).not.toContain("test-key");
});

test("with reduced motion the bill is complete at once", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await mockApi(page);
  await start(page);
  await say(page, DEMO);
  await expect(page.getByText("Amul khatam, isliye")).toBeVisible({ timeout: 700 });
});

for (const [width, height] of [[1024, 768], [820, 1180], [1920, 1080], [360, 640]]) {
  test(`other screens: ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await mockApi(page);
    await start(page);
    await say(page, DEMO);
    await expect(page.getByText("Amul khatam, isliye")).toBeVisible();
    await page.waitForTimeout(900);
    await page.screenshot({ path: `e2e/shots/other-${width}.png` });
    expect(await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight])).toEqual([width, height]);
  });
}

test("the store page works by clicking alone, with the voice off and no customer chosen", async ({ page }) => {
  const mock = await openStore(page);
  await expect(page.locator(".huge")).toHaveText("₹411");
  await expect(page.locator(".order")).toContainText("Maggi 2-Minute Noodles 70g3 in stock");
  await expect(page.locator(".lost")).toContainText("Amul Taaza Milk 500ml");
  await expect(page.locator(".lost")).toContainText("Colgate7 times");
  // A message: opens WhatsApp without a number, then it is marked as sent
  const messages = page.locator(".messages .message");
  await expect(messages).toHaveCount(2);
  expect(await messages.first().getByRole("link", { name: "Open in WhatsApp" }).getAttribute("href")).toMatch(/^https:\/\/wa\.me\/\?text=/);
  await messages.first().getByRole("button", { name: "Mark as sent" }).click();
  await expect(messages).toHaveCount(1);
  expect(mock.seen.some((s) => s.path === "/api/session")).toBe(false); // none of this needs one
  await page.getByRole("tab", { name: "Reorders" }).click();
  await expect(page.getByRole("tabpanel").getByRole("button", { name: "Mark as sent" })).toHaveCount(1);
  await page.getByRole("tab", { name: "Bills" }).click();
  await page.getByRole("button", { name: /Rohan Sharma/ }).first().click();
  await expect(page.getByRole("tabpanel")).toContainText("2 x Maggi 2-Minute Noodles 70g");
  await page.getByRole("tab", { name: "Customers" }).click();
  await expect(page.getByRole("tabpanel")).toContainText("5 visits");
  await page.getByRole("button", { name: "How is this calculated? Average bill" }).click();
  await expect(page.getByText("divided by the number of bills")).toBeVisible();
});

test("an example question: a session for nobody, the answer, and its place marked for two seconds", async ({ page }) => {
  const mock = await openStore(page, { turns: [{ body: recorded.store.requests }] });
  await page.getByRole("button", { name: "Log kya maang rahe hain?" }).click();
  await expect(page.getByText("Is hafte Colgate 7 baar maanga gaya")).toBeVisible();
  await expect(page.locator(".lost.marked")).toBeInViewport();
  await expect(page.locator(".marked")).toHaveCount(0, { timeout: 3500 });
  expect(mock.seen.filter((s) => s.body).map((s) => [s.path, s.body.customer_id ?? s.body.event ?? s.body.text])).toEqual(
    [["/api/session", 0], ["/api/tap", "view_opened"], ["/api/turn", "Log kya maang rahe hain?"]]);
  expect(mock.seen.filter((s) => s.path === "/api/store").length).toBeGreaterThan(1); // new numbers with the answer
  await page.getByRole("button", { name: "Counter", exact: true }).click();
  await expect(page.getByText("Who's at the counter?")).toBeVisible();
});

test("a question in the middle of an order: the bill is still there afterwards", async ({ page }) => {
  await mockApi(page, { turns: [{ body: recorded.order }, { body: recorded.store.sales }], tap: () => ({ body: { actions: [] } }) });
  await start(page);
  await say(page, DEMO);
  await page.getByRole("button", { name: "Confirm ₹85" }).waitFor();
  await say(page, "Aaj kitna bika?");
  await expect(page.getByText("Maggi sabse zyada biki")).toBeVisible();
  await expect(page.locator(".sales.marked")).toBeVisible();
  await page.getByRole("button", { name: "Counter", exact: true }).click();
  await expect(page.getByRole("button", { name: "Confirm ₹85" })).toBeVisible();
});

test("the owner's session has ended: Start again, and the next question works", async ({ page }) => {
  const gone = { status: 404, body: { error: "session_gone", message: "This session has ended. Please start again." } };
  const mock = await openStore(page, { turns: [gone, { body: recorded.store.sales }] });
  await say(page, "Aaj kitna bika?", "Type a question");
  await page.getByRole("button", { name: "Start again" }).click();
  await expect(page.getByText("Dukaan ke baare mein poochiye")).toBeVisible();
  await say(page, "Aaj kitna bika?", "Type a question");
  await expect(page.getByText("Maggi sabse zyada biki")).toBeVisible();
  expect(mock.seen.filter((s) => s.path === "/api/session")).toHaveLength(2);
});

test("the menu: open for somebody new, by button for a regular, and an item from it goes on the bill", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  await page.getByRole("button", { name: /New customer/ }).click();
  const menu = page.getByRole("group", { name: "Everything in the shop" });
  await expect(menu.getByRole("heading")).toHaveText(["Milk & bread", "Noodles & snacks", "Biscuits", "Tea & sugar", "Atta & dal", "Oil", "Soap"]);
  await expect(menu.getByRole("listitem")).toHaveCount(34);
  await page.getByRole("button", { name: "Biscuits", exact: true }).click();
  await expect(menu.getByRole("heading")).toHaveText(["Biscuits"]);
  await page.getByRole("button", { name: "Band karein" }).click();
  await expect(menu).toHaveCount(0);
  await page.getByRole("button", { name: "Change customer" }).click();
  await page.getByRole("button", { name: /Rohan Sharma/ }).click();
  await expect(menu).toHaveCount(0);
  await page.getByRole("button", { name: "Poora saamaan dekhein (34)" }).click();
  await expect(menu).toBeVisible();
});

test("her cursor goes to what she fetches and then to the total, and leaves when the customer touches the page", async ({ page }) => {
  await mockApi(page);
  await start(page);
  await say(page, DEMO);
  const cursor = page.locator(".pointer");
  await expect(cursor).toBeVisible();
  await expect(cursor).toHaveText("Ananya");
  await page.mouse.click(5, 5);
  await expect(cursor).toHaveCount(0);
});

test("on a phone the menu gives way to the bill when she has put something on it", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockApi(page);
  await start(page);
  await page.getByRole("button", { name: "Poora saamaan dekhein (34)" }).click();
  const menu = page.getByRole("group", { name: "Everything in the shop" });
  await expect(menu).toBeVisible();
  await say(page, DEMO);
  await expect(menu).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Confirm ₹85" })).toBeVisible();
});
