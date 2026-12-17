import { expect, type Page } from "@playwright/test";
import type { Scenario } from "./mocks/fixtures";
import { withBeads, withCapLimit, withFailedTests, withFixRoundOutcome, withOneOffPending, withScopes, withStop, withTestResult } from "./mocks/fixtures";
import { app, away, contract, dragPaneEdge, focusedName, item, liveEvents, pause, type Row } from "./kit";

/** The item page: the side pane, the header's card menu, the log viewer, the chain graph, a gate's pane, and what a stop says. */

/** A row of the header's ⋮: where a state whose banner or card carries its action keeps Talk to the agent, Mark complete… and Cancel…. */
const fromKebab = async (p: Page, row: RegExp) => {
  await p.getByRole("button", { name: "Item menu" }).click(); await pause(p, 300);
  await p.getByRole("menuitem", { name: row }).click();
};

const appLog = async (p: Page, data: "default" | "long" = "default", sel = "verification.review.code_review") => {
  await app(p, item("running", `/nodes/verification?sel=${sel}&tab=log`), { data, ready: (pg) => pg.getByLabel("Log lines").first().waitFor() });
  return p.getByLabel("Log lines").first();
};
/** The log's scroll box: the lines' own element or the nearest ancestor that scrolls (the pre can grow and leave the scrolling to its pane). `to` scrolls it there first. */
const scrollerOf = (l: ReturnType<Page["locator"]>, to?: number) => l.evaluate((el, to) => {
  let n: HTMLElement | null = el as HTMLElement;
  while (n && !(n.scrollHeight > n.clientHeight + 2 && /auto|scroll/.test(getComputedStyle(n).overflowY))) n = n.parentElement;
  const box = n ?? (el as HTMLElement);
  if (to !== undefined) { box.scrollTop = to; box.dispatchEvent(new Event("scroll")); }
  return { top: Math.round(box.scrollTop), client: box.clientHeight, height: box.scrollHeight, cls: box.className };
}, to);

const appPoint = (loc: ReturnType<Page["locator"]>) => loc.evaluateAll((els) => {
  for (const el of els) {
    const r = el.getBoundingClientRect();
    const x = Math.round(r.x + r.width / 2), y = Math.round(r.y + r.height / 2);
    if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;
    const hit = document.elementFromPoint(x, y);
    if (hit && el.contains(hit)) return { x, y, label: el.getAttribute("aria-label") };
  }
  return null;
});
/** What the page shows as selected: the URL and the number of selected-looking elements. */
const selection = (p: Page) => p.evaluate(() => ({ url: location.pathname + location.search, selected: document.querySelectorAll('[aria-pressed="true"].graph-node, .graph-node.is-selected, .graph-node[aria-current], .strip-node.is-selected, [data-selected="true"]').length }));

async function clickNodeByMouse(p: Page, nodes: ReturnType<Page["locator"]>) {
  const before = await selection(p);
  const pt = await appPoint(nodes);
  expect(pt, "a node whose centre is visible and not covered").not.toBeNull();
  await p.mouse.click(pt!.x, pt!.y); await pause(p, 600);
  const after = await selection(p);
  expect(JSON.stringify(after), `clicking "${pt!.label}" at ${pt!.x},${pt!.y} changed nothing`).not.toBe(JSON.stringify(before));
}

