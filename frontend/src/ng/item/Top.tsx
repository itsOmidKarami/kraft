import { hint } from "../ui/Tooltip";
import { Link } from "react-router-dom";
import { useEffect, useId, useRef, useState } from "react";
import * as api from "../../api";
import type { DiffFile, ReviewThread } from "../../types";
import { request } from "../http";
import { Button } from "../ui/Button";
import { act } from "./actions";
import { sendOnModEnter } from "../keys";
import { LinkButton, linkButtonClass } from "../ui/LinkButton";

/** When an in-place editor closes and focus fell to the page, put it back on the control that opened it; a blur that moved on stays where it went. */
function useReturnFocus(editing: boolean) {
  const ref = useRef<HTMLButtonElement>(null);
  const was = useRef(false);
  useEffect(() => {
    if (was.current && !editing && (!document.activeElement || document.activeElement === document.body)) ref.current?.focus();
    was.current = editing;
  }, [editing]);
  return ref;
}

/** The title, edited in place (Decisions §2): Enter or leaving the field
 *  saves, Esc restores; a blank one left by blur restores too. */
export function Title({ id, title, onSaved, readOnly = false }: { id: string; title: string; onSaved: () => void; readOnly?: boolean }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(title);
  const [error, setError] = useState<string | null>(null);
  const editHint = useId();
  const opener = useReturnFocus(editing);
  // Set by Enter or Esc: the blur that follows (the field going away) is not a second answer.
  const settled = useRef(false);
  useEffect(() => setText(title), [title]);
  const stop = () => {
    settled.current = true;
    setEditing(false);
    setText(title);
    setError(null);
  };
  const save = async () => {
    const t = text.trim();
    if (!t) return setError("A title can't be blank.");
    if (t === title) return stop();
    settled.current = true;
    const r = await act.patch(id, { title: t });
    if (!r.ok) { settled.current = false; return setError(r.error); }
    setEditing(false);
    onSaved();
  };
  const blur = () => {
    if (settled.current) return;
    if (!text.trim()) stop();
    else void save();
  };
  // A past moment shows the title as it is: there is nothing to rename.
  if (readOnly) return <h1 className="item-title">{title}</h1>;
  if (!editing)
    return (
      <h1 className="item-title">
        <button ref={opener} type="button" className="item-title-btn" {...hint("Rename")} onClick={() => { settled.current = false; setEditing(true); }}>{title}</button>
      </h1>
    );
  return (
    <div className="item-title-edit">
      <h1 className="item-visually-hidden">{title}</h1>
      <input
        aria-label="Title"
        aria-describedby={editHint}
        className="item-title-input"
        autoFocus
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") void save();
          if (e.key === "Escape") { e.stopPropagation(); stop(); }
        }}
        onBlur={blur}
      />
      <span id={editHint} className="item-muted">{error ? <span className="item-error" role="alert">{error}</span> : "Enter to save · Esc"}</span>
    </div>
  );
}

