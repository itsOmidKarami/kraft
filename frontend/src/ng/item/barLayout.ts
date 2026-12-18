import { elapsed } from "../../format";
import { frameAt, type Gap, type Moment, type SegKind, type Timeline, type Visit, type Whole } from "./timeline";

export const FOLD_MS = 30 * 60_000;
export const FOLD_PX = 28;
export const MIN_PX = 3;
/** The blocks that fold over FOLD_MS besides the quiet stretches: an item that waited hours at a gate or for a slot
 *  would otherwise take the whole strip and squeeze its running time to slivers. Running and failed time stays to scale. */
export const FOLDING: ReadonlySet<string> = new Set(["you", "waiting"]);
const foldsAt = (type: Piece["type"], kind: string, ms: number) => (type !== "seg" || FOLDING.has(kind)) && ms > FOLD_MS;
/** The product's words for a segment (`sharedWords`, `LOOK`): amber is "you", blue is running. */
export const KIND_WORD: Record<SegKind, string> = { working: "running", waiting: "waiting", you: "needs you", failed: "failed" };
/** A running item's "now" moves every second, and `layoutOf` scales every block by it. Snapped up to 30 s, the blocks
 *  rescale at most twice a minute (and "blocks do not shift under the pointer" holds in practice). */
export const SNAP_MS = 30_000;
export const snapEnd = (ms: number): number => Math.ceil(ms / SNAP_MS) * SNAP_MS;

export type Piece = {
  key: string; type: "seg" | "quiet" | "between"; kind: string; node_id?: string; visit?: number; first: boolean;
  startMs: number; endMs: number; startSeq: number; folded: boolean; x: number; w: number;
};
export type Layout = {
  pieces: Piece[]; width: number; t0: number; t1: number;
  sendBacks: { x: number; node: string }[]; forks: { x: number }[]; ticks: { x: number; words: string }[];
  marks: { x: number; end: boolean; words: string }[]; idles: { x: number; w: number; words: string }[];
};

type Src = Pick<Piece, "type" | "kind" | "node_id" | "visit" | "startSeq"> & { startMs: number; endMs: number };

export function layoutOf(tl: Timeline, frames: Whole[], width: number, end: number): Layout {
  const W = Math.max(width, 1);
  const open = (iso: string | null) => (iso ? Date.parse(iso) : end);
  const src: Src[] = [];
  tl.visits.forEach((v, i) => v.segments.forEach((s) => src.push({ type: "seg", kind: s.kind, node_id: v.node_id, visit: i, startSeq: s.start_seq, startMs: Date.parse(s.start), endMs: open(s.end) })));
  for (const q of tl.quiet) src.push({ type: "quiet", kind: q.kind, startSeq: q.start_seq, startMs: Date.parse(q.start), endMs: open(q.end) });
  src.sort((a, b) => a.startMs - b.startMs || a.endMs - b.endMs);
  const t0 = Math.min(frames[0]?.atMs ?? Infinity, src[0]?.startMs ?? Infinity);
  const t1 = Math.max(end, frames.at(-1)?.atMs ?? 0, ...src.map((s) => s.endMs));
  const pieces: Piece[] = [];
  const seen = new Set<number>();
  const push = (s: Src, startMs: number, endMs: number) => {
    const folded = foldsAt(s.type, s.kind, endMs - startMs);
    // A folded piece is too narrow for the node's name, so it leaves the name to the visit's next piece.
    const first = s.visit != null && !folded && !seen.has(s.visit);
    if (first) seen.add(s.visit!);
    pieces.push({ key: `${s.type}-${pieces.length}`, type: s.type, kind: s.kind, node_id: s.node_id, visit: s.visit, first, startMs, endMs, startSeq: s.startSeq, folded, x: 0, w: 0 });
  };
  let cursor = t0;
  for (const s of src) {
    if (s.startMs - cursor >= 1000) push({ type: "between", kind: "between", startSeq: 0, startMs: cursor, endMs: s.startMs }, cursor, s.startMs);
    const a = Math.max(s.startMs, cursor);
    push(s, a, Math.max(s.endMs, a));
    cursor = Math.max(cursor, s.endMs);
  }
  if (t1 - cursor >= 1000) push({ type: "between", kind: "between", startSeq: 0, startMs: cursor, endMs: t1 }, cursor, t1);
  // Widths: folded pieces are fixed; the rest share what is left by time, none under MIN_PX (a few passes settle it).
  let pool = pieces.filter((p) => !p.folded);
  let room = W - pieces.filter((p) => p.folded).length * FOLD_PX;
  let scale = 0;
  for (let k = 0; k < 4; k++) {
    const total = pool.reduce((s, p) => s + (p.endMs - p.startMs), 0);
    scale = total > 0 ? Math.max(room, 0) / total : 0;
    const small = pool.filter((p) => (p.endMs - p.startMs) * scale < MIN_PX);
    if (!small.length) break;
    for (const p of small) p.w = MIN_PX;
    room -= small.length * MIN_PX;
    pool = pool.filter((p) => !small.includes(p));
  }
  let x = 0;
  for (const p of pieces) {
    p.w = p.folded ? FOLD_PX : p.w || (p.endMs - p.startMs) * scale;
    if (!p.folded && p.w < MIN_PX) p.w = MIN_PX;
    p.x = x;
    x += p.w;
  }
  const l: Layout = { pieces, width: Math.max(x, W), t0, t1, sendBacks: [], forks: [], ticks: [], marks: [], idles: [] };
  const X = (iso: string) => xAtTime(l, Date.parse(iso));
  tl.visits.forEach((v) => {
    if (v.send_back) l.sendBacks.push({ x: X(v.start), node: v.node_id });
    for (const m of v.marks) {
      const w = `${m.hook_point ?? m.node_id ?? "session"} · round ${m.round} · attempt ${m.attempt}`;
      l.marks.push({ x: X(m.start), end: false, words: `${w} started` });
      if (m.end) l.marks.push({ x: X(m.end), end: true, words: `${w} ${m.status ?? "ended"}` });
    }
    for (const i of v.idle) l.idles.push({ x: X(i.start), w: Math.max((i.end ? X(i.end) : xAtTime(l, l.t1)) - X(i.start), MIN_PX), words: `quiet ${elapsed(i.seconds * 1000)}` });
  });
  for (const t of tl.ticks) l.ticks.push({ x: X(t.at), words: t.task != null && t.total != null ? `task ${t.task} of ${t.total}${t.title ? `: ${t.title}` : ""}` : (t.title ?? "plan task") });
  for (const c of tl.changes) if (c.kind === "fork") l.forks.push({ x: X(c.at) });
  return l;
}