const ROWS: Row[] = [
  // Work item
  {
    name: "work item: Esc from the page collapses the side pane",
    run: async (p) => { await app(p, item("running")); const b = p.getByRole("button", { name: "Collapse pane" }); await expect(b).toBeVisible(); await p.locator("main h1").first().click(); await p.keyboard.press("Escape"); await pause(p); await expect(b).toBeHidden(); },
  },
  {
    name: "work item: Esc in a node view, pane closed, goes back to the chain",
    run: async (p) => { await app(p, item("running", "/nodes/verification")); await p.getByRole("button", { name: "Collapse pane" }).click(); await pause(p); await p.keyboard.press("Escape"); await pause(p); expect(p.url()).not.toContain("/nodes/"); },
  },
  {
    name: "work item: the side pane's width, once dragged, persists across a reload",
    run: async (p) => { await app(p, item("running")); const h = p.getByRole("separator", { name: "Resize pane" }); const [x0, x1, x2] = await dragPaneEdge(p, h, async () => { await p.reload(); await p.locator("main h1").first().waitFor(); await pause(p); }); expect(x1).toBeLessThan(x0 - 40); expect(Math.abs(x2 - x1)).toBeLessThan(4); },
  },

  {
    name: "item header: a renamed title saves on blur [decided]",
    run: async (p) => {
      let body: any = null;
      await app(p, item("running"), { routes: (pg) => pg.route(/\/api\/work-items\/[0-9a-f]+$/, async (r) => { if (r.request().method() === "PATCH") { body = r.request().postDataJSON(); return r.fulfill({ status: 200, contentType: "application/json", body: "{}" }); } return r.fallback(); }) });
      await p.locator(".item-title-btn").click(); const box = p.getByRole("textbox", { name: "Title" }); await expect(box).toBeFocused({ timeout: 2000 });
      await box.fill("Renamed by the sweep"); await p.mouse.click(700, 500); await pause(p);
      await expect(box).toBeHidden(); expect(body?.title).toBe("Renamed by the sweep");
    },
  },
  ...(["Pause", "Mark complete", "Cancel"] as const).map((act): Row => ({
    name: `item header: ${act} opens as a card anchored under the main button, not a modal [decided]`,
    run: async (p) => {
      await app(p, item("running"));
      const main = (await p.locator(".item-main").boundingBox())!;
      await p.locator(".item-main-action").hover(); await pause(p, 400); await p.getByRole("menuitem", { name: new RegExp(`^${act}`) }).click();
      await pause(p, 400);
      const card = p.getByRole("dialog").last(); await expect(card).toBeVisible();
      expect(await card.getAttribute("aria-modal"), "a card, not a modal").not.toBe("true");
      const b = (await card.boundingBox())!;
      expect(b.y, "just under the main button").toBeGreaterThan(main.y + main.height - 2); expect(b.y).toBeLessThan(main.y + main.height + 24);
      expect(b.width).toBeGreaterThan(330); expect(b.width).toBeLessThan(390);
      expect(await p.locator(".dialog-backdrop, [class*=scrim]").filter({ visible: true }).count(), "no backdrop").toBe(0);
    },
  })),
  {
    name: "item header: one main button; hover opens its menu over it, leaving closes it [decided]",
    run: async (p) => { await app(p, item("running")); const btn = (await p.locator(".item-main").boundingBox())!; expect(btn.width).toBeGreaterThanOrEqual(118); await p.locator(".item-main-action").hover(); await pause(p, 400); const menu = p.getByRole("menu", { name: "Item actions" }); await expect(menu).toBeVisible(); const m = (await menu.boundingBox())!; expect(Math.abs(m.y - btn.y)).toBeLessThan(4); expect(Math.abs(m.width - btn.width)).toBeLessThan(4); await away(p); await expect(menu).toBeHidden(); },
  },
  {
    name: "item header: clicking ▾ opens the menu; clicking the label runs the action [decided]",
    run: async (p) => { await app(p, item("running")); await p.getByRole("button", { name: "More actions" }).click({ force: true }); await pause(p, 300); await expect(p.getByRole("menu", { name: "Item actions" })).toBeVisible(); await expect(p.getByRole("menuitem", { name: /^Mark complete/ })).toBeVisible(); await app(p, item("running")); await p.locator(".item-main-action").click(); await pause(p, 400); await expect(p.getByRole("dialog", { name: "Pause this item?" })).toBeVisible(); },
  },
  {
    name: "item header: a running item's menu has no Talk to the agent (the server refuses it); a failed item's has it [decided]",
    run: async (p) => {
      await app(p, item("running")); await p.locator(".item-main-action").hover(); await pause(p, 400);
      await expect(p.getByRole("menuitem", { name: /^Mark complete/ })).toBeVisible();
      await expect(p.getByRole("menuitem", { name: "Talk to the agent" })).toHaveCount(0);
      await app(p, item("failed")); await p.getByRole("button", { name: "Item menu" }).click(); await pause(p, 400);
      await expect(p.getByRole("menuitem", { name: "Talk to the agent" })).toBeVisible();
    },
  },
  {
    name: "item header: Talk to the agent opens the chat column beside the chain, no card",
    run: async (p) => {
      // A failed item's Retry is the card's, so its header has no main button: Talk to the agent is in the ⋮.
      await app(p, item("failed"));
      await fromKebab(p, /^Talk to the agent$/); await pause(p, 400);
      const chat = p.getByRole("region", { name: "Agent chat" });
      await expect(chat).toBeVisible();
      await expect(chat.getByRole("log", { name: "Conversation" })).toContainText("Auto-escalated");
      await expect(p.getByRole("dialog")).toHaveCount(0);
      expect(new URL(p.url()).searchParams.get("chat")).toBe("1");
    },
  },
  {
    name: "item header: the diff line counts open review threads (H6)",
    run: async (p) => { await app(p, item("needs-gate")); await expect(p.getByText(/\d+ files? \+\d+ −\d+ · \d+ open threads?/).or(p.getByText(/\d+ open threads?/)).first()).toBeVisible({ timeout: 3000 }); },
  },

  // Logs viewer
  {
    name: "logs: a log opens scrolled to its newest line",
    run: async (p) => { const box = await appLog(p, "long"); await pause(p); const m = await scrollerOf(box); expect(m.height, "nothing scrolls").toBeGreaterThan(m.client); expect(m.top + m.client, JSON.stringify(m)).toBeGreaterThanOrEqual(m.height - 2); },
  },
  {
    name: "logs: scrolled up by the reader, a running log stays put when it is read again",
    run: async (p) => {
      // code_review is the running task, so Log.tsx reads its log again every 3s.
      const box = await appLog(p, "long");
      expect((await scrollerOf(box)).height).toBeGreaterThan((await scrollerOf(box)).client + 100);
      await scrollerOf(box, 0);
      await pause(p, 3600);
      expect((await scrollerOf(box)).top).toBeLessThan(20);
      expect(await box.evaluate((el) => el.scrollTop)).toBeLessThan(20);
    },
  },
  {
    name: "logs: full screen opens and Esc closes it",
    run: async (p) => { await appLog(p); await p.getByRole("button", { name: /full screen/ }).click(); await expect(p.getByRole("dialog")).toBeVisible(); await p.keyboard.press("Escape"); await pause(p); await expect(p.getByRole("dialog")).toBeHidden(); },
  },
  {
    name: "logs: full screen covers the whole viewport [decided]",
    run: async (p) => { await appLog(p); await p.getByRole("button", { name: /full screen/ }).click(); const b = (await p.getByRole("dialog").boundingBox())!; expect(b.x).toBeLessThanOrEqual(1); expect(b.y).toBeLessThanOrEqual(1); expect(b.width).toBeGreaterThanOrEqual(1278); expect(b.height).toBeGreaterThanOrEqual(798); const long = await p.getByRole("dialog").evaluate((el) => el.scrollWidth <= el.clientWidth + 1); expect(long, "nothing runs off the right edge").toBe(true); },
  },
  {
    name: "item: the ⋮ menu has no View run log [decided]",
    run: async (p) => { await app(p, item("running")); await p.getByRole("button", { name: "Item menu" }).click(); await pause(p, 300); await expect(p.getByRole("menuitem").first()).toBeVisible(); await expect(p.getByRole("menuitem", { name: /run log/i })).toHaveCount(0); },
  },
  {
    name: "logs: closing full screen returns focus to the full-screen button",
    run: async (p) => { await appLog(p); await p.getByRole("button", { name: /full screen/ }).click(); await expect(p.getByRole("dialog")).toBeVisible(); await p.keyboard.press("Escape"); await pause(p); expect(await focusedName(p)).toMatch(/full screen/); },
  },
  {
    name: "logs: a task that has not run shows a Log tab saying there is no log yet",
    run: async (p) => { await app(p, item("running", "/nodes/work_brief?sel=work_brief.main.author&tab=log")); await expect(p.getByRole("tab", { name: "Log" }).or(p.getByRole("button", { name: "Log", exact: true })).first()).toBeVisible({ timeout: 2000 }); await expect(p.getByText(/No log (yet|for this attempt)/)).toBeVisible(); },
  },

  {
    name: "gate: the gate pane offers Approve and Request changes side by side",
    run: async (p) => { await app(p, item("needs-gate", "/nodes/final_review")); await expect(p.getByRole("button", { name: /^Approve/ }).first()).toBeVisible(); await expect(p.getByRole("button", { name: /^Request changes/ }).first()).toBeVisible({ timeout: 2000 }); },
  },

  // V2.1
  {
    name: "chat: Send stays off until there is a message to send, and a message sent is the agent's next turn [V2.1]",
    run: async (p) => {
      await app(p, item("failed", "?chat=1"));
      const chat = p.getByRole("region", { name: "Agent chat" });
      const go = chat.getByRole("button", { name: "Send", exact: true });
      await expect(go).toBeDisabled({ timeout: 2000 });
      await chat.getByLabel("Message to the agent").fill("look at the race"); await pause(p, 300);
      await expect(go).toBeEnabled();
      await go.click();
      await expect(chat.getByRole("log", { name: "Conversation" })).toContainText("look at the race");
      await expect(chat.getByRole("button", { name: "Stop" }).first()).toBeVisible();
    },
  },
  {
    name: "chat: an agent's ask is a card with the arguments, a toast stays until it is answered, and the first answer settles it [5-3]",
    run: async (p) => {
      const live = liveEvents();
      const S = await app(p, item("failed", "?chat=1"), { routes: live.routes });
      const id = S.ng.failed;
      const chat = p.getByRole("region", { name: "Agent chat" });
      await chat.getByLabel("Message to the agent").fill("run the tests KRAFT_ASK");
      await chat.getByRole("button", { name: "Send", exact: true }).click();
      await expect.poll(() => S.bundles[id].events.some((e) => e.type === "agent_asking")).toBe(true);
      const seen = live.feed(S, id);
      const card = chat.getByRole("article", { name: "Request to use Bash" });
      await expect(card).toContainText("The agent asks to use Bash");
      // Only an ACP agent asks the person, so the chat names one.
      await expect(chat.locator(".chat-who")).toContainText("OpenCode (ACP)");
      await expect(card.getByLabel("Arguments")).toContainText("just test tests/search");
      // Asking: the draft is kept and Send is off. The chat is open, so no toast covers it.
      await chat.getByLabel("Message to the agent").fill("while I wait");
      await expect(chat.getByRole("button", { name: "Send", exact: true })).toBeDisabled();
      const toast = p.locator(".toast").filter({ hasText: "The agent is asking you" });
      await expect(toast).toHaveCount(0);
      // Closed, the toast is the way back: it has no dismiss and no timer, and opens the chat.
      await chat.getByRole("button", { name: "Close the chat" }).click();
      await expect(toast).toBeVisible();
      await expect(toast.getByRole("button", { name: "Dismiss" })).toHaveCount(0);
      await p.waitForTimeout(4500);
      await expect(toast).toBeVisible();
      await toast.getByRole("button", { name: "Open the chat" }).click();
      await expect(card).toBeVisible();
      await expect(toast).toHaveCount(0);
      await card.getByRole("button", { name: "Allow once" }).click();
      await expect(card).toContainText("Allowed once by this device");
      await expect(card.getByRole("button", { name: "Allow once" })).toHaveCount(0);
      live.feed(S, id, seen);
      await expect(chat.getByLabel("Message to the agent")).toHaveValue("while I wait");
    },
  },
  {
    name: "logs: source chips (sys, stdout, agent, tool), follow and copy head the log [V2.1]",
    run: async (p) => {
      await app(p, item("running", "/nodes/verification?sel=verification.review.code_review&tab=log"), { ready: (pg) => pg.getByLabel("Log lines").first().waitFor() });
      for (const c of ["sys", "stdout", "agent", "tool", "copy"]) await expect(p.getByRole("button", { name: c, exact: true }).first()).toBeVisible();
      await expect(p.getByText("follow", { exact: true }).first()).toBeVisible();
    },
  },

  {
    name: "graph: a mouse click on a visible node of the item page's chain selects it",
    run: async (p) => { await app(p, item("running")); await clickNodeByMouse(p, p.locator(".graph-node")); },
  },
  {
    name: "graph: a mouse click on a visible node of the Chains editor's canvas selects it",
    run: async (p) => { await app(p, "/templates/chains/default"); await pause(p, 600); await clickNodeByMouse(p, p.locator(".graph-node")); },
  },
  {
    name: "graph: a mouse click on a visible node of the new-item draft page selects it",
    run: async (p) => {
      await app(p, `/work-items/new?${new URLSearchParams({ repo: "/Users/dev/code/kraft-plugins", chain: "default", title: "Design the caching layer" })}`, { ready: (pg) => pg.getByText(/nodes run ·/).first().waitFor() });
      await pause(p, 500); await clickNodeByMouse(p, p.locator(".graph-node"));
    },
  },
  {
    name: "new item: Customize for this item draws a custom node with a dashed ring, and Approve and create sends the digest it was shown",
    run: async (p) => {
      await app(p, `/work-items/new?${new URLSearchParams({ repo: "/Users/dev/code/kraft-plugins", chain: "default", title: "Load test it" })}`, { ready: (pg) => pg.getByText(/nodes run ·/).first().waitFor() });
      await p.getByRole("button", { name: /^default/ }).click();
      await p.getByRole("menuitem", { name: "Customise for this item" }).click(); await pause(p, 800);
      await expect(p.getByRole("button", { name: /^one-off · extends default/ })).toBeVisible();
      await p.locator(".seam").first().click();
      await p.getByRole("menuitem", { name: /Custom agent node/ }).click();
      await p.getByRole("textbox", { name: "Node id" }).fill("load_test");
      await p.getByRole("textbox", { name: "Prompt" }).fill("run k6 against staging");
      await p.getByRole("button", { name: "Create & open →" }).click(); await pause(p, 800);
      await expect(p.locator(".graph-node.one-off-custom")).toHaveCount(1);
      await p.getByRole("button", { name: "Create paused" }).click();
      const dialog = p.getByRole("dialog", { name: /Approve this chain/ });
      await expect(dialog.getByText("run k6 against staging")).toBeVisible();
      const sent = p.waitForRequest((r) => r.method() === "POST" && new URL(r.url()).pathname === "/api/work-items" && !r.url().includes("dry_run"));
      await dialog.getByRole("button", { name: "Approve and create" }).click();
      const body = (await sent).postDataJSON();
      expect(body.approve_one_off).toBe("a".repeat(64));
      expect(body.chain_template).toBeUndefined();
      expect(body.one_off_chain).toContain("# add:load_test:");
    },
  },
  {
    name: "one-off chain: Start on an item with unapproved custom content reads it first, and Approve and start sends the digest it showed, then starts",
    run: async (p) => {
      await app(p, item("paused"), { tweak: withOneOffPending });
      const approve = p.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/one-off/approve"));
      await p.getByRole("banner").getByRole("button", { name: "Start" }).click();
      const dialog = p.getByRole("dialog", { name: /Approve this chain, then start/ });
      await expect(dialog.getByText("run k6").first()).toBeVisible();
      await expect(dialog.getByText("custom content")).toBeVisible();
      const resumed = p.waitForRequest((r) => r.method() === "POST" && r.url().includes("/resume"));
      await dialog.getByRole("button", { name: "Approve and start" }).click();
      expect((await approve).postDataJSON()).toEqual({ digest: "0".repeat(64), door: "web" });
      await resumed;
    },
  },
  {
    name: "gate: clicking a gate's auto_review opens its own task pane with attempts and Log, and no Skip or Retry",
    run: async (p) => {
      await app(p, item("needs-gate", "/nodes/final_review"));
      await p.getByRole("button", { name: /auto_review/ }).first().click(); await pause(p, 600);
      expect(p.url()).toContain("sel=final_review.auto_review");
      await expect(p.getByRole("tab", { name: "Log" }).first()).toBeVisible();
      await expect(p.getByRole("button", { name: /^(Skip|Retry)/ })).toHaveCount(0);
    },
  },
  // What a card or a stop says
  {
    name: "item header: Mark complete says what stops and what stays, and names beads only when the item has some [decided]",
    run: async (p) => {
      const open = async (tweak?: (S: Scenario) => void) => {
        await app(p, item("running"), { tweak }); await p.locator(".item-main-action").hover(); await pause(p, 400);
        await p.getByRole("menuitem", { name: /^Mark complete/ }).click(); await pause(p, 500);
        return p.getByRole("dialog").last();
      };
      const card = await open();
      await expect(card.locator("dt", { hasText: /^stops now$/ })).toBeVisible();
      await expect(card.locator("dt", { hasText: /^keeps$/ })).toBeVisible();
      await expect(card.locator("dt", { hasText: /^beads$/ })).toHaveCount(0);
      await expect((await open(withBeads("Kraft-1", "Kraft-2"))).locator("dd", { hasText: "2 stay open" })).toBeVisible();
    },
  },
  {
    name: "item page: a link opens a node on the pass it names, and the pickers keep the pass and the round in the address [decided]",
    run: async (p) => {
      const query = () => new URL(p.url()).search;
      // The node ran twice; a link from a phone names the earlier pass.
      await app(p, item("running", "/nodes/verification?pass=1"), { tweak: withScopes });
      await expect(p.getByRole("button", { name: /^pass 1 of 2$/ })).toBeVisible();
      await p.getByRole("button", { name: /latest ↩/ }).click();
      await expect(p.getByRole("button", { name: "pass 2 of 2 · latest" })).toBeVisible();
      expect(query()).toBe("");
      await p.getByRole("button", { name: /^round \d/ }).click();
      await p.getByRole("menuitemradio", { name: /^Round 1/ }).click();
      await expect.poll(query).toBe("?round=1");
      // Picking is not a step in history: Back leaves the node, it does not walk the picks.
      await p.goBack();
      await expect.poll(() => new URL(p.url()).pathname).not.toMatch(/nodes\/verification/);
    },
  },
  {
    name: "item page: a link opens a node on the round it names [decided]",
    run: async (p) => {
      await app(p, item("running", "/nodes/verification?round=1"), { tweak: withScopes });
      await expect(p.getByRole("button", { name: /^round 1( of \d+)?$/ })).toBeVisible();
      await p.getByRole("button", { name: /latest ↩/ }).click();
      await expect(p.getByRole("button", { name: /^round 2.* · latest$/ })).toBeVisible();
      expect(new URL(p.url()).search).toBe("");
    },
  },
  {
    name: "item page: Recent says whether a fix round committed a change [decided]",
    run: async (p) => {
      await app(p, item("running"), { tweak: withFixRoundOutcome(true) });
      await expect(p.getByText("fix loop round 2 · the fix committed a change")).toBeVisible();
      await app(p, item("running"), { tweak: withFixRoundOutcome(false) });
      await expect(p.getByText("fix loop round 2 · the fix changed nothing")).toBeVisible();
      await app(p, item("running"), { tweak: withFixRoundOutcome(undefined) });
      await expect(p.getByText(/^verification · fix loop round 2$/)).toBeVisible();
    },
  },
  {
    name: "item page: a finished item's Recent reads its gate and its end once each (CG-4)",
    run: async (p) => {
      await app(p, item("done"));
      // Four nodes ran after the gate (post_merge_ci's waits among them): its line is with the earlier ones.
      await p.getByRole("button", { name: /^Show \d+ earlier$/ }).click();
      await expect(p.getByText("approve final review · approved by you")).toBeVisible();
      await expect(p.getByText(/^approve final review finished/)).toHaveCount(0);
      await expect(p.getByText(/^post merge ci finished/)).toHaveCount(1);
    },
  },
  {
    name: "gate: the gate pane reports the test result, naming the red scopes [decided]",
    run: async (p) => {
      await app(p, item("needs-gate", "?sel=final_review"), { tweak: withTestResult(3, 0) });
      await expect(p.getByText("✓ 3 scopes")).toBeVisible();
      await app(p, item("needs-gate", "?sel=final_review"), { tweak: withTestResult(3, 1) });
      await expect(p.getByText(/✗ 1 of 3 scopes/)).toBeVisible();
      await expect(p.getByRole("link", { name: "tests/s0" })).toBeVisible();
    },
  },
  {
    name: "stop: a refused forge login says which command to run; a plain failure does not [decided]",
    run: async (p) => {
      await app(p, item("failed"), { tweak: withStop("infra", { cause: "forge_auth" }) });
      await expect(p.getByText("gh auth login")).toBeVisible();
      await expect(p.getByRole("button", { name: /^Retry/ }).first()).toBeVisible();
      await app(p, item("failed"), { tweak: withStop("infra", { cause: "stranded" }) });
      await expect(p.getByText("gh auth login")).toHaveCount(0);
    },
  },
  {
    name: "stop: the failed card says \"tests passing\" only when every scope passed [decided]",
    run: async (p) => {
      await app(p, item("failed"), { tweak: withFailedTests(3, 0) });
      await expect(p.getByText(/tests passing/)).toBeVisible();
      await app(p, item("failed"), { tweak: withFailedTests(3, 1) });
      await expect(p.getByText(/tests passing/)).toHaveCount(0);
    },
  },
  {
    name: "header: on a 1024px window a long repo and \"in your checkout\" never push the item's id out of the breadcrumb",
    run: async (p) => {
      await p.setViewportSize({ width: 1024, height: 768 });
      await app(p, (S) => `/work-items/${Object.values(S.bundles).find((b) => b.item.title.startsWith("Cache the search index in place"))!.item.id}`, { data: "long" });
      await expect(p.getByText("in your checkout")).toBeVisible();
      const id = p.getByRole("navigation", { name: "Breadcrumb" }).locator('[aria-current="page"]');
      await expect(id).toHaveText("kraft-e3c1");
      expect(await id.evaluate((el) => el.scrollWidth <= el.clientWidth), "the id is whole, not cut").toBe(true);
    },
  },
  {
    // An item-wide time cap: the one an item override raises, so the one whose stop names a limit.
    name: "stop: a time-capped item names its limit and offers Raise cap [decided]",
    run: async (p) => {
      let minutes = 0;
      await app(p, item("capped"), { tweak: (S) => { minutes = withCapLimit(S); } });
      await expect(p.getByText(`The work item hit its time cap of ${minutes} minutes.`)).toBeVisible();
      await expect(p.getByRole("button", { name: "Raise cap" }).first()).toBeVisible();
    },
  },
  {
    // A task's time cap: what the server answers names no limit, so there is nothing to raise here, only the config to open.
    name: "stop: a task's time cap names the task and offers Open config, not Raise cap",
    run: async (p) => {
      await app(p, item("capped"));
      await expect(p.getByText("`implementation.main.implement` hit its time cap of 120 minutes.")).toBeVisible();
      await expect(p.getByRole("button", { name: "Open config" }).first()).toBeVisible();
      await expect(p.getByRole("button", { name: "Raise cap" })).toHaveCount(0);
    },
  },
  {
    name: "time bar: drawn under the chain; moving it shows the past with no actions; Back to now returns; the row holds its height",
    run: async (p) => {
      await app(p, item("running"), { ready: (pg) => pg.getByRole("slider", { name: "Time bar" }).waitFor() });
      const bar = p.getByRole("slider", { name: "Time bar" });
      await expect(bar).toBeVisible();
      await expect(p.locator(".tb-seg").first()).toBeVisible();
      await expect(p.locator(".tb-fold")).toHaveCount(1);
      expect((await p.locator(".timebar").boundingBox())!.height).toBeLessThanOrEqual(90);
      await expect(p.getByRole("button", { name: "Pause" }).first()).toBeVisible();
      await bar.focus(); await p.keyboard.press("Home"); await pause(p, 300);
      await expect(p.getByText("You're looking at the past, so there are no actions here.")).toBeVisible();
      await expect(p.getByRole("button", { name: "Pause" })).toHaveCount(0);
      await p.getByRole("button", { name: "Back to now" }).click();
      await expect(bar).toBeFocused();
      await expect(p.getByRole("button", { name: "Back to now" })).toHaveCount(0);
      // A short window: no legend, the words in the tooltip, and the row is shorter.
      await p.setViewportSize({ width: 1280, height: 700 }); await pause(p, 300);
      await expect(p.locator(".timebar-legend")).toHaveCount(0);
      expect((await p.locator(".timebar").boundingBox())!.height).toBeLessThanOrEqual(48);
    },
  },
  {
    name: "time bar: in a node view the bar keeps its row and the canvas keeps its room",
    run: async (p) => {
      await app(p, item("running", "/nodes/verification"), { ready: (pg) => pg.getByRole("slider", { name: "Time bar" }).waitFor() });
      await expect(p.getByRole("slider", { name: "Time bar" })).toBeVisible();
      expect((await p.locator(".timebar").boundingBox())!.height).toBeLessThanOrEqual(90);
      expect((await p.locator(".item-area").boundingBox())!.height).toBeGreaterThanOrEqual(150);
      await p.setViewportSize({ width: 1280, height: 700 }); await pause(p, 300);
      expect((await p.locator(".timebar").boundingBox())!.height).toBeLessThanOrEqual(48);
      expect((await p.locator(".item-area").boundingBox())!.height).toBeGreaterThanOrEqual(150);
    },
  },
  {
    name: "time bar: following a node keeps focus on the slider so the next arrow still moves the bar",
    run: async (p) => {
      await app(p, item("running", "/nodes/verification"), { ready: (pg) => pg.getByRole("slider", { name: "Time bar" }).waitFor() });
      const bar = p.getByRole("slider", { name: "Time bar" });
      await bar.focus();
      await p.keyboard.press("Home"); await pause(p, 300);
      await expect(bar).toBeFocused();
      const first = p.url();
      await p.keyboard.press("ArrowRight"); await p.keyboard.press("ArrowRight"); await pause(p, 300);
      await expect(bar).toBeFocused();
      expect(p.url()).toMatch(/at=\d+/);
      expect(p.url()).not.toBe(first);
    },
  },
];

contract(ROWS);
