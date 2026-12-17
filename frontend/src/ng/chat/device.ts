/** This browser's id, for the record of who answered an ask: a uuid made once and kept in `localStorage`, so every tab
 *  of one browser is one device and a card can say "this device" or "another device". Not a secret and not a login. */
const KEY = "kraft.ng.device";

const fresh = () =>
  typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `d-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;

let held: string | null = null;

/** The id, made on first use. Where storage is closed (a private window), the id lasts as long as the page. */
export function deviceId(): string {
  try {
    const kept = localStorage.getItem(KEY);
    if (kept) return (held = kept);
    const id = held ?? fresh();
    localStorage.setItem(KEY, id);
    return (held = id);
  } catch {
    return (held ??= fresh());
  }
}