/** The brief: two lines, "more · edit"; edit is a field in the same spot (Decisions §2). An ended item's brief is read-only: the API refuses the patch. */
export function Brief({ id, brief, ended = false, readOnly = false, onSaved }: { id: string; brief: string; ended?: boolean; readOnly?: boolean; onSaved: () => void }) {
  const [more, setMore] = useState(false);
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(brief);
  const [error, setError] = useState<string | null>(null);
  const [long, setLong] = useState(false);
  const [busy, setBusy] = useState(false);
  const p = useRef<HTMLParagraphElement>(null);
  const opener = useReturnFocus(editing);
  useEffect(() => setText(brief), [brief]);
  // "more" only when two lines do not hold it.
  useEffect(() => {
    const el = p.current;
    if (el && !more) setLong(el.scrollHeight > el.clientHeight + 1);
  }, [brief, more, editing]);
  const save = async () => {
    setBusy(true);
    const r = await act.patch(id, { description: text });
    setBusy(false);
    if (!r.ok) return setError(r.error);
    setEditing(false);
    onSaved();
  };
  const send = sendOnModEnter(save, !busy);
  if (editing && !readOnly)
    return (
      <div className="item-brief-edit">
        <textarea aria-label="Brief" className="item-input" rows={4} autoFocus value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setEditing(false); setText(brief); } else send(e); }} />
        {error && <p className="item-error" role="alert">{error}</p>}
        <div className="item-actions">
          <span className="item-muted">The next agent to launch reads the new brief.</span>
          <Button onClick={() => { setEditing(false); setText(brief); setError(null); }}>Cancel</Button>
          <Button variant="primary" disabled={busy} onClick={save}>Save</Button>
        </div>
      </div>
    );
  return (
    <div className="item-brief">
      {brief ? <p ref={p} className={more ? "item-brief-text is-open" : "item-brief-text"}>{brief}</p> : null}
      <div className="item-brief-links">
        {(long || more) && <LinkButton aria-expanded={more} onClick={() => setMore((m) => !m)}>{more ? "less" : "more"}</LinkButton>}
        {(long || more) && !ended && !readOnly && <span aria-hidden> · </span>}
        {!ended && !readOnly && <LinkButton ref={opener} onClick={() => setEditing(true)}>{brief ? "edit" : "Add a brief"}</LinkButton>}
      </div>
    </div>
  );
}

/** The item's changed files, landed (base..HEAD) and in flight (HEAD..worktree), one row per path. */
/** `gone`: the item's worktree is not on disk (archived, or reclaimed), so
 *  there is nothing to read, and asking only logged a 404 (R12b-11). */
export function useDiffFiles(id: string, version: string, gone = false): DiffFile[] | null {
  const [files, setFiles] = useState<DiffFile[] | null>(null);
  useEffect(() => {
    if (gone) return void setFiles(null);
    // Read again on every read of the item: only the newest read may land.
    let live = true;
    api.getWorkItemDiff(id).then((d) => {
      if (!live) return;
      const by = new Map<string, DiffFile>();
      for (const f of [...(d.landed?.files ?? []), ...d.files]) {
        const was = by.get(f.path);
        by.set(f.path, was ? { ...f, insertions: was.insertions + f.insertions, deletions: was.deletions + f.deletions } : f);
      }
      setFiles([...by.values()]);
    }, () => live && setFiles(null));
    return () => { live = false; };
  }, [id, version, gone]);
  return files;
}

export const totals = (files: DiffFile[]) => ({ add: files.reduce((a, f) => a + f.insertions, 0), del: files.reduce((a, f) => a + f.deletions, 0) });

/** How many of the item's review threads are not resolved, read again with the item (as the gate pane counts them). */
export function useOpenThreads(id: string, version: string): number {
  const [open, setOpen] = useState(0);
  useEffect(() => {
    let live = true;
    request<ReviewThread[]>(`/work-items/${encodeURIComponent(id)}/threads`).then((r) => live && setOpen(r.status === 200 && Array.isArray(r.body) ? r.body.filter((t) => t.state !== "resolved").length : 0));
    return () => { live = false; };
  }, [id, version]);
  return open;
}

/** `N files +A −D · K open threads · Review changes` (the prototype's diff
 *  line), the threads only when there are some; hidden with no diff.
 *  `review` is false where a banner or card already offers the review. */
export function DiffLine({ id, version, files, review = true }: { id: string; version: string; files: DiffFile[] | null; review?: boolean }) {
  const threads = useOpenThreads(id, version);
  if (!files?.length) return null;
  const { add, del } = totals(files);
  return (
    <p className="item-diffline">
      {files.length} {files.length === 1 ? "file" : "files"} <span className="item-add">+{add}</span> <span className="item-del">−{del}</span>
      {threads > 0 && <><span aria-hidden> · </span>{threads} open {threads === 1 ? "thread" : "threads"}</>}
      {review && <><span aria-hidden> · </span><Link className={linkButtonClass({ strong: true })} to={`/work-items/${encodeURIComponent(id)}/review`}>Review changes</Link></>}
    </p>
  );
}
