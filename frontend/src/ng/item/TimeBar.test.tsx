import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { frame, span, timelineOf } from "./testkit";
import { TimeBar } from "./TimeBar";
import { resolve, type Moment, type Timeline } from "./timeline";

const at = (min: number) => new Date(2026, 9, 24, 0, min).toISOString();
const ms = (min: number) => Date.parse(at(min));
const tl: Timeline = timelineOf(
  [frame(1, at(0)), frame(2, at(10), { current_node_id: "plan", display_status: "paused", type: "paused" }), frame(3, at(400), { current_node_id: "implementation" }), frame(4, at(480), { current_node_id: "verification" })],
  {
    visits: [
      { node_id: "plan", number: 1, of: 1, send_back: false, open: false, ...span(at(0), at(10), 1, 2), segments: [{ kind: "working", ...span(at(0), at(10), 1, 2) }], marks: [], idle: [] },
      { node_id: "implementation", number: 1, of: 2, send_back: true, open: false, ...span(at(400), at(480), 3, 4), segments: [{ kind: "working", ...span(at(400), at(450), 3, 3) }, { kind: "you", ...span(at(450), at(480), 3, 4) }], marks: [{ session_id: "s", node_id: "implementation", hook_point: "implementation.work.code", round: 1, attempt: 1, status: "done", ...span(at(405), at(430), 3, 3) }], idle: [{ ...span(at(410), at(425), 3, 3), seconds: 2400 }] },
    ],
    quiet: [{ kind: "paused", ...span(at(10), at(400), 2, 3), seconds: 23_400 }],
    ticks: [{ seq: 3, index: 3, at: at(402), node_id: "implementation", task: 1, total: 3, title: "write it" }],
    changes: [{ kind: "fork", seq: 4, index: 4, at: at(480) }],
  },
);
const frames = resolve(tl.frames);
const props = (over: Partial<Parameters<typeof TimeBar>[0]> = {}) => ({ timeline: tl, frames, moment: null as Moment | null, end: ms(500), newEvents: 0, onMove: vi.fn(), onNow: vi.fn(), ...over });

