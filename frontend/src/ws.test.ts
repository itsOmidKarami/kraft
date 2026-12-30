import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "./api";
import * as notify from "./browserNotify";
import { useStore } from "./store";
import { item } from "./testFixtures";
import { connectEvents } from "./ws";

class FakeWS {
  static instances: FakeWS[] = [];
  url: string;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  close = vi.fn();
  constructor(url: string) {
    this.url = url;
    FakeWS.instances.push(this);
  }
}

beforeEach(() => {
  FakeWS.instances = [];
  vi.stubGlobal("WebSocket", FakeWS as unknown as typeof WebSocket);
  vi.useFakeTimers();
  useStore.setState({ lastSeq: 3, connection: "connecting", loadError: null } as never);
});
afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("connectEvents", () => {
  it("connects with the current lastSeq and marks the connection open", () => {
    connectEvents();
    expect(FakeWS.instances[0].url).toContain("after_seq=3");
    FakeWS.instances[0].onopen!();
    expect(useStore.getState().connection).toBe("open");
  });

  it("after a failed first read, skips old stops but not new ones or ones missed on reconnect", async () => {
    const list = vi.spyOn(api, "listWorkItems")
      .mockRejectedValueOnce(new Error("offline"))
      .mockRejectedValueOnce(new Error("still offline"))
      .mockResolvedValue({ items: [], cursor: 12 });
    const alert = vi.spyOn(notify, "maybeNotify").mockImplementation(() => {});
    useStore.setState({ lastSeq: 0 });
    await expect(useStore.getState().bootstrap()).rejects.toThrow("offline");
    const stop = connectEvents();
    await vi.advanceTimersByTimeAsync(3000);

    const first = FakeWS.instances[0];
    expect(first.url).toContain("after_seq=12");
    expect(useStore.getState().connection).toBe("connecting");
    first.onopen!();
    const event = (seq: number) => ({
      data: JSON.stringify({ seq, type: "work_item_needs_human", work_item_id: "w1", payload: {}, created_at: "t" }),
    });
    first.onmessage!(event(13));
    expect(alert).toHaveBeenCalledTimes(1);

    // A later list failure must not reset the cursor on reconnect.
    useStore.setState({ loadError: "offline again" });
    first.onclose!();
    await vi.advanceTimersByTimeAsync(1000);
    const second = FakeWS.instances[1];
    expect(second.url).toContain("after_seq=13");
    second.onopen!();
    second.onmessage!(event(14));
    expect(alert).toHaveBeenCalledTimes(2);
    expect(list).toHaveBeenCalledTimes(3);
    stop();
  });

  it.each(["success", "failure", "disposal"])("ignores a stale initial read after %s", async (outcome) => {
    vi.spyOn(api, "listWorkItems")
      .mockImplementationOnce(async () => {
        await new Promise((resolve) => setTimeout(resolve, 10));
        if (outcome === "failure") throw new Error("stale");
        return { items: [], cursor: 49 };
      })
      .mockResolvedValue({ items: [], cursor: 50 });
    useStore.setState({ lastSeq: 0, loadError: "offline" });
    const stop = connectEvents();
    if (outcome === "disposal") stop();
    else {
      await useStore.getState().bootstrap();
      expect(FakeWS.instances[0].url).toContain("after_seq=50");
    }
    await vi.advanceTimersByTimeAsync(10);
    if (outcome === "disposal") {
      expect(useStore.getState().lastSeq).toBe(0);
      expect(FakeWS.instances).toHaveLength(0);
    } else {
      expect(useStore.getState().loadError).toBeNull();
      expect(useStore.getState().lastSeq).toBe(50);
      expect(FakeWS.instances).toHaveLength(1);
      stop();
    }
  });

  it("a late manual read does not rewind the cursor past a new event", async () => {
    vi.spyOn(api, "listWorkItems")
      .mockResolvedValueOnce({ items: [], cursor: 50 })
      .mockImplementationOnce(async () => {
        await new Promise((resolve) => setTimeout(resolve, 10));
        return { items: [], cursor: 50 };
      });
    useStore.setState({ lastSeq: 0, loadError: "offline" });
    const stop = connectEvents();
    const manual = useStore.getState().bootstrap();
    await vi.advanceTimersByTimeAsync(0);
    const first = FakeWS.instances[0];
    first.onopen!();
    first.onmessage!({ data: JSON.stringify({ seq: 51, work_item_id: "w1", type: "x", payload: {} }) });
    await vi.advanceTimersByTimeAsync(10);
    await manual;
    expect(useStore.getState().lastSeq).toBe(51);
    stop();
  });

  it.each([false, true])("keeps newer board events across a slow refresh (newer read failed: %s)", async (failed) => {
    const old = item({ current_node_id: "spec" });
    useStore.setState({ lastSeq: 50, workItems: { w1: old }, eventsByItem: {} });
    const list = vi.spyOn(api, "listWorkItems").mockImplementationOnce(async () => {
      await new Promise((resolve) => setTimeout(resolve, 10));
      return { items: [old], cursor: 50 };
    }).mockResolvedValue({ items: [old], cursor: 50 });
    vi.spyOn(notify, "maybeNotify").mockImplementation(() => {});
    const stop = connectEvents();
    try {
      const first = FakeWS.instances[0];
      first.onopen!();
      if (failed) useStore.setState({ loadError: "offline" });
      const refresh = useStore.getState().bootstrap();
      first.onmessage!({
        data: JSON.stringify({ seq: 51, work_item_id: "w1", type: "node_completed", payload: { node_id: "plan" } }),
      });
      expect(useStore.getState().lastSeq).toBe(51);
      if (failed) {
        list.mockRejectedValueOnce(new Error("offline"));
        await expect(useStore.getState().bootstrap()).rejects.toThrow("offline");
      }
      await vi.advanceTimersByTimeAsync(10);
      await refresh;
      first.onclose!();
      await vi.advanceTimersByTimeAsync(1000);
      expect(FakeWS.instances[1].url).toContain("after_seq=51");
      expect(useStore.getState().workItems.w1.completedNodes).toContain("plan");
      expect(useStore.getState().loadError).toBe(failed ? "offline" : null);
    } finally {
      stop();
    }
  });

  it("applies inbound frames to the store", () => {
    connectEvents();
    FakeWS.instances[0].onmessage!({
      data: JSON.stringify({ seq: 9, work_item_id: "w1", type: "x", payload: {}, created_at: "t" }),
    });
    expect(useStore.getState().lastSeq).toBe(9);
  });

  it("ignores a live frame: store, last seq and resume cursor are unchanged", () => {
    connectEvents();
    const before = useStore.getState();
    FakeWS.instances[0].onmessage!({
      data: JSON.stringify({ frame: "live", type: "intake_checked", payload: {}, created_at: "t" }),
    });
    const after = useStore.getState();
    expect(after.lastSeq).toBe(3);
    expect(after.eventsByItem).toBe(before.eventsByItem);
    FakeWS.instances[0].onclose!();
    vi.advanceTimersByTime(1000);
    expect(FakeWS.instances[1].url).toContain("after_seq=3");
  });

  it("asks for live frames, and hands them over, only when given onLive", () => {
    const seen: unknown[] = [];
    connectEvents();
    expect(FakeWS.instances[0].url).not.toContain("live=1");
    connectEvents({ onLive: (f) => seen.push(f) });
    expect(FakeWS.instances[1].url).toContain("live=1");
    FakeWS.instances[1].onmessage!({ data: JSON.stringify({ frame: "live", type: "apply_changed", payload: {}, created_at: "t" }) });
    expect(seen).toHaveLength(1);
    expect(useStore.getState().lastSeq).toBe(3);
  });

  it("reconnects after close using the updated lastSeq and escalating backoff", () => {
    connectEvents();
    useStore.setState({ lastSeq: 20 } as never);
    FakeWS.instances[0].onclose!();
    expect(useStore.getState().connection).toBe("reconnecting");
    vi.advanceTimersByTime(1000);
    expect(FakeWS.instances[1].url).toContain("after_seq=20");
    // second failure -> longer wait
    FakeWS.instances[1].onclose!();
    vi.advanceTimersByTime(1999);
    expect(FakeWS.instances).toHaveLength(2);
    vi.advanceTimersByTime(1);
    expect(FakeWS.instances).toHaveLength(3);
  });

  it("error+close on the same socket only schedules one reconnect", () => {
    connectEvents();
    // A broken socket fires 'error' then 'close'; both must not each retry.
    FakeWS.instances[0].onerror!();
    FakeWS.instances[0].onclose?.(); // detached by the first retry -> no-op
    vi.advanceTimersByTime(1000);
    expect(FakeWS.instances).toHaveLength(2);
    // attempt incremented once, so the next rung is 2000ms, not 5000ms.
    FakeWS.instances[1].onclose!();
    vi.advanceTimersByTime(2000);
    expect(FakeWS.instances).toHaveLength(3);
  });

  it("the disposer stops reconnection", () => {
    const stop = connectEvents();
    stop();
    FakeWS.instances[0].onclose!();
    vi.advanceTimersByTime(60000);
    expect(FakeWS.instances).toHaveLength(1);
  });
});
