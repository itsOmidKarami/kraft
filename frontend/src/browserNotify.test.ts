import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { KraftEvent } from "./types";
import type { EventType } from "./types/vocab.generated";
import { enabledEvents, isEnabled, maybeNotify, requestPermission, setEnabled, setEvents } from "./browserNotify";

const ev = (type: EventType, over: Partial<KraftEvent> = {}): KraftEvent =>
  ({ seq: 1, work_item_id: "w1", type, payload: {}, created_at: "2026-09-14T00:00:00Z", ...over }) as KraftEvent;

class FakeNotification {
  static permission: NotificationPermission = "granted";
  static requestPermission = vi.fn(async () => FakeNotification.permission);
  static instances: FakeNotification[] = [];
  onclick: (() => void) | null = null;
  constructor(
    public title: string,
    public options: NotificationOptions,
  ) {
    FakeNotification.instances.push(this);
  }
}

beforeEach(() => {
  vi.unstubAllEnvs();
  localStorage.clear();
  FakeNotification.permission = "granted";
  FakeNotification.instances = [];
  FakeNotification.requestPermission.mockClear();
  vi.stubGlobal("Notification", FakeNotification as unknown as typeof Notification);
  Object.defineProperty(document, "hidden", { value: true, configurable: true });
});

const realLocation = window.location;
afterEach(() => {
  vi.restoreAllMocks();
  Object.defineProperty(window, "location", { value: realLocation, configurable: true });
});

describe("isEnabled/setEnabled", () => {
  it("defaults to disabled and persists via localStorage", () => {
    expect(isEnabled()).toBe(false);
    setEnabled(true);
    expect(isEnabled()).toBe(true);
    setEnabled(false);
    expect(isEnabled()).toBe(false);
  });

  it.each(["getter", "getItem"])("treats a blocked localStorage %s as disabled", (blocked) => {
    setEnabled(true);
    const fail = () => { throw new DOMException("Storage is blocked", "SecurityError"); };
    if (blocked === "getter") vi.spyOn(window, "localStorage", "get").mockImplementation(fail);
    else vi.spyOn(Storage.prototype, "getItem").mockImplementation(fail);

    expect(isEnabled()).toBe(false);
    maybeNotify(ev("gate_requested"), "My Item");
    expect(FakeNotification.instances).toHaveLength(0);
  });

  it.each([
    { name: "enable", write: () => setEnabled(true), key: "kraft.browserNotify.enabled", value: "1" },
    { name: "disable", write: () => setEnabled(false), key: "kraft.browserNotify.enabled", value: "0" },
    { name: "events", write: () => setEvents(["gate_requested"]), key: "kraft.browserNotify.events", value: '["gate_requested"]' },
  ])("ignores a failed $name write without changing stored preferences", ({ write, key, value }) => {
    const setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("Storage is full", "QuotaExceededError");
    });

    expect(write).not.toThrow();
    expect(setItem).toHaveBeenCalledWith(key, value);
    expect(localStorage.getItem(key)).toBeNull();
  });
});

describe("requestPermission", () => {
  it("delegates to Notification.requestPermission", async () => {
    await requestPermission();
    expect(FakeNotification.requestPermission).toHaveBeenCalled();
  });
});

