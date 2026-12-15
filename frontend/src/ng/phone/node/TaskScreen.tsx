import { breakable } from "../../ui/breakable";
import { nameOf } from "../../board/rowText";
import { findNode } from "../../item/cursor";
import { ChevronRight } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ago, elapsed, inAgent, lineCount, tokenText, usd } from "../../../format";
import type { Subagent, WorkerSession } from "../../../types";
import { escalationsIn, ESCALATION, FIX_LOOP, isSessionDoc, inHandler, JUDGE, lookWord, loopIdle, loopIdleSentence, loopRounds, NO_DOCUMENTS, progressWords, subTasks, NOT_RUN_IN_ROUND, messagesThrough, passWords, roundShown, sessionLook, sessionsOf, statusWords } from "../../item/nodeGraph";
import { stepsOf, taskName } from "../../item/paths";
import { materialized, planTaskPath } from "../../item/chainValues";
import { isScopeTask, roundWords, scopeLead, scopesView } from "../../item/scopeView";
import { placeUrl, selPath, type Place } from "../../item/url";
import { useEventLog } from "../../item/useEvents";
import { agentEntries, byState, PROMPT_NOT_SHOWN, subagentMeta, subagentSaid } from "../../item/subagents";
import { useSessionSubagents, useSubagentDetail } from "../../item/useSubagents";
import { LogLines } from "../log/LogLines";
import { useLog } from "../log/useLog";
import { ScreenHeader } from "../nav/ScreenHeader";
import { ChoiceSheet, useSheet } from "../nav/Sheet";
import { Block, Facts, TabStrip } from "../ui/Rows";
import type { PlaceProps } from "./NodeScreen";
import "./node.css";
import { Chip } from "../ui/Chip";
import { Button } from "../../ui/Button";

type TaskTab = "overview" | "log" | "config" | "thread";
const SOURCES = ["all", "agent", "tool", "sys", "stdout"] as const;

