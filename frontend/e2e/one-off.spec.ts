import type { Page } from "@playwright/test";
import { connectRepo, expect, REPO, status, test } from "./fixtures";
import { scaledTimeout } from "../e2e-timing";

// Waits that sit behind a server round trip (a list read, a review read, a
// debounced dry-run POST) get this budget, not the bare 5 s expect default.
const AFTER_ROUND_TRIP = scaledTimeout(30_000);
// The slow variants delay the server's answer by this much. Scaled with the 5 s
// expect default and AFTER_ROUND_TRIP, so 5 < 8 < 30 holds at every scale.
const SLOW_MS = scaledTimeout(8_000);

// Delay every request `match` accepts by SLOW_MS and count them. A predicate on
// pathname, not a glob: the board list carries a query string.
async function delayMatching(page: Page, match: (url: URL, method: string) => boolean): Promise<{ hits: number }> {
  const seen = { hits: 0 };
  await page.route(
    // Playwright's URL predicate has no method; the handler re-checks the real one.
    (url) => match(url, "GET"),
    async (route) => {
      if (!match(new URL(route.request().url()), route.request().method())) return route.continue();
      seen.hits += 1;
      await new Promise((r) => setTimeout(r, SLOW_MS));
      await route.continue().catch(() => {});
    },
  );
  return seen;
}

// A chain written for one item only: designed on the new-item page, read and
// approved before the item is filed. Its Start review is walked below.

for (const slow of [false, true]) {
  const variant = slow ? "slow" : "idle";
  test(`design a one-off chain on the new-item page, approve it and create the item [${variant}]`, async ({ page }) => {
    await connectRepo(page, REPO);
    await page.goto(`/work-items/new?${new URLSearchParams({ repo: REPO, chain: "quick-task", title: `ui one-off design ${variant}` })}`);
    await page.getByRole("button", { name: /^quick-task/ }).click();
    await page.getByRole("menuitem", { name: "Customise for this item" }).click();
    await expect(page.getByRole("button", { name: /^one-off · extends quick-task/ })).toBeVisible();

    await page.locator(".seam").first().click();
    await page.getByRole("menuitem", { name: /Custom agent node/ }).click();
    await page.getByRole("textbox", { name: "Node id" }).fill("load_test");
    await page.getByRole("textbox", { name: "Prompt" }).fill("run k6 against staging");
    await page.getByRole("button", { name: "Create & open →" }).click();
    await expect(page.locator(".graph-node.one-off-custom")).toHaveCount(1, { timeout: AFTER_ROUND_TRIP });

    await page.getByRole("button", { name: "Create paused" }).click();
    const review = page.getByRole("dialog", { name: /Approve this chain/ });
    await expect(review.getByText("run k6 against staging")).toBeVisible({ timeout: AFTER_ROUND_TRIP });
    // The page also POSTs a debounced dry-run preview to /api/work-items?dry_run=1
    // whenever the chain changes. It carries one_off_chain but never approve_one_off,
    // so match only the real create, or this races the preview under load.
    const sent = page.waitForRequest((r) => {
      const u = new URL(r.url());
      return r.method() === "POST" && u.pathname === "/api/work-items" && !u.searchParams.has("dry_run");
    });
    // The slow variant delays the board list read bootstrap() makes after the
    // create returns, and nothing else: the gap between the 201 and the navigate.
    const delayed = slow ? await delayMatching(page, (u, method) => u.pathname === "/api/work-items" && method === "GET") : { hits: 0 };
    await review.getByRole("button", { name: "Approve and create" }).click();
    const body = (await sent).postDataJSON();
    expect(body.approve_one_off).toMatch(/^[0-9a-f]{64}$/);
    expect(body.one_off_chain).toContain("load_test");
    expect(body.chain_template).toBeUndefined();

    await expect(page).toHaveURL(/\/\?sel=/, { timeout: AFTER_ROUND_TRIP });
    // The delay really fired, or the route stopped matching and this proves nothing.
    if (slow) expect(delayed.hits).toBeGreaterThanOrEqual(1);
    const id = new URL(page.url()).searchParams.get("sel")!;
    const item = await (await page.request.get(`/api/work-items/${id}`)).json();
    expect(item.one_off).toMatchObject({ extends: "quick-task", needs_review: false });
  });
}

for (const slow of [false, true]) {
  const variant = slow ? "slow" : "idle";
  test(`Start reads a one-off chain's custom content first, and Approve and start runs it [${variant}]`, async ({ page }) => {
    await connectRepo(page, REPO);
    const text = "id: one-off\nextends: quick-task\nadd:\n  - after: implementation\n    node:\n      id: load_test\n      kind: exec\n      tasks:\n        - id: run\n          kind: agent\n          harness: claude\n          prompt: run k6 against staging\n";
    const made = await page.request.post("/api/work-items", { data: { title: `ui one-off start ${variant}`, repo: REPO, one_off_chain: text, autostart: false } });
    expect(made.status()).toBe(201);
    const id = (await made.json()).id;
    // Nobody approved it: the server will not start it, and the page says so by reading it first.
    expect((await page.request.post(`/api/work-items/${id}/resume`, { data: {} })).status()).toBe(409);

    // page.request does not pass through page routes, so the create above is not delayed.
    // The slow variant delays only the review read, GET /api/work-items/{id}/one-off.
    const delayed = slow ? await delayMatching(page, (u, method) => u.pathname === `/api/work-items/${id}/one-off` && method === "GET") : { hits: 0 };
    await page.goto(`/work-items/${id}`);
    await page.getByRole("banner").getByRole("button", { name: "Start" }).click();
    const review = page.getByRole("dialog", { name: /Approve this chain, then start/ });
    await expect(review.getByText("custom content")).toBeVisible({ timeout: AFTER_ROUND_TRIP });
    if (slow) expect(delayed.hits).toBeGreaterThanOrEqual(1);
    await expect(review.getByText(/run k6 against staging/)).toBeVisible({ timeout: AFTER_ROUND_TRIP });
    await review.getByRole("button", { name: "Approve and start" }).click();
    await expect(status(page, "DONE")).toBeVisible({ timeout: scaledTimeout(90_000) });
    const item = await (await page.request.get(`/api/work-items/${id}`)).json();
    expect(item.one_off.approval).toMatchObject({ by: "human", door: "web" });
  });
}