function widthOf(w: number) {
  const own = Object.getOwnPropertyDescriptor(HTMLElement.prototype, "clientWidth") ?? Object.getOwnPropertyDescriptor(Element.prototype, "clientWidth")!;
  return vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(function (this: HTMLElement) {
    return this.classList.contains("timebar-track") ? w : (own.get!.call(this) as number);
  });
}
/** `matchMedia` for the one query the bar asks: a short window or not. */
function shortWindow(short: boolean) {
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: short && q === "(max-height: 719px)", media: q, addEventListener() {}, removeEventListener() {} }));
}
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("TimeBar", () => {
  it("settles when the pointer is released or cancelled and not on each pixel of the drag", () => {
    widthOf(600);
    const onMove = vi.fn(), onSettle = vi.fn();
    render(<TimeBar {...props({ onMove, onSettle })} />);
    const bar = screen.getByRole("slider", { name: "Time bar" });
    bar.getBoundingClientRect = () => ({ left: 0, top: 0, width: 600, height: 20, right: 600, bottom: 20, x: 0, y: 0, toJSON() {} });
    fireEvent.pointerDown(bar, { clientX: 100, pointerId: 1 });
    fireEvent.pointerMove(bar, { clientX: 200, pointerId: 1, buttons: 1 });
    expect(onMove).toHaveBeenCalledTimes(2);
    expect(onSettle).not.toHaveBeenCalled();
    fireEvent.pointerUp(bar, { clientX: 200, pointerId: 1 });
    expect(onSettle).toHaveBeenCalledTimes(1);
    expect(onSettle).toHaveBeenCalledWith(onMove.mock.calls.at(-1)![0]);
    fireEvent.pointerUp(bar, { clientX: 200, pointerId: 1 });
    expect(onSettle).toHaveBeenCalledTimes(1);
    fireEvent.pointerDown(bar, { clientX: 300, pointerId: 1 });
    fireEvent.pointerCancel(bar, { pointerId: 1 });
    expect(onSettle).toHaveBeenCalledTimes(2);
  });
  it("settles on a key that moves and shows the note it is given", async () => {
    widthOf(600);
    const onMove = vi.fn(), onSettle = vi.fn();
    render(<TimeBar {...props({ onMove, onSettle, moment: { seq: 2, ms: ms(10) }, note: "plan_approval did not exist then so this is the chain." })} />);
    screen.getByRole("slider", { name: "Time bar" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(onSettle).toHaveBeenCalledTimes(1);
    expect(onSettle).toHaveBeenCalledWith(onMove.mock.calls[0][0]);
    expect(screen.getByText("plan_approval did not exist then so this is the chain.")).toBeInTheDocument();
  });
  it("dims the blocks of the nodes other than the one in focus and underlines its own", () => {
    widthOf(600);
    const { container, rerender } = render(<TimeBar {...props({ focus: "implementation" })} />);
    const segs = [...container.querySelectorAll<HTMLElement>(".tb-seg")];
    expect(segs.filter((s) => s.dataset.node === "implementation")).toHaveLength(2);
    for (const s of segs) {
      const own = s.dataset.node === "implementation";
      expect(s.classList.contains("is-focus")).toBe(own);
      expect(s.classList.contains("is-dim")).toBe(!own);
    }
    rerender(<TimeBar {...props()} />);
    expect(container.querySelectorAll(".is-dim, .is-focus")).toHaveLength(0);
  });
  it("draws a block for each visit, a folded piece, a send-back, a tick, an inner mark and a quiet piece", () => {
    widthOf(600);
    const { container } = render(<TimeBar {...props()} />);
    expect(container.querySelectorAll(".tb-seg")).toHaveLength(3);
    expect(container.querySelector(".tb-seg.tb-you")).toBeInTheDocument();
    expect(container.querySelector(".tb-fold")).toHaveAttribute("data-tip", "paused 6h 30m, folded");
    expect(container.querySelectorAll(".tb-back")).toHaveLength(1);
    expect(container.querySelectorAll(".tb-tick")).toHaveLength(1);
    expect(container.querySelectorAll(".tb-fork")).toHaveLength(1);
    expect(container.querySelectorAll(".tb-mark")).toHaveLength(2);
    expect(container.querySelector(".tb-idle")).toHaveAttribute("data-tip", "quiet 40m");
    expect(screen.getByText("implementation", { selector: ".tb-name" })).toBeInTheDocument();
  });
  it("keeps the handle, the send-back mark and the ticks outside the clipped layer, and alternates the tint of adjacent visits", () => {
    widthOf(600);
    const { container } = render(<TimeBar {...props()} />);
    const clip = container.querySelector(".tb-clip")!;
    for (const sel of [".tb-handle", ".tb-back", ".tb-tick", ".tb-fork"]) expect(clip.querySelector(sel)).toBeNull();
    expect(clip.querySelector(".tb-seg")).toBeInTheDocument();
    const segs = [...container.querySelectorAll(".tb-seg.tb-working")];
    expect(segs.map((s) => s.classList.contains("tb-alt"))).toEqual([false, true]);
  });
  it("alternates the tint over three adjacent visits: light, dark, light", () => {
    widthOf(600);
    const three = timelineOf(
      [frame(1, at(0)), frame(2, at(10)), frame(3, at(20)), frame(4, at(30))],
      { visits: ["a", "b", "c"].map((n, i) => ({ node_id: n, number: 1, of: 1, send_back: false, open: false, ...span(at(i * 10), at(i * 10 + 10), i + 1, i + 2), segments: [{ kind: "working" as const, ...span(at(i * 10), at(i * 10 + 10), i + 1, i + 2) }], marks: [], idle: [] })) },
    );
    const { container } = render(<TimeBar {...props({ timeline: three, frames: resolve(three.frames), end: ms(30) })} />);
    expect([...container.querySelectorAll(".tb-seg")].map((s) => s.classList.contains("tb-alt"))).toEqual([false, true, false]);
  });
  it("folds a wait for a person of over 30 minutes to a chip that keeps its colour", () => {
    widthOf(600);
    const long = { ...tl, visits: [tl.visits[0], { ...tl.visits[1], segments: [{ kind: "working" as const, ...span(at(400), at(440), 3, 3) }, { kind: "you" as const, ...span(at(440), at(480), 3, 4) }] }] };
    const { container } = render(<TimeBar {...props({ timeline: long })} />);
    expect(container.querySelector(".tb-seg.tb-you.is-folded")).toHaveAttribute("data-tip", "implementation · needs you · 40m, folded");
  });
  it("names a name only on a block 74 px wide or more", () => {
    widthOf(180);
    render(<TimeBar {...props()} />);
    expect(screen.queryByText("implementation", { selector: ".tb-name" })).toBeNull();
  });
  it("is one slider whose accessible value names the time, the event and its place", () => {
    widthOf(600);
    render(<TimeBar {...props({ moment: { seq: 3, ms: ms(400) } })} />);
    const bar = screen.getByRole("slider", { name: "Time bar" });
    expect(bar).toHaveAttribute("aria-valuemin", "1");
    expect(bar).toHaveAttribute("aria-valuemax", "4");
    expect(bar).toHaveAttribute("aria-valuenow", "3");
    // What is only drawn is said here: this is the first moment of the send-back's visit.
    expect(bar.getAttribute("aria-valuetext")).toMatch(/^24 Oct 06:40, sent back to implementation, event 3 of 4/);
  });
  it("shows the clock and the event beside the bar, and 'now' at now", () => {
    widthOf(600);
    const { container, rerender } = render(<TimeBar {...props({ moment: { seq: 3, ms: ms(400) } })} />);
    expect(container.querySelector(".timebar-clock")).toHaveTextContent("24 Oct 06:40");
    expect(container.querySelector(".timebar-ev")).toHaveTextContent("sent back to implementation");
    rerender(<TimeBar {...props()} />);
    expect(container.querySelector(".timebar-clock")).toHaveTextContent("now");
  });
  it("in a short window moves the summary and the words into the tooltip and drops the legend", () => {
    widthOf(600);
    shortWindow(true);
    const { container } = render(<TimeBar {...props({ moment: { seq: 3, ms: ms(420) } })} />);
    expect(container.querySelector(".timebar-summary")).toBeNull();
    expect(container.querySelector(".timebar-clock")).toBeNull();
    expect(container.querySelector(".timebar-legend")).toBeNull();
    expect(screen.getByRole("slider")).toHaveAttribute("data-tip", expect.stringContaining("implementation · visit 1 of 2"));
    expect(screen.getByRole("button", { name: "Back to now" })).toBeInTheDocument();
  });
  it("in a short window has no head row at now", () => {
    widthOf(600);
    shortWindow(true);
    const { container } = render(<TimeBar {...props()} />);
    expect(container.querySelector(".timebar-head")).toBeNull();
  });
  it.each([
    ["ArrowLeft", 3, 2], ["ArrowRight", 2, 3], ["Home", 3, 1], ["PageUp", 4, 3],
  ])("%s with focus moves to the frame at seq %i → %i", async (key, from, to) => {
    widthOf(600);
    const onMove = vi.fn();
    render(<TimeBar {...props({ moment: { seq: from, ms: ms(0) }, onMove })} />);
    screen.getByRole("slider").focus();
    await userEvent.keyboard(`{${key}}`);
    expect(onMove).toHaveBeenCalledWith(expect.objectContaining({ seq: to }));
  });
  it.each([["ArrowRight", 3], ["ArrowRight", 4]])("%s from seq %i lands on the newest frame, which is now: Back to now, not a look at it", async (key, from) => {
    widthOf(600);
    const onNow = vi.fn(), onMove = vi.fn();
    render(<TimeBar {...props({ moment: { seq: from, ms: ms(0) }, onNow, onMove })} />);
    screen.getByRole("slider").focus();
    await userEvent.keyboard(`{${key}}`);
    expect(onNow).toHaveBeenCalledTimes(1);
    expect(onMove).not.toHaveBeenCalled();
  });
  it.each(["altKey", "metaKey", "ctrlKey"])("leaves %s with an arrow to the browser: it neither moves the bar nor is swallowed", (mod) => {
    widthOf(600);
    const onMove = vi.fn(), onNow = vi.fn();
    render(<TimeBar {...props({ moment: { seq: 3, ms: ms(0) }, onMove, onNow })} />);
    // `fireEvent` answers false when the handler called `preventDefault`.
    for (const key of ["ArrowLeft", "ArrowRight", "Home", "End"]) expect(fireEvent.keyDown(screen.getByRole("slider"), { key, [mod]: true })).toBe(true);
    expect(onMove).not.toHaveBeenCalled();
    expect(onNow).not.toHaveBeenCalled();
  });
  it("End goes to now, and a key without focus does nothing", async () => {
    widthOf(600);
    const onNow = vi.fn(), onMove = vi.fn();
    render(<><button>other</button><TimeBar {...props({ moment: { seq: 3, ms: ms(0) }, onNow, onMove })} /></>);
    screen.getByText("other").focus();
    await userEvent.keyboard("{ArrowLeft}{End}");
    expect(onMove).not.toHaveBeenCalled();
    screen.getByRole("slider").focus();
    await userEvent.keyboard("{End}");
    expect(onNow).toHaveBeenCalledTimes(1);
  });
  it("a press on the bar moves the moment to the frame under it", () => {
    widthOf(600);
    const onMove = vi.fn();
    render(<TimeBar {...props({ onMove })} />);
    const track = document.querySelector(".timebar-track")!;
    track.getBoundingClientRect = () => ({ left: 0, top: 0, width: 600, height: 20, right: 600, bottom: 20, x: 0, y: 0, toJSON() {} });
    fireEvent.pointerDown(track, { clientX: 599, pointerId: 1 });
    expect(onMove).toHaveBeenCalledWith(expect.objectContaining({ seq: 4 }));
  });
  it("shows Back to now and the new-events note (a status) only at a past moment, and Back to now hands focus to the slider", async () => {
    widthOf(600);
    const onNow = vi.fn();
    const { rerender } = render(<TimeBar {...props()} />);
    expect(screen.queryByRole("button", { name: "Back to now" })).toBeNull();
    rerender(<TimeBar {...props({ moment: { seq: 2, ms: ms(10) }, newEvents: 12, onNow })} />);
    expect(screen.getByRole("status")).toHaveTextContent("12 new events");
    await userEvent.click(screen.getByRole("button", { name: "Back to now" }));
    expect(onNow).toHaveBeenCalled();
    // The button unmounts when the moment clears; focus must not fall to the body.
    expect(screen.getByRole("slider")).toHaveFocus();
  });
  it("says in the summary line what the visit is and names a gap, as a status, that covers the moment", () => {
    widthOf(600);
    const gappy = { ...tl, gaps: [{ kind: "chain_not_recorded", note: "The chain before this was not recorded.", ...span(at(0), null, 1, null) }] };
    render(<TimeBar {...props({ timeline: gappy, moment: { seq: 3, ms: ms(420) } })} />);
    expect(screen.getByText(/^implementation · visit 1 of 2 · round 1 · 20m, last event 20m ago$/)).toBeInTheDocument();
    expect(screen.getByText("The chain before this was not recorded.")).toHaveAttribute("role", "status");
  });
  it("lists a legend with the product's words, the send-back and the fork mark", () => {
    widthOf(600);
    render(<TimeBar {...props()} />);
    for (const w of ["running", "waiting", "needs you", "failed", "sent back", "retried from here", "folded"]) expect(screen.getByText(w, { selector: ".timebar-legend *" })).toBeInTheDocument();
  });
});
