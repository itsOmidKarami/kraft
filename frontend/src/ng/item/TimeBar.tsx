import { useCallback, useMemo, useRef } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import { useWidth } from "../graph/useResizable";
import { Button } from "../ui/Button";
import { useMedia } from "../useMedia";
import { gapsAt, KIND_WORD, layoutOf, momentAtX, momentOf, momentParts, pieceWords, stepFrame, summaryLine, xAtTime } from "./barLayout";
import { topOf } from "./follow";
import { frameAt, type Moment, type Timeline, type Whole } from "./timeline";

type Props = { timeline: Timeline; frames: Whole[]; moment: Moment | null; end: number; newEvents: number; onMove: (m: Moment) => void; onNow: () => void;
  /** The moment the pointer was released on (or a key moved to): where the page follows, after the drag. `onMove` fires on every pixel. */
  onSettle?: (m: Moment) => void;
  /** Said under the bar: why the page shows what it shows (a link's node that did not exist then). */
  note?: string;
  /** The node a node view shows: the blocks of the other nodes dim and this node's are underlined. */
  focus?: string };

/** A name needs room: the mockup shows it from 74 px. */
const NAME_PX = 74;

/** The strip under the canvas: one block per visit to a node, what happened inside it, and the moment the page shows.
 *  A lookup over the timeline the server folded; it holds no status rule. */
export function TimeBar({ timeline, frames, moment, end, newEvents, onMove, onNow, onSettle, note, focus }: Props) {
  const [setEl, width] = useWidth();
  const track = useRef<HTMLDivElement | null>(null);
  // One ref callback for the life of the bar: a new one each render would call `setEl(null)` then `setEl(el)` every time.
  const ref = useCallback((el: HTMLDivElement | null) => { track.current = el; setEl(el); }, [setEl]);
  // item.css's short window: the words move to the tooltip and the legend goes.
  const short = useMedia("(max-height: 719px)");
  const layout = useMemo(() => layoutOf(timeline, frames, width, end), [timeline, frames, width, end]);
  const frame = (moment ? frameAt(frames, moment.seq) : frames.at(-1)) ?? frames[0];
  const handle = xAtTime(layout, moment?.ms ?? end);
  const parts = momentParts(timeline, frames, moment);
  const words = `${parts.clock}, ${parts.what}, ${parts.place}`;
  const summary = summaryLine(timeline, frames, moment, end);
  const gaps = gapsAt(timeline, frame.seq);

  // The last moment a drag picked: released or cancelled, it settles.
  const last = useRef<Moment | null>(null);
  const pick = (e: PointerEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const m = momentAtX(layout, frames, e.clientX - r.left);
    last.current = m;
    onMove(m);
  };
  const settle = () => { if (last.current) { onSettle?.(last.current); last.current = null; } };
  const key = (e: KeyboardEvent<HTMLElement>) => {
    // Alt+←, Cmd+← and the like are the browser's (back, forward): leave them alone.
    if (e.altKey || e.metaKey || e.ctrlKey) return;
    const to = stepFrame(frames, timeline, frame, e.key);
    if (to == null) return;
    e.preventDefault();
    if (to === "now") onNow();
    else { const m = momentOf(to); onMove(m); onSettle?.(m); }
  };
  // The button unmounts with the moment: put focus on the slider so it does not drop to the body.
  const back = () => { onNow(); track.current?.focus(); };
  const headed = !short || !!moment;

  return (
    <section className="timebar" aria-label="Time">
      {headed && (
        <div className="timebar-head">
          {!short && (
            <span className="timebar-words" aria-hidden>
              <b className="timebar-clock">{moment ? parts.clock : "now"}</b>
              <span className="timebar-ev">{parts.what}</span>
              <span className="timebar-summary">{summary}</span>
            </span>
          )}
          {moment && (
            <span className="timebar-back">
              <span role="status" className="item-muted">{newEvents > 0 ? `${newEvents} new ${newEvents === 1 ? "event" : "events"}` : ""}</span>
              <Button onClick={back}>Back to now</Button>
            </span>
          )}
        </div>
      )}
      {gaps.map((g) => <p key={`${g.kind}-${g.start_seq}`} role="status" className="timebar-gap item-muted">{g.note}</p>)}
      {note && <p role="status" className="timebar-gap item-muted">{note}</p>}
      <div
        ref={ref}
        className="timebar-track"
        role="slider"
        tabIndex={0}
        aria-label="Time bar"
        aria-valuemin={1}
        aria-valuemax={timeline.events_total}
        aria-valuenow={frame.index}
        aria-valuetext={`${moment ? "" : "now, "}${words}${summary ? `. ${summary}` : ""}`}
        data-tip={short ? `${words}. ${summary}` : undefined}
        onKeyDown={key}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture?.(e.pointerId); pick(e); }}
        onPointerMove={(e) => { if (e.buttons) pick(e); }}
        onPointerUp={settle}
        onPointerCancel={settle}
      >
        {/* The clip: blocks and what is drawn inside them. The handle, the ↩ and the ticks sit outside it. */}
        <div className="tb-clip" aria-hidden>
          {layout.pieces.map((p) => (
            <span
              key={p.key}
              className={`${p.type === "seg" ? `tb-seg tb-${p.kind}${p.folded ? " is-folded" : ""}` : p.folded ? `tb-fold tb-${p.kind}` : `tb-quiet tb-${p.kind}`}${p.type === "seg" && (p.visit ?? 0) % 2 ? " tb-alt" : ""}${p.type === "seg" && focus ? (topOf(p.node_id ?? "") === focus ? " is-focus" : " is-dim") : ""}`}
              data-node={p.type === "seg" ? p.node_id : undefined}
              style={{ left: p.x, width: p.w }}
              data-tip={pieceWords(p)}
            >
              {p.folded ? <span className="tb-dots">⋯</span> : p.first && p.w >= NAME_PX ? <span className="tb-name">{p.node_id}</span> : null}
            </span>
          ))}
          {layout.idles.map((i, n) => <i key={`i${n}`} className="tb-idle" style={{ left: i.x, width: i.w }} data-tip={i.words} />)}
          {layout.marks.map((m, n) => <i key={`m${n}`} className={`tb-mark${m.end ? " is-end" : ""}`} style={{ left: m.x }} data-tip={m.words} />)}
        </div>
        {layout.ticks.map((t, n) => <i key={`t${n}`} className="tb-tick" style={{ left: t.x }} data-tip={t.words} aria-hidden />)}
        {layout.forks.map((f, n) => <i key={`f${n}`} className="tb-fork" style={{ left: f.x }} data-tip="retried from here" aria-hidden />)}
        {layout.sendBacks.map((s, n) => <i key={`b${n}`} className="tb-back" style={{ left: s.x }} data-tip={`sent back to ${s.node}`} aria-hidden><b>↩</b></i>)}
        <i className="tb-handle" style={{ left: handle }} aria-hidden />
      </div>
      {!short && (
        <ul className="timebar-legend" aria-label="Legend">
          {(["working", "waiting", "you", "failed"] as const).map((k) => <li key={k}><i className={`tb-key tb-${k}`} aria-hidden /><span>{KIND_WORD[k]}</span></li>)}
          <li><i className="tb-key tb-key-back" aria-hidden>↩</i><span>sent back</span></li>
          <li><i className="tb-key tb-key-fork" aria-hidden /><span>retried from here</span></li>
          <li><i className="tb-key tb-key-fold" aria-hidden>⋯</i><span>folded</span></li>
        </ul>
      )}
    </section>
  );
}
