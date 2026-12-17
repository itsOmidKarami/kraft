import { renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { detail } from "./testkit";
import { useMoment, usePastItem } from "./moment";

afterEach(() => useMoment.getState().clear());

describe("usePastItem", () => {
  // The first render of a page for item B reads the store before the workspace clears item A's moment: it must not show A's past.
  it("answers the past item only to the page of the item it was set for", () => {
    const a = detail({ id: "a", title: "A then" });
    useMoment.getState().set("a", a, 1);
    expect(renderHook(() => usePastItem("a")).result.current).toBe(a);
    expect(renderHook(() => usePastItem("b")).result.current).toBeNull();
  });
});
