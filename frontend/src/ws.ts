import { maybeNotify } from "./browserNotify";
import { useStore } from "./store";

const BACKOFF = [1000, 2000, 5000, 10000];

/** With `onLive`, the socket also asks for live frames (`?live=1`) and hands each
 *  to it: messages that are not event rows, so nothing else sees them. */
export function connectEvents(opts: { onLive?: (frame: { type: string; payload: unknown }) => void } = {}): () => void {
  let attempt = 0;
  let stopped = false;
  let socket: WebSocket | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const open = () => {
    if (stopped) return;
    const state = useStore.getState();
    // A failed first read leaves the cursor at zero, so opening now would
    // notify for the entire history. Reconnects must keep their own cursor.
    if (!socket && state.loadError !== null) {
      // A manual retry or a new session can win while this read is pending.
      const stillNeeded = () => !stopped && useStore.getState().loadError !== null;
      void state.bootstrap(stillNeeded).then(open, retry);
      return;
    }
    const seq = state.lastSeq;
    socket = new WebSocket(
      `${location.origin.replace(/^http/, "ws")}/api/ws/events?after_seq=${seq}${opts.onLive ? "&live=1" : ""}`,
    );
    socket.onopen = () => {
      attempt = 0;
      useStore.getState().setConnection("open");
    };
    socket.onmessage = (e) => {
      const ev = JSON.parse(e.data);
      // A live frame (`/ws/events?live=1` only) is not an event row: no seq to resume from.
      if (ev.frame === "live") return opts.onLive?.(ev);
      useStore.getState().applyEvent(ev);
      const item = useStore.getState().workItems[ev.work_item_id];
      maybeNotify(ev, item?.title ?? "Kraft", item?.parent_id);
    };

    function retry() {
      // A broken socket fires 'error' then 'close'; detach both so only the
      // first schedules a reconnect (otherwise attempt double-increments and
      // the first timer leaks a duplicate WebSocket).
      if (socket) socket.onclose = socket.onerror = null;
      if (stopped) return;
      if (socket) useStore.getState().setConnection("reconnecting");
      const wait = BACKOFF[Math.min(attempt, BACKOFF.length - 1)];
      attempt += 1;
      timer = setTimeout(open, wait);
    }
    socket.onclose = retry;
    socket.onerror = retry;
  };

  open();

  return () => {
    stopped = true;
    if (timer) clearTimeout(timer);
    socket?.close();
  };
}
