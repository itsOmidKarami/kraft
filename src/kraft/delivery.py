"""Delivering a person's message to an item's idle open agent.

A message reaches an agent that is already running, so there is no launch: the turn is a row of
its own on the agent's thread, and the agent is sent the message through its supervisor
(`supervisor.Supervisor.begin_turn`). `deliver` is the one function for it, and what it decides
is decided in **one write**, so a close, a stop or another message that lands at the same moment
wins or loses by the database and never by a read taken a moment before:

* it declines when the agent is closing, a turn is live, or a person has the session open
  (`takeover`). A message turned away for `closing` keeps its `waiting` record, which the closing
  action resubmits or returns (`lifecycle._resubmit_when_closed`); the others are the caller's to
  return;
* it refuses through the pre-turn check (`escalate.turn_refusal`, and for an ACP harness
  `escalate.acp_refusal`), keeping the refusal on the message;
* it reopens, writing nothing, when the rules the agent was launched under are no longer the
  item's (`escalate.policy_hash`): an agent runs under the rules it started with, so the caller
  closes it and starts a new one;
* otherwise it consumes the waiting message, creates the turn's row, records the
  `escalation_message`, names the turn on the agent's record (conditional on the agent being
  idle and open) and moves the row to running.

Nothing that holds a slot lives between turns. The turn takes the local worker's slot on its
own session ref before the write and gives it back when the turn ends (`release_slot`, never the
launch's `release`, which would forget the agent's control): once the turn has begun the slot is
the turn's, released when its `done` is set, even if the caller was cancelled meanwhile; a
delivery that ends before the turn begins releases it itself. The caller holds the walk's slot
through `deps.spawn`. An idle agent holds neither.
"""

from __future__ import annotations

import asyncio
import dataclasses
import logging

from kraft import escalate, events, executor, ids, inplace, store, supervisor, takeover
from kraft.adapters import subprocess as _sp
from kraft.store import chat as _chat
from kraft.vocab import EscalationEvent

logger = logging.getLogger(__name__)

DELIVERED, DECLINED, REFUSED, WITHDRAWN, REOPEN = (
    "delivered",
    "declined",
    "refused",
    "withdrawn",
    "reopen",
)
#: `Outcome.why` of a decline.
CLOSING, TURN_LIVE, TAKEN_OVER = "closing", "turn live", "taken over"
#: `Outcome.why` of a reopen: the rules changed, or no supervisor holds the agent.
RULES, NO_SUPERVISOR, NO_AGENT = "rules", "no supervisor", "no agent"


@dataclasses.dataclass(frozen=True)
class Outcome:
    kind: str
    #: Why a message was declined or the agent must reopen.
    why: str = ""
    #: The turn's status once it ended, when it was delivered.
    status: str = ""
    #: A refusal, as the message keeps it.
    reason: str = ""


async def deliver(
    db,
    run_dirs,
    *,
    work_item_id: str,
    message: str,
    launch,
    message_id: int,
    cursor: int,
) -> Outcome:
    """Send `message` (the waiting record `message_id`) to the item's idle open agent as a turn
    of its own, and wait for the turn to end. `cursor`: the item's newest event as the caller
    read it, which a self-retry the turn asks for is judged after."""
    wid = work_item_id
    row = db.read(lambda c: c.execute("SELECT * FROM work_items WHERE id = ?", (wid,)).fetchone())
    rec = db.read(lambda c: store.agents.get(c, wid))
    if rec is None:
        return Outcome(REOPEN, NO_AGENT)
    # The cheap look first, for no slot to be waited for on an agent that cannot take the turn;
    # the write below decides.
    if rec.closing:
        return Outcome(DECLINED, CLOSING)
    if not rec.idle:
        return Outcome(DECLINED, TURN_LIVE)
    sup = supervisor.get(wid)
    if sup is None or sup.launch.session_id != rec.launch_session_id:
        return Outcome(REOPEN, NO_SUPERVISOR)

    await executor.restore_pins(row)
    new_hash = escalate.policy_hash(db, row, launch)
    policy = escalate._node_policy(row) if row["current_node_id"] else None
    resolved = (
        escalate._turn_runtime(db, row, launch, policy, new_thread=False)
        if policy is not None
        else None
    )
    if new_hash is None or new_hash != rec.policy_hash or resolved is None:
        return Outcome(REOPEN, RULES)
    inv, harnesses = resolved
    h = harnesses.valid.get(rec.harness)
    try:
        sandbox = executor.item_sandbox(row, launch)
    except executor.SandboxUnresolved:
        return Outcome(REOPEN, RULES)

    turn_sid = db.read(lambda c: store.new_session_id(c, wid))
    ref = ids.session_ref(wid, turn_sid)
    link = sup.link
    # The turn's own slot, on its own ref: the message stays `waiting` while there is none.
    said = _sp._said_waiting(
        db, wid, {"hook_point": "escalation", "node_id": row["current_node_id"]}
    )
    await link.take_waiting(ref, said)
    #: Whether the turn began: from then its slot is the turn's, given back when the turn ends.
    handed = False
    try:
        worktree = inplace.item_folder(run_dirs, row)
        begun = await escalate.begin_turn(
            db,
            run_dirs,
            row=row,
            launch=launch,
            worktree=worktree,
            thread=rec.thread,
            session_id=turn_sid,
            agent_open=True,
        )
        begun.files.folder.mkdir(parents=True, exist_ok=True)
        merge_node = escalate._walk().merge_node_tips(db, wid, row, worktree, launch=launch)
        prompt = escalate.turn_prompt(
            db, row, message=message, auto=False, sandbox=sandbox, bound=True
        )
        runtime = escalate._thread_runtime(db, wid, rec.thread)

        async def commit_and_begin():
            outcome = await db.write(
                lambda c: _write(
                    c,
                    wid=wid,
                    mid=message_id,
                    message=message,
                    launch=launch,
                    sup=sup,
                    turn_sid=turn_sid,
                    files=begun.files,
                    tips=begun.tips,
                    merge_node=merge_node,
                    new_hash=new_hash,
                    runtime=runtime,
                    h=h,
                    model=inv.model,
                )
            )
            if outcome.kind != DELIVERED:
                return outcome, None
            try:
                turn = await sup.begin_turn(
                    turn_sid,
                    begun.files.log,
                    prompt,
                    idle_s=_sp.IDLE_MINUTES * 60 if _sp.IDLE_MINUTES else None,
                    cursor=cursor,
                )
                # In here, not after the `await` of this unit: a cancel that lands during it
                # raises at that await, and the turn it let begin must keep its slot. Every end
                # of a turn (its end, a close, an exit, a settle) sets `done`.
                nonlocal handed
                handed = True
                turn.done.add_done_callback(lambda _f: link.release_slot(ref))
                return outcome, turn
            except RuntimeError:
                # The agent closed between the write and here: the row never ran.
                await sup.settle_unwatched_turn("the agent closed before its turn began")
                return Outcome(DELIVERED, status="failed"), None

        # The commit and the supervisor's start of the turn are one unit a cancel (a door's
        # stop) does not split: a turn row committed and never begun would stay `running`, and
        # the agent would answer every message with a 409 until a person pressed Stop.
        outcome, turn = await _sp.uncancellable(commit_and_begin())
        if turn is None:
            return outcome
        # Shielded: a cancelled walk task must not cancel the supervisor's future.
        return Outcome(DELIVERED, status=await asyncio.shield(turn.done))
    finally:
        if not handed:
            link.release_slot(ref)