/** A task of a node, or the node's escalation (W17 brief E): its attempts, and Overview / Log / Config, with Thread first on an escalation. */
export function TaskScreen({ item, version, events, docs, place, node: nodeId, now, setPlace }: PlaceProps & { place: Place & { sel: { kind: "task"; node: string; step: string; task: string } } }) {
  const navigate = useNavigate();
  const path = selPath(place.sel)!;
  const esc = place.sel.step === ESCALATION;
  const apiNode = findNode(item.chain_definition.nodes, nodeId)!;
  // In a fix-loop node the screen is one round's, as the desktop's pane is: a task and the judge as the round
  // measured, the repair as it went on to the next.
  const loop = !esc && place.sel.step === FIX_LOOP ? (place.sel.task === JUDGE ? "judge" : "repair") : null;
  const rounds = esc ? undefined : loopRounds(item, apiNode);
  const r = rounds && roundShown(item, apiNode, place.round);
  const all = esc ? escalationsIn(item, nodeId) : sessionsOf(item, path);
  const sessions = r ? all.filter((s) => s.round === (loop === "repair" ? r : r - 1)) : all;
  // A changed-test-scope task runs a session per scope: they are its scopes, not attempts at it.
  const view = !esc && !loop && isScopeTask(item, path) ? scopesView(item, path, r ?? 1, now) : null;
  const chips = view?.rows.flatMap((row) => row.chips) ?? [];
  // One repository: nothing to tell apart or put in order, so it is not named, as the desktop's frame has it.
  const solo = view?.rows.length === 1;
  // A run the round made of a scope before its newest one: no scope names it any more.
  const earlier = view ? sessions.filter((s) => !chips.some((c) => c.session?.id === s.id)) : [];
  // An escalation's picker is per thread: it shows that thread through its last turn.
  const wanted = place.attempt ? (esc ? sessions.map((s) => s.thread).lastIndexOf(place.attempt) : sessions.findIndex((s) => s.attempt === place.attempt)) : -1;
  // A changed-test-scope task is all of its scopes: one that failed, or still runs, speaks for it, whichever ran last.
  const at: WorkerSession | undefined = wanted >= 0 ? sessions[wanted] : (view && scopeLead(view)) || sessions.at(-1);
  const look = sessionLook(at, now);
  const tabs: { id: TaskTab; label: string }[] = [...(esc ? [{ id: "thread" as const, label: "Thread" }] : []), { id: "overview", label: "Overview" }, { id: "log", label: "Log" }, { id: "config", label: "Config" }];
  const tab = (tabs.some((t) => t.id === place.tab) ? place.tab : tabs[0].id) as TaskTab;
  const name = esc ? "escalation" : loop || inHandler(path) ? taskName(path) : place.sel.task;
  const mine = docs.filter((d) => at && (isSessionDoc(d, at) || (d.hook_point === path && d.attempt === at.attempt)));
  const kind = at?.model ? "agent task" : "task";
  // A node the chain ran again reads one pass at a time: the screen says which.
  const pass = esc ? "" : passWords(item, nodeId, place.pass);
  const lead = (pass && `${pass} · `) + (esc ? `handler · ${kind}` : !r ? kind : loop === "judge" ? `fix-loop judge · after round ${r}` : loop === "repair" ? `fix-loop repair · between rounds ${r} and ${r + 1}` : `${kind} · round ${r}${rounds.total ? ` of ${rounds.total}` : ""}`);
  // A round that is over did not run what it has no session for; the newest may still get to it.
  const unrun = !at && !!r && (!!loop || r < rounds.latest);
  const state = at
    ? `${lead} · ${lookWord(look)}${!view && sessions.length > 1 ? ` · attempt ${sessions.indexOf(at) + 1} of ${sessions.length}` : ""}`
    : unrun ? `${lead} · ${loop ? loopIdle(apiNode, loop, r, rounds, events) : "not run in this round"}` : "task · not started";
  const steps = stepsOf(apiNode).steps;
  const si = steps.findIndex((s) => s.id === place.sel.step);
  const before = si > 0 ? `step ${steps[si - 1].id}` : (() => { const i = item.chain_definition.nodes.findIndex((n) => n.id === nodeId); return i > 0 ? item.chain_definition.nodes[i - 1].id : null; })();
  const judged = (item.judge_stop_note ?? []).filter((j) => j.node_id === nodeId);
  // The plan's sub-tasks sit on the one task that works through it, as the desktop's pane has them.
  const plan = !esc && !loop && planTaskPath(materialized(item)) === path ? item.progress : null;
  const subagents = useSessionSubagents(item.id, at?.id ?? "", at?.status === "running", !!at && tab === "overview" && (at.harness != null || at.model != null));
  const summary = at?.session_summary_ref ? docs.find((d) => d.path === at.session_summary_ref) : undefined;

  return (
    <>
      <ScreenHeader />
      <div className="ph-content">
        <div className="ph-node-head">
          <p className="ph-crumb">{item.bead_id ?? item.id.slice(0, 8)} › {nameOf(item.chain_definition.nodes, nodeId)}{esc ? "" : ` › ${place.sel.step}`}</p>
          <h1 className="ph-node-title">{breakable(name)}</h1>
          <p className={`ph-node-sub${look.state === "failed" ? " ph-tone-bad" : look.running ? " ph-tone-info" : ""}`}>{state}</p>
        </div>
        <TabStrip label="Task" tabs={tabs} value={tab} onChange={(t) => setPlace({ tab: t === tabs[0].id ? undefined : t })} />
        {!view && sessions.length > 1 && (
          <div className="ph-attempts" role="group" aria-label="Attempts">
            {sessions.map((s, i) => (
              <button key={s.id} type="button" className={`ph-attempt${s === at ? " ph-is-on" : ""}`} aria-pressed={s === at} onClick={() => setPlace({ attempt: s === sessions.at(-1) ? undefined : esc ? s.thread : s.attempt })}>
                {esc ? `thread ${s.thread}` : `#${i + 1}`} · {sessionLook(s, now).running ? "running" : lookWord(sessionLook(s, now))}
              </button>
            ))}
          </div>
        )}
        {view && tab === "overview" && (
          <Block title="Scopes">
            {chips.length > 0 && <p className="ph-note">{roundWords(view).scopes}{!solo && ` · ${roundWords(view).repos}`}</p>}
            {view.rows.map((row) => (
              <div key={row.name} className="ph-scope-repo">
                {/* With no scopes the note is all a lone repository has to say: waiting, or not reached. */}
                {(!solo || !row.chips.length) && <p className="ph-note">{!solo && <><span className="ph-mono">{row.name}</span> · </>}{row.note}</p>}
                <div className="ph-list">
                  {row.chips.map((c) => (
                    <button key={c.key} type="button" className="ph-row ph-task-row" onClick={() => navigate(placeUrl(item.id, { node: nodeId, sel: place.sel, round: place.round, pass: place.pass, scope: c.key }))}>
                      <span className="ph-row-text">
                        <span className="ph-row-label ph-mono">{c.setup ? c.name : c.command}</span>
                        <span className="ph-row-hint">{c.state === "done" ? ["done", c.meta].filter(Boolean).join(" · ") : c.meta || c.state}{c.fresh ? " · new this round" : ""}</span>
                      </span>
                      <ChevronRight size={16} className="ph-chev" aria-hidden="true" />
                    </button>
                  ))}
                </div>
              </div>
            ))}
            {earlier.length > 0 && (
              <div className="ph-attempts" role="group" aria-label="Earlier runs this round">
                {earlier.map((s, i) => (
                  <button key={s.id} type="button" className={`ph-attempt${s === at ? " ph-is-on" : ""}`} aria-pressed={s === at} onClick={() => setPlace({ attempt: s.attempt })}>
                    earlier run {i + 1}{s.command ? ` · ${s.command}` : ""} · {lookWord(sessionLook(s, now))}
                  </button>
                ))}
              </div>
            )}
          </Block>
        )}
        {tab === "overview" && (
          at ? (
            <>
              <Facts rows={[
                ["state", statusWords(at)],
                ...(at.harness ? ([["harness", <span key="h" className="ph-mono">{at.harness}</span>]] as [string, React.ReactNode][]) : []),
                ...(at.model ? ([["model", <span key="m" className="ph-mono">{at.model}</span>]] as [string, React.ReactNode][]) : []),
                ["path", <span key="p" className="ph-mono">{path}</span>],
                ...(plan ? ([["progress", progressWords(plan, !!look.running)]] as [string, React.ReactNode][]) : []),
                ...(at.wall_ms != null ? ([["duration", elapsed(at.wall_ms)]] as [string, React.ReactNode][]) : []),
                ...(r && !loop ? ([["round", `${r}${rounds.total ? ` of ${rounds.total}` : ""}`]] as [string, React.ReactNode][]) : []),
              ]} />
              {plan?.tasks?.length ? (
                <Block title={`Progress · ${subTasks(plan.tasks.length)}`}>
                  <ol className="ph-subtasks" aria-label="Sub-tasks">
                    {plan.tasks.map((t) => (
                      <li key={t.n} className={`ph-subtask ph-is-${t.state}`} aria-current={t.state === "current" ? "step" : undefined}>
                        <span className="ph-subtask-n ph-mono">{t.n}</span>
                        <span className="ph-subtask-title">{t.title}</span>
                        <span className="ph-subtask-meta">{t.state === "current" ? "current" : t.state === "done" ? (t.sha ? <span className="ph-mono">{t.sha}</span> : "done") : null}</span>
                      </li>
                    ))}
                  </ol>
                </Block>
              ) : null}
              {subagents?.length ? <Subagents key={at.id} workItemId={item.id} sessionId={at.id} list={subagents} onOpen={(agent) => setPlace({ tab: "log", agent })} /> : null}
              <Block title="Result">
                <Facts rows={[
                  ...(at.tokens_in != null ? ([["tokens", tokenText(at)]] as [string, React.ReactNode][]) : []),
                  ...(at.cost_usd != null ? ([["cost", usd(at.cost_usd, true, at.cost_estimated)]] as [string, React.ReactNode][]) : []),
                  ...(summary ? ([["summary", <button key="s" type="button" className="ph-linkbtn" onClick={() => navigate(`?doc=${encodeURIComponent(summary.document_id)}`)}>{summary.title}</button>]] as [string, React.ReactNode][]) : []),
                ]} />
              </Block>
              {judged.length > 0 && judged.map((j, i) => (
                <Block key={i} title="Findings the judge stopped chasing">
                  <p className="ph-note">{j.reasoning}</p>
                  <ul className="ph-findings">{j.findings.map((f, k) => <li key={k}><span className="ph-mono">{f.severity}</span> {f.file ? `${f.file}${f.line ? `:${f.line}` : ""} · ` : ""}{f.message}</li>)}</ul>
                </Block>
              ))}
              <Block title="Documents">
                {mine.length ? (
                  <div className="ph-list">
                    {mine.map((d) => (
                      <button key={d.document_id} type="button" className="ph-row" onClick={() => navigate(`?doc=${encodeURIComponent(d.document_id)}`)}>
                        <span className="ph-row-text"><span className="ph-row-label">{d.title}</span><span className="ph-row-hint ph-mono">{d.path}</span></span>
                      </button>
                    ))}
                  </div>
                ) : <p className="ph-note">{NO_DOCUMENTS}</p>}
              </Block>
            </>
          ) : unrun ? (
            <p className="ph-note">{loop && r ? loopIdleSentence(apiNode, loop, r, rounds, events) : NOT_RUN_IN_ROUND}</p>
          ) : (
            <Block title="When it runs">
              <p className="ph-note">{before ? `After ${before} finishes.` : "When the item starts."} It has no attempt yet.</p>
            </Block>
          )
        )}
        {tab === "log" && <TaskLog workItemId={item.id} session={at} agent={place.agent} />}
        {tab === "config" && (
          <Facts rows={[
            ["path", <span key="p" className="ph-mono">{path}</span>],
            ...(at?.model ? ([["model", <span key="m" className="ph-mono">{at.model}</span>]] as [string, React.ReactNode][]) : []),
            ...(at ? ([["attempt", String(at.attempt)]] as [string, React.ReactNode][]) : []),
            ...(at?.head_sha ? ([["head", <span key="h" className="ph-mono">{at.head_sha.slice(0, 10)}</span>]] as [string, React.ReactNode][]) : []),
          ]} />
        )}
        {/* The thread is the agent chat, a screen of its own; a server with no chat keeps the thread here. */}
        {tab === "thread" && (item.chat
          ? <><p className="ph-note">The escalation's thread is the chat with the agent.</p><Button className="ph-btn" onClick={() => navigate(`/work-items/${encodeURIComponent(item.id)}?chat=1`)}>Open the chat</Button></>
          : <Thread item={item} version={version} node={nodeId} upTo={at === sessions.at(-1) && !item.earlier_pass ? undefined : at} />)}
      </div>
    </>
  );
}

