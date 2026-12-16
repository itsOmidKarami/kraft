import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { X } from "lucide-react";
import { elapsed, usd } from "../../format";
import type { ChatAsk, ChatRecord, ChatTurn, ItemChat } from "../../types";
import { useLogLinesAt } from "../item/useLogLines";
import { mod, sendOnModEnter } from "../keys";
import { Button } from "../ui/Button";
import { IconButton } from "../ui/IconButton";
import { LinkButton } from "../ui/LinkButton";
import { AskCard } from "./AskCard";
import { deviceId } from "./device";
import { loadDraft, saveDraft } from "./drafts";
import { capLine, closesIn, closingLine, timeline, COLLAPSE_AT, entries, settled, hasComposer, live, sendsNow, SHOWN_OF_RUN, STATE_WORD, type Entry } from "./model";
import "./chat.css";

/** An action's outcome, as the caller's API gives it: ok with its body, or the server's words for why not. */
export type Outcome<T = unknown> = { ok: true; body: T } | { ok: false; error: string };

/** What the chat does, given by whoever hosts it: nothing in here knows which item, or which page, it is on. */
export interface ChatActions {
  send: (text: string, newThread: boolean) => Promise<Outcome>;
  /** Stops the running turn, or withdraws the message that waits: then the server hands its text back. */
  stop: () => Promise<Outcome<{ withdrawn?: { id: number; text: string } } | null | undefined>>;
  dismiss: (record: number) => Promise<Outcome>;
  /** Raises the cap a refused message names; absent where the host has no such door. */
  raise?: (record: number, usd: number | null) => Promise<Outcome>;
  /** Allows or denies one tool call the agent asked about, once: the ask's own digest goes with the answer. */
  answer: (ask: ChatAsk, allow: boolean) => Promise<Outcome>;
  /** Read the chat again after an action of its own. */
  reload: () => void;
}

type Props = {
  chat: ItemChat;
  act: ChatActions;
  /** The log of one turn's session, by its id (`logUrl`), for the agents that stream. */
  logUrl: (sessionId: string) => string;
  /** Who holds a taken-over item, in words. */
  heldBy?: string | null;
  /** The work item the chat is on: its unsent draft is kept under this id while the chat is closed. */
  itemId?: string;
  /** The ✕ of a column that can close; a screen of its own has its Back instead. */
  onClose?: () => void;
  /** The composer pinned under the conversation, the way a phone keeps it above the keyboard. */
  pinned?: boolean;
  /** A ref to the composer's box, for a host that hands it the focus. */
  boxRef?: React.Ref<HTMLTextAreaElement>;
};

/** Called by a part of the conversation that grew on its own (a streamed answer), so the view can follow it. */
const Grew = createContext<() => void>(() => {});

/** A clock that ticks every second while `on`, so "working 41s" counts. */
function useTick(on: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    setNow(Date.now());
    if (!on) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [on]);
  return now;
}

/** The view follows new output only while the person is at the bottom; otherwise it offers a pill to go there. */
function useFollow() {
  const ref = useRef<HTMLDivElement>(null);
  const atBottom = useRef(true);
  const [pill, setPill] = useState(false);
  const toBottom = useCallback(() => {
    const el = ref.current;
    if (el) el.scrollTop = el.scrollHeight;
    atBottom.current = true;
    setPill(false);
  }, []);
  const grew = useCallback(() => {
    if (atBottom.current) toBottom();
    else setPill(true);
  }, [toBottom]);
  const onScroll = () => {
    const el = ref.current;
    if (!el) return;
    atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
    if (atBottom.current) setPill(false);
  };
  return { ref, pill, grew, toBottom, onScroll };
}

/** The conversation with an agent: a header, what to know before the first message, each message with the agent's
 *  answer under it, the messages that did not start, and the composer. One component for the laptop's column and the
 *  phone's screen. Controls and marks come only from `chat`; the agent's text is shown as plain text. */