/** The x of a time: a folded piece answers its left edge. */
export function xAtTime(l: Layout, ms: number): number {
  const p = l.pieces.find((q) => q.endMs >= ms && q.startMs <= ms) ?? l.pieces.find((q) => q.startMs > ms);
  if (!p) return l.pieces.length ? l.pieces.at(-1)!.x + l.pieces.at(-1)!.w : 0;
  // A folded piece's end is its right edge: what happens when a long wait ends (a send-back, a retry) sits after the chip.
  if (p.folded) return ms >= p.endMs ? p.x + p.w : p.x;
  if (p.endMs === p.startMs) return p.x;
  return p.x + ((ms - p.startMs) / (p.endMs - p.startMs)) * p.w;
}

export const momentOf = (f: Whole): Moment => ({ seq: f.seq, ms: f.atMs });

/** The moment under a position on the bar: the newest frame at or before its time, and that time. */
export function momentAtX(l: Layout, frames: Whole[], x: number): Moment {
  // Pointer capture lets a drag go past either edge: the time stays on the bar, never before its start or after its end.
  const p = l.pieces.find((q) => x >= q.x && x < q.x + q.w) ?? (x < 0 ? l.pieces[0] : l.pieces.at(-1));
  // Past the right end is now, even when the strip ends in a folded piece (an open wait), whose body answers its start.
  const last = l.pieces.at(-1);
  const raw = !p ? l.t0 : last && x >= last.x + last.w ? l.t1 : p.folded || p.w <= 0 ? p.startMs : p.startMs + ((x - p.x) / p.w) * (p.endMs - p.startMs);
  const ms = Math.min(Math.max(raw, l.t0), l.t1);
  let at = frames[0];
  for (const f of frames) { if (f.atMs <= ms) at = f; else break; }
  return { seq: at.seq, ms: Math.max(ms, at.atMs) };
}

export const visitAt = (tl: Timeline, seq: number): Visit | undefined => tl.visits.find((v) => v.start_seq <= seq && (v.end_seq == null || seq < v.end_seq));
export const gapsAt = (tl: Timeline, seq: number): Gap[] => tl.gaps.filter((g) => g.start_seq <= seq && (g.end_seq == null || seq < g.end_seq));