/** A sub-agent's prompt behind a disclosure, fetched whole when it is opened. */
function Prompt({ workItemId, sessionId, agent }: { workItemId: string; sessionId: string; agent: string }) {
  const { detail, load } = useSubagentDetail(workItemId, sessionId, agent);
  return (
    <details className="ph-subagent-prompt" onToggle={(e) => { if (e.currentTarget.open) load(); }}>
      <summary>Prompt</summary>
      {detail === null ? <p className="ph-note">Reading…</p>
        : detail === "failed" ? <p className="ph-note">Could not read this sub-agent's prompt.</p>
        : detail.prompt ? <pre className="ph-prompt">{detail.prompt}</pre>
        : <p className="ph-note">{PROMPT_NOT_SHOWN}</p>}
    </details>
  );
}

/** A task's sub-agents, by state as the desktop's Overview has them: Running, Did not finish, and Finished folded
 *  until it is opened (open at once when it is all there is). A row opens the Log filtered to it. */
function Subagents({ workItemId, sessionId, list, onOpen }: { workItemId: string; sessionId: string; list: Subagent[]; onOpen: (agent: string) => void }) {
  // Once Finished has been open or shut, it stays that way: a new sub-agent arriving does not fold it under the reader.
  const [finishedOpen, setFinishedOpen] = useState<boolean | null>(null);
  const { running, unfinished, finished } = byState(list);
  // A group says what its rows are, so only the unfinished ones carry their own status word.
  const rows = (group: Subagent[], label: string, withStatus: boolean) => (
    <ul className="ph-list ph-subagent-list" aria-label={label}>
      {group.map((a) => {
        const said = subagentSaid(a);
        return (
          <li key={a.id} className="ph-subagent">
            <button type="button" className="ph-row ph-task-row" onClick={() => onOpen(a.id)}>
              <span className="ph-row-text">
                <span className="ph-row-label">{a.description}</span>
                <span className="ph-row-hint">{subagentMeta(a, withStatus)}</span>
                <span className="ph-visually-hidden"> — open its log</span>
              </span>
              <ChevronRight size={16} className="ph-chev" aria-hidden="true" />
            </button>
            {said && <p className="ph-note ph-subagent-said">{said}</p>}
            <Prompt workItemId={workItemId} sessionId={sessionId} agent={a.id} />
          </li>
        );
      })}
    </ul>
  );
  return (
    <Block title="Sub-agents">
      {running.length > 0 && (
        <div className="ph-subagent-group">
          <h3 className="ph-subagent-head"><span className="ph-subagent-dot ph-is-live" aria-hidden />Running <span className="ph-subagent-n">{running.length}</span></h3>
          {rows(running, "Running sub-agents", false)}
        </div>
      )}
      {unfinished.length > 0 && (
        <div className="ph-subagent-group">
          <h3 className="ph-subagent-head"><span className="ph-subagent-dot ph-is-bad" aria-hidden />Did not finish <span className="ph-subagent-n">{unfinished.length}</span></h3>
          {rows(unfinished, "Sub-agents that did not finish", true)}
        </div>
      )}
      {finished.length > 0 && (
        <details className="ph-subagent-group ph-subagent-fold" open={finishedOpen ?? (!running.length && !unfinished.length)} onToggle={(e) => setFinishedOpen(e.currentTarget.open)}>
          <summary className="ph-subagent-head"><span className="ph-subagent-dot ph-is-ok" aria-hidden />Finished <span className="ph-subagent-n">{finished.length}</span></summary>
          {rows(finished, "Finished sub-agents", false)}
        </details>
      )}
    </Block>
  );
}

