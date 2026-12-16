import { afterEach, describe, expect, it, vi } from "vitest";
import { answerable, countdown, decidedWord } from "./ask";
import { deviceId } from "./device";
import { ask } from "./testkit";

afterEach(() => { vi.restoreAllMocks(); localStorage.clear(); });

describe("this browser's id", () => {
  it("is made once and the same on every read, even after the page forgets it", () => {
    const first = deviceId();
    expect(first).toMatch(/^[A-Za-z0-9._-]{8,64}$/);
    expect(deviceId()).toBe(first);
    expect(localStorage.getItem("kraft.ng.device")).toBe(first);
  });
  it("is stable within the page where storage is closed (a private window)", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new DOMException("denied", "SecurityError"); });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("denied", "SecurityError"); });
    const first = deviceId();
    expect(first).toMatch(/^[A-Za-z0-9._-]{8,64}$/);
    expect(deviceId()).toBe(first);
  });
  it("is the stored one when another tab of the browser already made it", () => {
    localStorage.setItem("kraft.ng.device", "kept-by-a-tab-1");
    expect(deviceId()).toBe("kept-by-a-tab-1");
  });
});

describe("a card's clock", () => {
  const at = Date.parse("2026-12-15T09:00:00Z");
  it.each([
    ["five minutes", "2026-12-15T09:05:00Z", "5:00"],
    ["a part of a second counts up", "2026-12-15T09:00:59.5Z", "1:00"],
    ["ten seconds", "2026-12-15T09:00:10Z", "0:10"],
    ["past", "2026-12-15T08:59:00Z", "0:00"],
  ])("reads %s", (_n, expires, want) => expect(countdown(expires, at)).toBe(want));

  it("takes an answer only while pending and in time", () => {
    expect(answerable(ask({ expires_at: "2026-12-15T09:00:01Z" }), at)).toBe(true);
    expect(answerable(ask({ expires_at: "2026-12-15T09:00:00Z" }), at)).toBe(false);
    expect(answerable(ask({ state: "allowed", expires_at: "2026-12-15T09:05:00Z" }), at)).toBe(false);
  });

  it("names the other device and not this one", () => {
    const a = ask({ state: "allowed", decided_by: "person", device: "other-device-1" });
    expect(decidedWord(a, "my-device-1", at)).toBe("Allowed once by another device");
    expect(decidedWord(a, "other-device-1", at)).toBe("Allowed once by this device");
  });
});
