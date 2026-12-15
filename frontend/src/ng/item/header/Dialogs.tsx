import { useEffect, useState, type RefObject } from "react";
import { Button } from "../../ui/Button";
import { Field } from "../../ui/Field";
import { Popover } from "../../ui/Popover";
import { act, cancelPreview, type Done } from "../actions";
import { useFocusSoon } from "../useFocusSoon";
import { sendOnModEnter } from "../../keys";
import type { CancelPreview } from "../../../types";
import { EndFacts, stopsNow } from "./EndFacts";
import { GOES_IN_THE_RUN_LOG, REMOVE_FROM_QUEUE, REMOVE_FROM_QUEUE_TEXT, REMOVE_FROM_QUEUE_TITLE } from "../sharedWords";
import { PAUSE_THIS_ITEM } from "../../board/sharedWords";

function useSubmit(send: () => Promise<Done>, onDone: () => void) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const go = async () => {
    setBusy(true);
    setError(null);
    const r = await send();
    setBusy(false);
    if (r.ok) onDone();
    else setError(r.error);
  };
  return { busy, error, go };
}

type CardProps = { id: string; anchor: RefObject<HTMLElement | null>; onClose: () => void; onDone: () => void };

/** Mark complete… (prototype line 49), a card under the main button. The server requires a reason. */
export function CompleteCard({ id, anchor, onClose, onDone }: CardProps) {
  const [reason, setReason] = useState("");
  const [beads, setBeads] = useState(false);
  const { busy, error, go } = useSubmit(() => act.complete(id, reason.trim(), beads), onDone);
  // The same read Cancel makes: Mark complete stops the same attempt and keeps the same things.
  const [preview, setPreview] = useState<CancelPreview | null>(null);
  useEffect(() => {
    void cancelPreview(id).then((r) => r.ok && setPreview(r.body));
  }, [id]);
  const rows: [string, string][] = [
    ...(preview?.running ? [["stops now", stopsNow(preview.running)] as [string, string]] : []),
    ["keeps", `branch${preview ? ` ${preview.kept.branch}` : ""}, the worktree, findings and the run log`],
    ["afterwards", "Status COMPLETED. Archive it when you are done."],
    // Last, right above the box it is about: the default is stated before the choice. (`?.`: a server not yet restarted sends no beads.)
    ...(preview?.beads?.length ? [["beads", `${preview.beads.length} stay${preview.beads.length === 1 ? "s" : ""} open unless you tick below.`] as [string, string]] : []),
  ];
  return (
    <Popover anchor={anchor} open notch onClose={onClose} role="dialog" label="Mark this item complete?" dirty={!!reason.trim()}>
      <div className="item-card-pop">
        <h2 className="item-pop-title">Mark this item complete?</h2>
        <p className="item-muted">For work that landed somewhere else, or no longer needs the chain. It stops whatever is running and skips the remaining nodes.</p>
        <EndFacts rows={rows} />
        <label className="item-check"><input type="checkbox" checked={beads} onChange={(e) => setBeads(e.target.checked)} /> Also close its beads</label>
        <Field label="Reason" hint={GOES_IN_THE_RUN_LOG} error={error}>
          <textarea className="item-input" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} onKeyDown={sendOnModEnter(go, !busy && !!reason.trim())} aria-invalid={false} />
        </Field>
        <div className="item-actions">
          <Button variant="primary" disabled={busy || !reason.trim()} onClick={go}>Mark complete</Button>
          <Button onClick={onClose}>Keep it going</Button>
        </div>
      </div>
    </Popover>
  );
}

/** Pause asks first (prototype line 32). */
export function PauseConfirm({ queued, busy, error, onPause, onClose }: { queued?: boolean; busy: boolean; error: string | null; onPause: () => void; onClose: () => void }) {
  const first = useFocusSoon<HTMLButtonElement>();
  return (
    <div className="item-card-pop">
      <h2 className="item-pop-title">{queued ? REMOVE_FROM_QUEUE_TITLE : PAUSE_THIS_ITEM}</h2>
      <p className="item-muted">{queued ? REMOVE_FROM_QUEUE_TEXT : "The running task stops where it is. Resume starts it again, with a steer if you leave one."}</p>
      {error && <p className="item-error" role="alert">{error}</p>}
      <div className="item-actions">
        <button ref={first} type="button" className="btn btn-primary" disabled={busy} onClick={onPause}>{queued ? REMOVE_FROM_QUEUE : "Pause now"}</button>
        <Button onClick={onClose}>Cancel</Button>
      </div>
    </div>
  );
}
