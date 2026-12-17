import type { KraftEvent } from "./types";
import type { EventType } from "./types/vocab.generated";
import { withBase } from "./ng/base";

/** The states Kraft is blocked on a person. Anything else gets muted
 *  within a week, and a muted channel is the same as no channel. Shared
 *  between here and NotifyPage.tsx's webhook "what notifies" section. */
export const NOTIFY_EVENTS: { id: EventType; label: string; webhookOnly?: true }[] = [
  { id: "gate_requested", label: "a decision is waiting" },
  { id: "work_item_needs_human", label: "stopped — gate wait or cap breach" },
  { id: "work_item_storage_held", label: "held: worktrees over the storage limit" },
  // The chat's two: a link to them opens the chat, not the item (`CHAT_EVENTS`).
  { id: "agent_asking", label: "the agent is asking you" },
  { id: "agent_replied", label: "the agent replied" },
  // A page with no work item behind it: the webhook sends it, a browser alert has no item title to show.
  { id: "agent_role_requested", label: "an agent asks for a role", webhookOnly: true },
];
/** The events whose alert and webhook link open the item's chat. */
export const CHAT_EVENTS: readonly string[] = ["agent_asking", "agent_replied"];
/** The events a browser alerts for: every one but the webhook's own. */
export const BROWSER_EVENTS = NOTIFY_EVENTS.filter((e) => !e.webhookOnly);

const STORAGE_KEY = "kraft.browserNotify.enabled";

/** Per-device by design, not synced — someone with Kraft open on a phone
 *  and a laptop wants each device to independently notify only when *that*
 *  device's tab is hidden, not a shared on/off switch. */
export function isEnabled(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

export function setEnabled(next: boolean): void {
  try {
    localStorage.setItem(STORAGE_KEY, next ? "1" : "0");
  } catch {
    // A blocked or full store leaves the saved preference unchanged.
  }
}

const EVENTS_KEY = "kraft.browserNotify.events";

/** The events this browser alerts for: both until it is told otherwise, like its switch, kept in this browser only. */
export function enabledEvents(): string[] {
  try {
    const stored = JSON.parse(localStorage.getItem(EVENTS_KEY) ?? "null");
    if (Array.isArray(stored)) return BROWSER_EVENTS.map((e) => e.id).filter((id) => stored.includes(id));
  } catch {
    // An unreadable value is the default.
  }
  return BROWSER_EVENTS.map((e) => e.id);
}

export function setEvents(ids: string[]): void {
  try {
    localStorage.setItem(EVENTS_KEY, JSON.stringify(ids));
  } catch {
    // A blocked or full store leaves the saved preference unchanged.
  }
}

export async function requestPermission(): Promise<NotificationPermission> {
  if (typeof Notification === "undefined") return "denied";
  return Notification.requestPermission();
}

/** What a notification says for `event`: the work item's title over the event's own words. */
export function notificationText(event: { label: string }, title: string): { title: string; body: string } {
  return { title, body: event.label };
}

/** `family` is a slice's parent: alerts tagged with it replace one another, so one family event is one alert. A chat alert has a tag of its own, so it never replaces a stop's. */
export function maybeNotify(ev: KraftEvent, title: string, family?: string | null): void {
  if (!isEnabled()) return;
  if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
  if (!document.hidden) return;
  const event = BROWSER_EVENTS.find((e) => e.id === ev.type);
  if (!event || !enabledEvents().includes(event.id)) return;

  const text = notificationText(event, title);
  let n: Notification;
  try {
    n = new Notification(text.title, { body: text.body, tag: `${family ?? ev.work_item_id}${CHAT_EVENTS.includes(ev.type) ? ":chat" : ""}`, icon: withBase("/icon.svg") });
  } catch {
    // Some browsers expose Notification but refuse its constructor.
    return;
  }
  n.onclick = () => {
    window.focus();
    location.href = withBase(`/work-items/${ev.work_item_id}${CHAT_EVENTS.includes(ev.type) ? "?chat=1" : ""}`);
  };
}

const SERVER_KEY = "kraft.kraftDefault.notified";

/** Tell a hidden tab, once per drift signature, that Kraft's own chains need attention.
 *  A state the board already showed (it stores the same key) is not announced later. */
export function notifyServer(signature: string, count: number): void {
  if (!isEnabled()) return;
  if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
  if (!document.hidden) return;
  try {
    if (localStorage.getItem(SERVER_KEY) === signature) return;
    localStorage.setItem(SERVER_KEY, signature);
  } catch {
    return; // Without the store it cannot tell "once" from "every minute".
  }
  try {
    const n = new Notification("Kraft's own chains need attention", {
      body: `${count} item(s). Run kraft admin doctor.`,
      tag: "kraft-default",
      icon: withBase("/icon.svg"),
    });
    n.onclick = () => {
      window.focus();
      location.href = withBase("/");
    };
  } catch {
    // Some browsers expose Notification but refuse its constructor.
  }
}