def _write(
    c,
    *,
    wid,
    mid,
    message,
    launch,
    sup,
    turn_sid,
    files,
    tips,
    merge_node,
    new_hash,
    runtime,
    h,
    model,
) -> Outcome:
    """The delivery's one transaction (see the module's account of it). Everything that can
    decline, refuse or reopen is checked before the first write, so those return with nothing
    written but a refusal's own record."""
    rec = store.agents.get(c, wid)
    if rec is None:
        return Outcome(REOPEN, NO_AGENT)
    if rec.closing_at is not None:
        return Outcome(DECLINED, CLOSING)
    if rec.current_turn_sid is not None:
        return Outcome(DECLINED, TURN_LIVE)
    row = c.execute("SELECT * FROM work_items WHERE id = ?", (wid,)).fetchone()
    if takeover.lock_live(row):
        return Outcome(DECLINED, TAKEN_OVER)
    waiting = _chat.waiting(c, wid)
    if waiting is None or waiting["id"] != mid:
        return Outcome(WITHDRAWN)
    refusal = escalate.turn_refusal(None, row, launch, conn=c, harness=False)
    if refusal is None and h is not None and h.kind == "acp":
        refusal = escalate.acp_refusal(
            escalate._On(c), row, h, model, store.effective_budget(row, launch.budget)
        )
    if refusal is not None:
        _chat.refuse(c, wid, reason=refusal.reason, breach=refusal.breach, message_id=mid)
        return Outcome(REFUSED, reason=refusal.reason)
    if new_hash != rec.policy_hash:
        return Outcome(REOPEN, RULES)
    # The turn's row is the launch's, on the agent's thread: its pid and process identity are
    # the driver's, which a Stop signals, and its command, harness and model are what ran.
    launched = c.execute(
        "SELECT pid, pid_start_time, command, harness, sandbox, model, runner, acp "
        "FROM worker_sessions WHERE work_item_id = ? AND id = ?",
        (wid, rec.launch_session_id),
    ).fetchone()
    if launched is None:
        return Outcome(REOPEN, NO_AGENT)
    node_id = row["current_node_id"]
    turn = store.escalation_thread_turn_count(c, wid, rec.thread) + 1  # before its own row
    store.create_session(
        c,
        id=turn_sid,
        work_item_id=wid,
        node_id=node_id,
        hook_point="escalation",
        log_path=str(files.log),
        result_path=str(sup.launch.result_path),
        round=0,
        thread=rec.thread,
        command=launched["command"],
        harness=launched["harness"],
        sandbox=launched["sandbox"],
        model=launched["model"],
        runner=launched["runner"],
        acp=bool(launched["acp"]),
        takes_checkout=True,
        tips=tips,
        chat_message_id=mid,
    )
    events.append(
        c,
        wid,
        EscalationEvent.ESCALATION_MESSAGE,
        escalate.message_payload(
            turn_sid, message, False, rec.thread, turn, runtime, merge_node=merge_node
        ),
        node_id=node_id,
    )
    if not store.agents.set_turn(c, wid, turn_sid):
        raise RuntimeError("the open agent's turn was taken inside the delivery's own write")
    store.session_running(
        c, turn_sid, launched["pid"], launched["pid_start_time"], work_item_id=wid
    )
    return Outcome(DELIVERED)
