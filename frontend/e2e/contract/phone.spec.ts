import { expect, test, type Page } from "@playwright/test";
import { SCREENS, type Card, type Tap } from "../../src/ng/phone/screens";
import { app, item, liveEvents } from "./kit";
import { withOneOffPending, withScopes } from "./mocks/fixtures";

/**
 * The phone: every screen whose taps need seeded data (a card, a row) is reached by tapping from the board.
 * The list is `src/ng/phone/screens.ts`; the vitest walk (`src/ng/phone/reach.test.tsx`) covers the screens
 * that need no data.
 */

/** A board card is found by the bead of the board fixture it stands for. */
const CARD: Record<Card, string> = { running: "kraft-91bc", capped: "kraft-7d21", gate: "kraft-cb59", escalated: "kraft-2c77" };

/** The data a screen needs beyond the default seed, by the name its entry gives it. */
const SEED = { scopes: withScopes };

async function tap(p: Page, t: Tap) {
  if ("role" in t) return void (await p.getByRole(t.role, { name: new RegExp(t.name, "i") }).first().click());
  const loc = t.card ? p.locator(t.css).filter({ hasText: CARD[t.card] }) : p.locator(t.css);
  await loc.first().click();
}

for (const s of SCREENS.filter((s) => s.data)) {
  test(`phone: ${s.id} is reached by tapping from the board`, async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await app(page, "/", { noShell: true, mock: { harnesses: "floor", ngLibrary: "draft" }, tweak: s.seed && SEED[s.seed] });
    for (const t of s.taps) await tap(page, t);
    const want = new RegExp(`^${s.route.replace(/:[^/]+/g, "[^/]+")}/?$`);
    await expect.poll(() => new URL(page.url()).pathname, { timeout: 6000 }).toMatch(want);
    if (s.query) await expect.poll(() => new URL(page.url()).searchParams.has(s.query!), { timeout: 6000 }).toBe(true);
    await expect(page.locator("main h1").first()).toBeVisible();
    if (s.heading) await expect(page.getByRole("heading", { level: 1, name: s.heading })).toBeVisible();
  });
}

test("phone: an agent's ask is a card that opens a full-screen sheet with the arguments and the two answers [5-3]", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const live = liveEvents();
  const S = await app(page, item("failed", "?chat=1"), { noShell: true, routes: live.routes });
  const id = S.ng.failed;
  const chat = page.getByRole("region", { name: "Agent chat" });
  await chat.getByLabel("Message to the agent").fill("run the tests KRAFT_ASK");
  await chat.getByRole("button", { name: "Send", exact: true }).click();
  await expect.poll(() => S.bundles[id].events.some((e) => e.type === "agent_asking")).toBe(true);
  const seen = live.feed(S, id);
  const toast = page.locator(".ph-toast").filter({ hasText: "The agent is asking you" });
  // On the chat screen the toast steps aside; Back to the item brings it, and it opens the chat again.
  await expect(toast).toHaveCount(0);
  await page.locator(".ph-back").click();
  await expect(toast).toBeVisible();
  await toast.getByRole("button", { name: "Open the chat" }).click();
  await expect(toast).toHaveCount(0);
  await chat.getByRole("button", { name: "Review and answer" }).click();
  const sheet = page.getByRole("dialog", { name: "Request to use Bash" });
  await expect(sheet.getByLabel("Arguments")).toContainText("just test tests/search");
  const box = await sheet.boundingBox();
  expect(box?.width).toBeGreaterThanOrEqual(389);
  expect(box?.height).toBeGreaterThanOrEqual(843);
  await sheet.getByRole("button", { name: "Deny" }).click();
  await expect(sheet).toHaveCount(0);
  await expect(chat.getByRole("article", { name: "Request to use Bash" })).toContainText("Denied by this device");
  live.feed(S, id, seen);
  await expect(toast).toHaveCount(0);
});

test("phone: resizing to a desktop window swaps the app and keeps the node open, and back", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await app(page, item("running", "/nodes/verification"), { noShell: true });
  const at = () => new URL(page.url()).pathname;
  await expect(page.locator(".ph-strip")).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(page.locator(".ng-sidebar")).toBeVisible({ timeout: 8000 });
  expect(at()).toMatch(/nodes\/verification$/);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator(".ph-strip")).toBeVisible({ timeout: 8000 });
  expect(at()).toMatch(/nodes\/verification$/);
});

test("phone: Start on an item with unapproved custom content opens a sheet that shows it in full, and Approve and start posts the digest and the phone door", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await app(page, item("paused"), { noShell: true, tweak: withOneOffPending });
  const approve = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/one-off/approve"));
  await page.getByRole("button", { name: "Start", exact: true }).click();
  const sheet = page.getByRole("dialog", { name: "Approve this chain, then start?" });
  await expect(sheet.getByText("run k6").first()).toBeVisible();
  const resumed = page.waitForRequest((r) => r.method() === "POST" && r.url().includes("/resume"));
  await sheet.getByRole("button", { name: "Approve and start" }).click();
  expect((await approve).postDataJSON()).toEqual({ digest: "0".repeat(64), door: "phone" });
  await resumed;
});
