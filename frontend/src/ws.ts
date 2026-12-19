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
  let stopWaiting: (() => void) | undefined;

  const open = () => {
    if (stopped) return;
    const seq = useStore.getState().lastSeq;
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
    const retry = () => {
      // A broken socket fires 'error' then 'close'; detach both so only the
      // first schedules a reconnect (otherwise attempt double-increments and
      // the first timer leaks a duplicate WebSocket).
      if (socket) socket.onclose = socket.onerror = null;
      if (stopped) return;
      useStore.getState().setConnection("reconnecting");
      const wait = BACKOFF[Math.min(attempt, BACKOFF.length - 1)];
      attempt += 1;
      timer = setTimeout(open, wait);
    };
    socket.onclose = retry;
    socket.onerror = retry;
  };

  if (useStore.getState().loadError !== null) {
    // Opening at zero after a failed first read would notify for the whole
    // history. The Retry now button can get the cursor before this read does.
    stopWaiting = useStore.subscribe((state) => {
      if (state.loadError !== null) return;
      stopWaiting?.();
      if (timer) clearTimeout(timer);
      open();
    });
    const waiting = () => !stopped && !socket;
    const read = () => {
      void useStore.getState().bootstrap(waiting).catch(() => {
        if (waiting()) timer = setTimeout(read, BACKOFF[Math.min(attempt++, BACKOFF.length - 1)]);
      });
    };
    read();
  } else {
    open();
  }

  return () => {
    stopped = true;
    stopWaiting?.();
    if (timer) clearTimeout(timer);
    socket?.close();
  };
}