describe("maybeNotify", () => {
  it("ignores a throwing Notification constructor", () => {
    setEnabled(true);
    const construct = vi.fn(function () { throw new TypeError("Illegal constructor"); });
    vi.stubGlobal("Notification", Object.assign(construct, { permission: "granted" }));

    expect(() => maybeNotify(ev("gate_requested"), "My Item")).not.toThrow();
    expect(construct).toHaveBeenCalledWith("My Item", {
      body: "a decision is waiting", tag: "w1", icon: "/icon.svg",
    });
    expect(FakeNotification.instances).toHaveLength(0);
  });

  it("no-ops when disabled", () => {
    setEnabled(false);
    maybeNotify(ev("gate_requested"), "My Item");
    expect(FakeNotification.instances).toHaveLength(0);
  });

  it("no-ops when the tab is visible", () => {
    setEnabled(true);
    Object.defineProperty(document, "hidden", { value: false, configurable: true });
    maybeNotify(ev("gate_requested"), "My Item");
    expect(FakeNotification.instances).toHaveLength(0);
  });

  it("no-ops when permission is not granted", () => {
    setEnabled(true);
    FakeNotification.permission = "denied";
    maybeNotify(ev("gate_requested"), "My Item");
    expect(FakeNotification.instances).toHaveLength(0);
  });

  it("no-ops for non-matching event types", () => {
    setEnabled(true);
    maybeNotify(ev("node_started"), "My Item");
    expect(FakeNotification.instances).toHaveLength(0);
  });

  it("fires for gate_requested when enabled, hidden, and granted", () => {
    setEnabled(true);
    maybeNotify(ev("gate_requested", { work_item_id: "w42" }), "My Item");
    expect(FakeNotification.instances).toHaveLength(1);
    const n = FakeNotification.instances[0];
    expect(n.title).toBe("My Item");
    expect(n.options.tag).toBe("w42");
    expect(n.options.body).toContain("decision is waiting");
    expect(n.options.icon).toBe("/icon.svg");
  });

  it.each([
    [undefined, "w42"],
    ["p1", "p1"],
  ])("tags a slice's alert with its parent, so its family's alerts replace one another (%s)", (family, tag) => {
    setEnabled(true);
    maybeNotify(ev("work_item_needs_human", { work_item_id: "w42" }), "My Item", family);
    expect(FakeNotification.instances[0].options.tag).toBe(tag);
  });

  it("names the icon under the base the app is served at (the docs demo's)", () => {
    vi.stubEnv("BASE_URL", "/next/demo/");
    setEnabled(true);
    maybeNotify(ev("gate_requested", { work_item_id: "w42" }), "My Item");
    expect(FakeNotification.instances[0].options.icon).toBe("/next/demo/icon.svg");
  });

  it("fires for work_item_needs_human", () => {
    setEnabled(true);
    maybeNotify(ev("work_item_needs_human"), "My Item");
    expect(FakeNotification.instances).toHaveLength(1);
  });

  it("alerts only for the events this browser keeps", () => {
    setEnabled(true);
    setEvents(["work_item_needs_human"]);
    maybeNotify(ev("gate_requested"), "My Item");
    expect(FakeNotification.instances).toHaveLength(0);
    maybeNotify(ev("work_item_needs_human"), "My Item");
    expect(FakeNotification.instances).toHaveLength(1);
  });
});

describe("the chat's events", () => {
  it.each([
    ["agent_asking", "the agent is asking you"],
    ["agent_replied", "the agent replied"],
  ] as const)("%s alerts by default and opens the chat, not the item", (type, body) => {
    setEnabled(true);
    maybeNotify(ev(type, { work_item_id: "w42" }), "My Item");
    expect(FakeNotification.instances).toHaveLength(1);
    const n = FakeNotification.instances[0];
    expect(n.options.body).toBe(body);
    expect(n.options.tag).toBe("w42:chat");
    const href = vi.fn();
    vi.stubGlobal("focus", vi.fn());
    Object.defineProperty(window, "location", { value: { set href(v: string) { href(v); } }, configurable: true });
    n.onclick?.();
    expect(href).toHaveBeenCalledWith("/work-items/w42?chat=1");
  });

  it("a stop's alert still opens the item", () => {
    setEnabled(true);
    maybeNotify(ev("gate_requested", { work_item_id: "w42" }), "My Item");
    const href = vi.fn();
    vi.stubGlobal("focus", vi.fn());
    Object.defineProperty(window, "location", { value: { set href(v: string) { href(v); } }, configurable: true });
    FakeNotification.instances[0].onclick?.();
    expect(href).toHaveBeenCalledWith("/work-items/w42");
  });

  it("can be switched off without touching the stops", () => {
    setEnabled(true);
    setEvents(["gate_requested"]);
    maybeNotify(ev("agent_asking"), "My Item");
    expect(FakeNotification.instances).toHaveLength(0);
  });
});

describe("enabledEvents", () => {
  it("is every event until set, and an unreadable value is the default", () => {
    expect(enabledEvents()).toEqual(["gate_requested", "work_item_needs_human", "work_item_storage_held", "agent_asking", "agent_replied"]);
    setEvents(["gate_requested"]);
    expect(enabledEvents()).toEqual(["gate_requested"]);
    localStorage.setItem("kraft.browserNotify.events", "{not json");
    expect(enabledEvents()).toEqual(["gate_requested", "work_item_needs_human", "work_item_storage_held", "agent_asking", "agent_replied"]);
  });
});
