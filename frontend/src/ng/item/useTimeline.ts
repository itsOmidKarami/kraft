import { useEffect, useRef, useState } from "react";
import { request } from "../http";
import { resolve, type Timeline, type Whole } from "./timeline";

/** The most often the timeline is read again for a live item. */
export const TIMELINE_MIN_MS = 10_000;
export type TimelineState = { state: "loading" } | { state: "failed" } | { state: "ready"; timeline: Timeline; frames: Whole[] };

/** The item's timeline: read with the page, and again when `version` moves, at most once per TIMELINE_MIN_MS (a read
 *  due sooner waits out the rest of the window). A read still in flight when `version` moves is kept, not dropped. */
export function useTimeline(id: string, version: string): TimelineState {
  const [held, setHeld] = useState<{ id: string; s: TimelineState }>({ id, s: { state: "loading" } });
  const last = useRef({ id: "", at: 0 });
  const now = useRef(id);
  now.current = id;
  const newest = useRef(0);
  useEffect(() => {
    const read = () => {
      last.current = { id, at: Date.now() };
      const n = ++newest.current;
      void request<Timeline>(`/work-items/${encodeURIComponent(id)}/timeline`).then((r) => {
        if (now.current !== id || n < newest.current) return;
        if (r.status === 200 && r.body && Array.isArray(r.body.frames)) setHeld({ id, s: { state: "ready", timeline: r.body, frames: resolve(r.body.frames) } });
        else setHeld((p) => (p.id === id && p.s.state === "ready" ? p : { id, s: { state: "failed" } }));
      });
    };
    const wait = last.current.id === id ? Math.max(0, last.current.at + TIMELINE_MIN_MS - Date.now()) : 0;
    if (!wait) { read(); return; }
    const t = setTimeout(read, wait);
    return () => clearTimeout(t);
  }, [id, version]);
  return held.id === id ? held.s : { state: "loading" };
}