export function TaskLog({ workItemId, session, agent: start }: { workItemId: string; session?: WorkerSession; /** The sub-agent the log opens filtered to. */ agent?: string }) {
  const [src, setSrc] = useState<(typeof SOURCES)[number]>("all");
  const running = session?.status === "running" || session?.status === "pending";
  const { lines, error, subagents } = useLog(workItemId, session?.id ?? null, !!running);
  const [agent, setAgent] = useState<string | undefined>(start);
  const sheet = useSheet();
  const agents = agentEntries(subagents, lines ?? []);
  const shown = (lines ?? []).filter((l) => (src === "all" || l.src === src) && inAgent(l, agent));
  // Two sub-agents given the same description are told apart by id.
  const name = (a: (typeof agents)[number]) => (agents.filter((b) => b.label === a.label).length > 1 ? `${a.label} (${a.id})` : a.label);
  const now = !agent ? "All" : agent === "main" ? "Main" : agents.find((a) => a.id === agent)?.label ?? agent;
  return (
    <>
      <div className="ph-chips ph-chips-inline" role="group" aria-label="Sources">
        {SOURCES.map((s) => <Chip key={s} pressed={src === s} onClick={() => setSrc(s)}>{s}</Chip>)}
        <span className="ph-spacer" />
        <span className="ph-count">{lines ? `${lineCount(lines.length)}${running ? " · following" : ""}` : session ? "Reading…" : lineCount(0)}</span>
      </div>
      {(agents.length > 0 || agent) && (
        <div className="ph-chips ph-chips-inline">
          <Chip pressed={!!agent} onClick={() => sheet.open("agent")}>agent: {now} ▾</Chip>
        </div>
      )}
      {sheet.is("agent") && (
        <ChoiceSheet
          title="Show lines from"
          value={agent ?? "all"}
          options={[{ value: "all", label: "All" }, { value: "main", label: "Main" }, ...agents.map((a) => ({ value: a.id, label: name(a), hint: a.hint ?? a.type }))]}
          onPick={(v) => { setAgent(v === "all" ? undefined : v); sheet.close(); }}
          onClose={sheet.close}
        />
      )}
      {error ? <p className="ph-note">{error}</p> : <LogLines lines={shown} empty="No lines to show. Clear the filter, or the task has not started." />}
    </>
  );
}