/** "implementation · visit 3 of 3 · round 2 · 5h 10m, last event 4h ago", or what a quiet stretch is. `null` is now. */
export function summaryLine(tl: Timeline, frames: Whole[], m: Moment | null, end: number): string {
  const last = frames.at(-1);
  const seq = m?.seq ?? last?.seq ?? 0;
  const ms = m?.ms ?? end;
  const v = visitAt(tl, seq);
  if (!v) {
    const q = tl.quiet.find((x) => x.start_seq <= seq && (x.end_seq == null || seq < x.end_seq));
    // Elapsed so far and the whole length (a quiet stretch's `seconds` is null while it is still open).
    return q ? `${q.kind} ${elapsed(ms - Date.parse(q.start))}${q.seconds != null ? ` of ${elapsed(q.seconds * 1000)}` : ""}` : "between nodes";
  }
  const mark = [...v.marks].reverse().find((x) => x.start_seq <= seq);
  const lastEvent = [...frames].reverse().find((f) => f.seq <= seq && f.seq >= v.start_seq && f.atMs <= ms);
  const parts = [v.node_id, `visit ${v.number} of ${v.of}`, ...(mark ? [`round ${mark.round}`] : []), elapsed(ms - Date.parse(v.start))];
  return `${parts.join(" · ")}${lastEvent ? `, last event ${elapsed(ms - lastEvent.atMs)} ago` : ""}`;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const pad = (n: number) => String(n).padStart(2, "0");
export const clock = (ms: number) => { const d = new Date(ms); return `${d.getDate()} ${MONTHS[d.getMonth()]} ${pad(d.getHours())}:${pad(d.getMinutes())}`; };

/** "24 Oct 01:20, verification started, event 14 of 63": the bar's accessible value and the header's words. What is
 *  only drawn (a folded stretch, a send-back's ↩, a fork's mark) is said here, at the moment it sits on, because the drawn
 *  pieces are `aria-hidden`: "paused 6h 30m, folded", "sent back to <node>", "retried from here". */
export function momentWords(tl: Timeline, frames: Whole[], m: Moment | null): string {
  const p = momentParts(tl, frames, m);
  return `${p.clock}, ${p.what}, ${p.place}`;
}

/** The three pieces of `momentWords`: the header shows the clock (mono) and the event beside the bar, and the place goes to the slider only. */
export function momentParts(tl: Timeline, frames: Whole[], m: Moment | null): { clock: string; what: string; place: string } {
  const f = (m ? frameAt(frames, m.seq) : frames.at(-1))!;
  const v = visitAt(tl, f.seq);
  const q = tl.quiet.find((x) => x.start_seq <= f.seq && (x.end_seq == null || f.seq < x.end_seq));
  // Said on the wait's first frame only, so the events inside it keep their own words. Its first frame, not its own seq:
  // a wait can start mid-write, and a frame is cut at the write's last event. A closed wait only: an open one's length
  // is still growing, as an open quiet stretch's is.
  const s = v?.segments.find((x) => x.end && x.end_seq != null && f.seq < x.end_seq && frames.find((fr) => fr.seq >= x.start_seq)?.seq === f.seq);
  const sLen = s ? Date.parse(s.end!) - Date.parse(s.start) : 0;
  const what =
    q && (q.seconds ?? 0) * 1000 > FOLD_MS ? `${q.kind} ${elapsed(q.seconds! * 1000)}, folded`
    : v?.send_back && v.start_seq === f.seq ? `sent back to ${v.node_id}`
    : tl.changes.some((c) => c.kind === "fork" && c.seq === f.seq) ? "retried from here"
    : s && foldsAt("seg", s.kind, sLen) ? `${KIND_WORD[s.kind]} ${elapsed(sLen)}, folded`
    : f.type === "node_started" ? `${f.current_node_id ?? "a node"} started`
    : f.type.replace(/_/g, " ");
  return { clock: clock(m?.ms ?? f.atMs), what, place: `event ${f.index} of ${tl.events_total}` };
}

/** What a piece is, for its tooltip and a screen reader. */
export function pieceWords(p: Piece): string {
  const len = elapsed(p.endMs - p.startMs);
  if (p.type === "seg") return `${p.node_id} · ${KIND_WORD[p.kind as SegKind] ?? p.kind} · ${len}${p.folded ? ", folded" : ""}`;
  return `${p.type === "between" ? "between nodes" : p.kind} ${len}${p.folded ? ", folded" : ""}`;
}

/** The frame a key moves to: ←/→ the previous or next frame (one write: several events can fall in one, so "event N of M" may jump, say 12 → 15; the docs say so), Page Up/Down a whole visit, Home the start, End now (`"now"`). */
export function stepFrame(frames: Whole[], tl: Timeline, from: Whole, key: string): Whole | "now" | null {
  const to = stepTarget(frames, tl, from, key);
  // The newest frame is the present: a key that lands there returns to now, it does not "look" at a page that reads as now.
  return to != null && to !== "now" && to === frames.at(-1) ? "now" : to;
}

function stepTarget(frames: Whole[], tl: Timeline, from: Whole, key: string): Whole | "now" | null {
  const i = frames.indexOf(from);
  if (key === "ArrowLeft") return frames[Math.max(i - 1, 0)];
  if (key === "ArrowRight") return frames[Math.min(i + 1, frames.length - 1)];
  if (key === "Home") return frames[0];
  if (key === "End") return "now";
  if (key !== "PageUp" && key !== "PageDown") return null;
  const last = tl.visits.length - 1;
  const cur = tl.visits.findIndex((v) => v === visitAt(tl, from.seq));
  // ES2022 has no `findLastIndex`: the newest visit that began at or before `from`.
  let began = -1;
  for (let k = 0; k <= last; k++) if (tl.visits[k].start_seq <= from.seq) began = k;
  const down = key === "PageDown";
  // Inside a visit a page moves to its neighbour; between visits, up is the visit just left and down the next one.
  const target = cur >= 0 ? cur + (down ? 1 : -1) : down ? began + 1 : began;
  const to = tl.visits[Math.min(Math.max(target, 0), last)];
  return to ? (frames.find((f) => f.seq >= to.start_seq) ?? from) : from;
}