export function Chat({ chat, act, logUrl, heldBy, itemId, onClose, pinned, boxRef }: Props) {
  const [draft, setDraft] = useState(() => loadDraft(itemId));
  useEffect(() => saveDraft(itemId, draft), [itemId, draft]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The text of a send the server refused, and the records shown when it went: once a new record shows that text, the
  // record holds it and the composer lets go. An older record with the same words is not it.
  const [refused, setRefused] = useState<{ text: string; seen: Set<number> } | null>(null);
  const follow = useFollow();
  const waiting = chat.records.find((r) => r.state === "waiting") ?? null;
  const ended = chat.records.filter((r) => r.state !== "waiting");
  const now = useTick(chat.state === "working" || chat.state === "not_started" || chat.state === "your_turn" || chat.state === "closing" || chat.state === "asking");
  const since = chat.since ? elapsed(now - Date.parse(chat.since)) : null;

  // New turns, records or a new state move the view as streamed text does.
  const shape = `${chat.turns.length}|${chat.records.map((r) => `${r.id}:${r.state}`).join(",")}|${chat.state}|${chat.turns.at(-1)?.status ?? ""}`;
  useLayoutEffect(() => follow.grew(), [shape, follow.grew]);

  const run = async (p: Promise<Outcome>, after?: () => void) => {
    setBusy(true);
    setError(null);
    const r = await p;
    setBusy(false);
    if (!r.ok) setError(r.error);
    else after?.();
    act.reload();
    return r;
  };
  const send = async (text: string, fresh: boolean, fromDraft: boolean) => {
    const t = text.trim();
    if (!t) return;
    const seen = new Set(chat.records.map((r) => r.id));
    setBusy(true);
    setError(null);
    const r = await act.send(t, fresh);
    setBusy(false);
    // What was typed while the send was on its way stays: the box clears only if it still holds what went.
    if (r.ok) {
      if (fromDraft) {
        setDraft((d) => (d === text ? "" : d));
        // The chat may have closed meanwhile: its stored draft goes too, unless something newer was typed.
        if (loadDraft(itemId) === text) saveDraft(itemId, "");
      }
    }
    else {
      setError(r.error);
      // A refusal is written as a record with its reason: until that record shows, the draft stays, so nothing is lost.
      if (fromDraft) setRefused({ text: t, seen });
    }
    act.reload();
  };
  useEffect(() => {
    if (!refused || !chat.records.some((r) => r.state !== "waiting" && r.text === refused.text && !refused.seen.has(r.id))) return;
    setRefused(null);
    setError(null);
    setDraft((d) => (d.trim() === refused.text ? "" : d));
  }, [chat.records, refused]);
  const stop = async () => {
    setBusy(true);
    setError(null);
    const r = await act.stop();
    setBusy(false);
    if (!r.ok) setError(r.error);
    else {
      const back = r.body?.withdrawn?.text;
      // The withdrawn message comes back to the composer, ahead of anything typed meanwhile.
      if (back) setDraft((d) => (d.trim() ? `${back}\n\n${d}` : back));
    }
    act.reload();
  };
  const ready = sendsNow(chat.state) && !busy && !!draft.trim();
  // The turn Stop ends: the state says a turn runs, whether or not its row reads as live yet.
  const runningTurn = chat.state === "working" ? ([...chat.turns].reverse().find(live) ?? chat.turns.at(-1) ?? null) : null;
  const empty = !chat.turns.length && !chat.records.length;
  // The newest turn that has ended reads its log for its actions; an older one shows its answer and reads its log only
  // when opened, so a long conversation does not fetch every turn's log on each opening.
  // A turn that never launched (no session) has no log, and takes no one's place.
  const newestDone = [...chat.turns].reverse().find((t) => t.session_id && t.status != null && !live(t)) ?? null;

  return (
    <section className={`chat${pinned ? " is-pinned" : ""}`} aria-label="Agent chat">
      <header className="chat-head">
        <div className="chat-head-row">
          <h2 className="chat-title">Agent</h2>
          <span className="chat-who">{chat.agent.label}{chat.turns.length ? ` · thread ${chat.thread}` : ""}</span>
          <span className={`chat-state is-${chat.state}`}>{STATE_WORD[chat.state]}{chat.state === "working" && since ? ` ${since}` : ""}</span>
          {onClose && <IconButton label="Close the chat" className="chat-close" onClick={onClose}><X size={14} aria-hidden /></IconButton>}
        </div>
        {!chat.agent.remembers && <p className="chat-note">Doesn't remember earlier messages: each must stand alone.</p>}
      </header>
      <div className="chat-scroll" ref={follow.ref} onScroll={follow.onScroll} role="log" aria-live="polite" aria-label="Conversation" tabIndex={0}>
        <Grew.Provider value={follow.grew}>
          {empty && <Facts chat={chat} />}
          {!empty && chat.spend_warning && <p className="chat-warn" role="note">{chat.spend_warning}</p>}
          {timeline(chat, ended).map((s, i) => {
            if (s.kind === "divider") return <p key={`d${i}`} className="chat-divider" role="separator">{s.text}</p>;
            if (s.kind === "turn") {
              const t = s.turn;
              return <TurnView key={t.session_id ?? `m${t.thread}.${t.turn}.${t.at}`} turn={t} logUrl={logUrl} running={t === runningTurn || (chat.state !== "working" && live(t))} newest={t === newestDone} since={t === runningTurn ? since : null} onStop={stop} busy={busy} now={now} phone={!!pinned} act={act} />;
            }
            const r = s.record;
            return (
              <RecordView key={`r${r.id}`} record={r} busy={busy}
                // Send again and Edit only where a message can go now: a closed door would refuse the one, and the
                // other would drop the record with no composer to take its text.
                onSendAgain={sendsNow(chat.state) ? () => run(act.send(r.text, r.new_thread)) : undefined}
                onEdit={sendsNow(chat.state) ? () => run(act.dismiss(r.id), () => setDraft((d) => (d.trim() ? `${r.text}\n\n${d}` : r.text))) : undefined}
                onDismiss={() => run(act.dismiss(r.id))}
                onRaise={act.raise && r.breach?.raisable ? (n) => run(act.raise!(r.id, n)) : undefined} />
            );
          })}
          {chat.state === "working" && !runningTurn && (
            <p className="chat-working">working<span aria-hidden="true">{since ? ` · ${since}` : "…"}</span><Button disabled={busy} onClick={stop}>Stop</Button></p>
          )}
          {waiting && (
            <article className="chat-msg is-yours is-waiting" aria-label="Your message, not started">
              <p className="chat-who-line">You · not started</p>
              <p className="chat-text">{waiting.text}</p>
              <p className="chat-line">{chat.why ?? "Waiting to start."}{since ? ` · ${since}` : ""}</p>
              <div className="chat-acts"><Button disabled={busy} onClick={stop}>Stop</Button></div>
            </article>
          )}
          {chat.state === "failed" && <p className="chat-end is-bad" role="status">Failed{chat.why ? `: ${chat.why}` : "."}</p>}
          {chat.state === "closing" && <p className="chat-end" role="status">{closingLine(chat, now)}</p>}
          {chat.state === "read_only" && <p className="chat-end" role="status">Read-only{chat.why ? `: ${chat.why}` : "."}</p>}
          {chat.state === "taken_over" && <p className="chat-end" role="status">{heldBy ?? "A person has taken this item over."} The chat takes no message until it is handed back.</p>}
        </Grew.Provider>
        {/* Sticky at the bottom of the log's own box, so it never sits on the composer or the cap line. */}
        {follow.pill && <button type="button" className="chat-pill" onClick={follow.toBottom}>New output ↓</button>}
      </div>
      {chat.cap && <p className="chat-cap">{capLine(chat.cap)}</p>}
      {hasComposer(chat.state) && (
        <div className="chat-composer">
          <textarea ref={boxRef} aria-label="Message to the agent" className="chat-box" rows={pinned ? 2 : 3} placeholder={chat.state === "your_turn" ? "Reply to the agent…" : "Write to the agent…"} value={draft}
            onChange={(e) => setDraft(e.target.value)} onKeyDown={sendOnModEnter(() => send(draft, false, true), ready)} />
          {error && <p className="chat-error" role="alert">{error}</p>}
          <div className="chat-acts">
            <Button variant="primary" disabled={!ready} onClick={() => send(draft, false, true)}>Send</Button>
            <Button disabled={!ready} onClick={() => send(draft, true, true)}>Send in a new thread</Button>
            <span className="chat-hint">{chat.state === "your_turn" ? [closesIn(chat.closes_at, now), pinned ? null : `${mod("↵")} sends`].filter(Boolean).join(" · ") : sendsNow(chat.state) ? (pinned ? null : `${mod("↵")} sends`) : chat.state === "working" ? "Kept until the agent's turn ends" : chat.state === "asking" ? "Kept until you answer the agent" : "Kept until your message starts or is withdrawn"}</span>
          </div>
        </div>
      )}
      {!hasComposer(chat.state) && error && <p className="chat-error" role="alert">{error}</p>}
    </section>
  );
}

/** What to know before the first message. */
function Facts({ chat }: { chat: ItemChat }) {
  const a = chat.agent;
  return (
    <div className="chat-facts">
      <p>{a.label} answers here. It may not be the agent that ran the node.</p>
      <p>{a.stays_open ? "It stays open between messages." : `Each message starts the agent again${a.why_not_open ? `: ${a.why_not_open.replace(/\.$/, "")}` : ""}.`}</p>
      <p>It reads the whole item: every node, round, finding and earlier turn.</p>
      {chat.spend_warning && <p className="chat-warn" role="note">{chat.spend_warning}</p>}
    </div>
  );
}

/** How a turn ended, in words; none for one that ended well. A turn with no session row (null) never launched. */
const statusWord = (s: ChatTurn["status"]) => (s == null ? "didn't start" : s === "done" ? null : s.replace(/_/g, " "));

/** One message and the agent's answer under it. */
function TurnView({ turn, logUrl, running, newest, since, onStop, busy, now, phone, act }: { turn: ChatTurn; logUrl: (s: string) => string; running: boolean; newest: boolean; since: string | null; onStop: () => void; busy: boolean; now: number; phone: boolean; act: ChatActions }) {
  // Once its log is read (while it ran, as the newest, or opened), a turn keeps it shown when a newer turn starts.
  const [read, setRead] = useState(false);
  if ((running || newest) && !read) setRead(true);
  // A turn whose words are only in its log (stopped or killed before its final answer) reads it whatever its age.
  const log = turn.streams && turn.session_id ? turn.session_id : null;
  const reads = running || newest || read || turn.answer == null;
  return (
    <article className="chat-turn" aria-label={`Turn ${turn.turn}`}>
      <div className={`chat-msg ${turn.auto ? "is-auto" : "is-yours"}`}>
        <p className="chat-who-line">{turn.auto ? "Kraft · automatic" : "You"}{turn.node ? ` · ${turn.node}` : ""}</p>
        <p className="chat-text">{turn.message}</p>
      </div>
      <div className="chat-answer">
        {log && reads ? <Streamed url={logUrl(log)} running={running} answer={turn.answer} /> : !running && turn.answer && <p className="chat-text">{turn.answer}</p>}
        {log && !reads && <LinkButton mono aria-expanded={false} onClick={() => setRead(true)}>▸ Show what it did</LinkButton>}
        {turn.asks?.map((a) => <AskCard key={a.id} ask={a} now={now} device={deviceId()} phone={phone} answer={act.answer} reload={act.reload} />)}
        {running && (
          // The log around it is the live region, and the clock ticks every second: only "working" is read out.
          <p className="chat-working">
            working<span aria-hidden="true">{since ? ` · ${since}` : "…"}</span>
            <Button disabled={busy} onClick={onStop}>Stop</Button>
          </p>
        )}
        {!running && (turn.status !== "done" || turn.cost_usd != null) && (
          <p className="chat-line">{[turn.stopped_by_you ? "Stopped by you" : statusWord(turn.status), turn.cost_usd != null ? usd(turn.cost_usd) : null].filter(Boolean).join(" · ")}</p>
        )}
      </div>
    </article>
  );
}

/** An answer read from the turn's log while it runs, and once after: text, and runs of one-line actions. */
function Streamed({ url, running, answer }: { url: string; running: boolean; answer: string | null }) {
  const { lines } = useLogLinesAt(url, running);
  const read = entries(lines ?? []);
  const parts = running ? read : settled(read, answer);
  const grew = useContext(Grew);
  const size = parts.reduce((n, p) => n + (p.kind === "text" ? p.text.length : p.lines.length), 0);
  useLayoutEffect(() => grew(), [size, grew]);
  if (!parts.length) return null;
  return <>{parts.map((p, i) => <Part key={i} part={p} />)}</>;
}

function Part({ part }: { part: Entry }) {
  const [open, setOpen] = useState(false);
  if (part.kind === "text") return <p className="chat-text">{part.text}</p>;
  const hidden = part.lines.length > COLLAPSE_AT && !open ? part.lines.length - SHOWN_OF_RUN : 0;
  return (
    <ul className="chat-actions" aria-label="Actions">
      {hidden > 0 && <li><LinkButton mono aria-expanded={false} onClick={() => setOpen(true)}>▸ {hidden} more actions</LinkButton></li>}
      {part.lines.slice(hidden).map((l, i) => <li key={i} className="chat-action">▸ {l}</li>)}
    </ul>
  );
}

/** A message that did not start: refused before it could, or returned unsent, with its reason and the ways on. */
function RecordView({ record, busy, onSendAgain, onEdit, onDismiss, onRaise }: { record: ChatRecord; busy: boolean; onSendAgain?: () => void; onEdit?: () => void; onDismiss: () => void; onRaise?: (usd: number | null) => void }) {
  const [raising, setRaising] = useState(false);
  // Empty, not the current cap: that is what the message was refused at, and the server refuses a cap not above spend.
  const [amount, setAmount] = useState("");
  const n = Number(amount);
  const spent = record.breach?.spent_usd ?? null;
  const raisable = n > 0 && (spent == null || n > spent);
  const refused = record.state === "refused";
  let way: ReactNode = null;
  const unknown = record.breach?.unknown_launches ?? 0;
  if (refused && onRaise && unknown > 0) {
    // No dollar cap can pass spend that was never reported: only no cap does.
    way = (
      <span className="chat-raise">
        <p className="chat-line">{unknown} earlier launch{unknown === 1 ? "" : "es"} reported no cost, so only removing the cap lets the message through.</p>
        <Button variant="primary" disabled={busy} onClick={() => onRaise(null)}>Remove the cap</Button>
      </span>
    );
  } else if (refused && onRaise) {
    way = raising ? (
      <span className="chat-raise">
        <label className="chat-raise-label">New cap in USD <input className="chat-raise-input" type="number" min={0} step="any" placeholder={spent != null ? `above ${usd(spent)}` : undefined} value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
        <Button variant="primary" disabled={busy || !raisable} onClick={() => onRaise(n)}>Raise</Button>
        <Button onClick={() => setRaising(false)}>Cancel</Button>
      </span>
    ) : <Button onClick={() => setRaising(true)}>Raise cap</Button>;
  } else if (refused && record.breach?.where) way = <p className="chat-line">{record.breach.where}</p>;
  return (
    <article className={`chat-msg is-yours is-${record.state}`} aria-label={refused ? "Your message, refused" : "Your message, not sent"}>
      <p className="chat-who-line">You · {refused ? "refused" : "not sent"}</p>
      <p className="chat-text">{record.text}</p>
      {record.reason && <p className="chat-line is-reason">{record.reason}</p>}
      {way}
      <div className="chat-acts">
        {onSendAgain && <Button disabled={busy} onClick={onSendAgain}>Send again</Button>}
        {onEdit && <Button disabled={busy} onClick={onEdit}>Edit</Button>}
        <LinkButton disabled={busy} onClick={onDismiss}>Dismiss</LinkButton>
      </div>
    </article>
  );
}