/** The node's escalation thread: every message through the picked thread's last turn, by thread and turn. */
function Thread({ item, version, node, upTo }: { item: PlaceProps["item"]; version: string; node: string; upTo?: WorkerSession }) {
  const events = useEventLog(item.id, version);
  const all = (events ?? []).filter((e) => e.type === "escalation_message" && (e.node_id ?? node) === node).map((e) => ({ thread: Number(e.payload.thread ?? 1), turn: Number(e.payload.turn ?? 1), who: e.payload.auto ? "kraft" : "you", text: String(e.payload.message ?? ""), at: e.created_at, node, session: typeof e.payload.session_id === "string" ? e.payload.session_id : null }));
  const turns = all.slice(0, messagesThrough(all, upTo, item));
  if (events == null) return <p className="ph-note">Reading the thread…</p>;
  if (!turns.length) return <p className="ph-note">No messages yet.</p>;
  return (
    <>
    {turns.length < all.length && <p className="ph-note">{all.length - turns.length} later {all.length - turns.length === 1 ? "message" : "messages"} after this thread.</p>}
    <ol className="ph-turns">
      {turns.map((t, i) => (
        <li key={i} className="ph-turn">
          <p className="ph-turn-head"><span className="ph-mono">thread {t.thread} · turn {t.turn}</span><span>{ago(t.at)}</span></p>
          <p className="ph-turn-who ph-mono">{t.who}</p>
          <p className="ph-turn-text">{t.text}</p>
        </li>
      ))}
    </ol>
    </>
  );
}
