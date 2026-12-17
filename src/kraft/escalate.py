"""Escalate to Kraft-Agent (docs/superpowers/specs/2026-09-10-escalate-to-kraft-agent-design.md).

One escalation turn dispatches through the same `_subprocess.run_task`
engine every chain node uses, `--resume`d once a thread exists. The
dispatch is deliberately not a Kraft worker (`identify_as_worker=False`):
`client.resolve_context()` then resolves it the same as a human's own
session standing in the worktree, which is what lets it call
`kraft item retry` on the very item it is escalating without any change to
`client.context._forbid_self_action`.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

from kraft import caps, events, executor, ids, inplace, item_paths, reviewed_head, store
from kraft import config as _config
from kraft import harness as _harness
from kraft import policy as _policy
from kraft import usage as _usage
from kraft.acp import launch as _acp
from kraft.adapters import agent as _agent
from kraft.adapters.forge.models import OPEN_THREADS_LINE, OPEN_THREADS_NOTE
from kraft.executor import LaunchContext, stops
from kraft.remote import placement as _placement
from kraft.store import chat as _chat
from kraft.templates.models import AgentTask, GateNode, TaskKind
from kraft.vocab import LIVE, ChainEvent, EscalationEvent, GateEvent, LimitEvent, WorkItemEvent
from kraft.vocab.sql import in_list
from kraft.worker import callback as _callback
from kraft.worker import steering as _steering

logger = logging.getLogger(__name__)

_SESSIONS = ".engineering/sessions"

#: Prepended to every turn's prompt, regenerated fresh each call rather than
#: diffed against a prior turn -- the live state is always correct to hand
#: over, which is the simplest way to guarantee an agent resuming a thread
#: from an earlier episode is never told something stale.
_MANUAL_OPENING = (
    "This is an escalation: a human is asking you to help resolve a Kraft "
    "work item that is stopped and waiting on a person. The state below is "
    "current as of right now -- if it differs from what you remember from an "
    "earlier turn on this same item, trust this over your memory.\n"
)
_AUTO_OPENING = (
    "This is an automatic escalation: Kraft itself is asking you to help "
    "resolve a work item that is stopped and waiting on a person, because "
    "nobody has acted on it yet. The state below is current as of right now "
    "-- if it differs from what you remember from an earlier turn on this "
    "same item, trust this over your memory.\n"
)
#: `{action_line}` for a `needs_human` item: `retry_work_item` accepts a
#: self-retry from exactly this session (lifecycle.py's
#: `work_item_self_retry_requested` deferral), so telling the agent it may
#: run `kraft item retry` itself is true for this status only.
_NEEDS_HUMAN_ACTION = (
    "You are not a Kraft worker session for this launch: if you resolve the "
    "problem, you may run `kraft item retry` yourself to resume the chain. "
    "If you are not confident it is fixed, say so and stop instead -- a "
    "human decides from there.\n"
)
#: `_NEEDS_HUMAN_ACTION` for a turn in a sandbox with no route to Kraft
#: (no `network:`): it cannot run `kraft` at all, so it reports instead.
_NEEDS_HUMAN_ACTION_NO_CHANNEL = (
    "You are running in a sandbox with no route to Kraft, so you cannot resume "
    "the chain yourself. If you resolve the problem, say so plainly, and a "
    "human retries it. If you are not confident it is fixed, say so and stop "
    "instead -- a human decides from there.\n"
)
#: `{action_line}` for a `paused` item (Kraft-k5ol widened `/escalate` to
#: accept one). Neither self-action route works here: `retry_work_item` 409s
#: on anything but `needs_human`, and `resume_work_item` 409s while *any*
#: escalation session is running, including this one -- unlike retry, it has
#: no self-caller carve-out. Telling the agent to run `kraft item retry` (the
#: needs_human wording) would send it at a route that refuses it; this
#: version asks it to report back instead of pretending it can act.
_PAUSED_ACTION = (
    "This item is paused, not stopped on an error -- a human parked it here "
    "deliberately, and resuming it is that human's call, not yours. You are "
    "not a Kraft worker session for this launch, but running `kraft item "
    "resume` or `kraft item retry` yourself will fail here (both refuse a "
    "paused item mid-escalation). Investigate and report what you find; say "
    "clearly whether you think it's ready to resume, and let a human run "
    "`kraft item resume` themselves.\n"
)
#: After `{action_line}` on every turn, manual or automatic, needs_human or
#: paused (Ruling 209, Kraft-s7c04.67): nothing pre-approves these verbs for
#: an escalation agent, so a person's own classifier would refuse the call,
#: and the turn hands the person the one command instead of trying.
_HANDS_OFF = (
    "You are not allowed to skip or abandon this work item yourself, for "
    "safety. If a person asks you to skip it, or you conclude skipping is "
    "right, say plainly that you may not take that action yourself, and give "
    "them the one command that does: `kraft item skip {work_item_id}` (or the "
    "Skip action on the board). Abandoning is theirs as well: `kraft item "
    'abandon --reason "..." --yes {work_item_id}`.\n'
)


#: The one push the turn's `git-push` grant covers (`kraft.grants`,
#: Kraft-9efnk.15): to this item's branch, named, never a plain `--force`.
_PUSH = (
    "If you push, push only this item's branch and name it: `git push "
    "--force-with-lease origin HEAD:{branch}`. A push that names no branch "
    "or uses a plain `--force` is not pre-approved.\n"
)


def _action_line(status: str, sandbox: dict | None) -> str:
    if status != "needs_human":
        return _PAUSED_ACTION
    return _NEEDS_HUMAN_ACTION if _callback.reachable(sandbox) else _NEEDS_HUMAN_ACTION_NO_CHANNEL


#: After `{action_line}` on a turn whose item stands on a merge node that
#: declares `on_merge_rejected`: what `walk.hold_after_escalation` does with a
#: commit, so the agent is not promised the merge it would otherwise expect.
_MERGE_NODE = (
    "Node {node_id} merges the merge request, so nothing you commit is merged "
    "in place: if you commit, Kraft sends the work item back to node "
    "{restart_from} and through its final review, where a person sees your "
    "change before it can merge, and `kraft item retry` restarts there "
    "whatever you name.\n"
)


def _merge_line(row) -> str:
    node = _walk().merge_node_of(row)
    if node is None:
        return ""
    return _MERGE_NODE.format(
        node_id=node.id, restart_from=node.node.on_merge_rejected.restart_from
    )


_STATE = (
    "{opening}"
    "Status: {status}\n"
    "Current node: {node_id}\n"
    "{reason_line}"
    "{judge_line}"
    "{description_line}"
    "\n"
    "{action_line}"
    "{merge_line}"
    "{hands_off}"
    "{push_line}"
    "\n"
    "The human's message:\n{message}"
)


def _description_line(row) -> str:
    return f"Description: {row['description']}\n" if row["description"] else ""


#: The most each part of a delivered turn's prompt that comes from the item may take, as JSON
#: writes it: its description, why it stopped (with what Kraft suggests) and the judge's read.
#: Each is cut past it, and says so (`_bounded`). With the message (`MESSAGE_MAX_BYTES`) and
#: Kraft's own text (under 2 KiB, plus the item's id, branch and node names) an open agent's
#: `message` frame carries 256 + 3 x 64 KiB and that: about 450 KiB of its 1 MiB. Only a
#: delivered turn is cut (`turn_prompt(bound=True)`): a launch writes a long instruction whole
#: to a file instead (`adapters.agent._bounded_instruction`).
PART_MAX_BYTES = 64 * 1024
#: The share of the stop's part that the suggested action's reason (the agent's own words) may
#: take; the stop's reason takes the rest. The action and its command are never cut.
SUGGESTED_MAX_BYTES = 16 * 1024


def _json_size(text: str) -> int:
    """`text`'s size as JSON writes it, without the quotes: a control character is six bytes
    there, and a character past the BMP twelve. A control frame is measured the same way."""
    return len(json.dumps(text)) - 2


def _bounded(text: str, what: str, limit: int = PART_MAX_BYTES) -> str:
    """`text`, or the longest head of it that fits `limit` with a note that it was cut. A
    `text` that ends a line still does."""
    size = _json_size(text)
    if size <= limit:
        return text
    end = "\n" if text.endswith("\n") else ""
    note = (
        f"\n[Kraft cut {what} here: it is {size} bytes as sent, and a delivered turn's prompt "
        f"carries at most {limit} of it.]{end}"
    )
    room = limit - _json_size(note)
    lo, hi = 0, min(len(text), room)
    while lo < hi:  # the longest head that fits `room`
        mid = (lo + hi + 1) // 2
        if _json_size(text[:mid]) <= room:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo] + note


def _last_stop(db, work_item_id: str, evts: list | None = None) -> dict:
    """The most recent `work_item_needs_human` event's payload, or `{}` -- the
    live answer to "why is this stopped", same reverse-scan idiom
    `kraft.executor.dispatch.last_measurement`/`needs_context_question`
    already use. `evts`, when given, is a timeline the caller already
    fetched (`gates.auto_escalate_stuck`'s single read, threaded through
    `dispatch`) -- read fresh only when nothing was handed in, which is
    every call from the manual `/escalate` route today."""
    evts = evts if evts is not None else db.read(lambda c: events.read_after(c, 0, work_item_id))
    for e in reversed(evts):
        if e["type"] == WorkItemEvent.NEEDS_HUMAN:
            return e["payload"]
    return {}


def _reason_line(stop: dict, status: str, *, bound: bool = False) -> str:
    """The `{reason_line}` `_STATE` slot, with the stop's `suggested_action`
    when it has one (Kraft-s7c04.27), so a turn starts from what the chain
    already concluded instead of rediscovering it. `needs_human` only -- a
    `paused` item's most recent `work_item_needs_human` reason (if it has one
    at all) belongs to whatever it stopped for *before* being paused, not to
    why it is paused now, so reporting it here would be stale or actively
    misleading (Kraft-k5ol code-review finding).

    `bound`: the reason and the suggestion's reason are cut to their shares of
    `PART_MAX_BYTES`, so the action and its command always survive."""
    if status != "needs_human":
        return ""
    reason = stop.get("reason") or "(no reason recorded)"
    before, marker, _ = reason.partition(OPEN_THREADS_LINE)
    if marker:
        reason = f"{before.rstrip()} {OPEN_THREADS_NOTE}".lstrip()
    suggested = stop.get("suggested_action")
    why = suggested["reason"] if suggested else ""
    if bound:
        share = PART_MAX_BYTES - SUGGESTED_MAX_BYTES if suggested else PART_MAX_BYTES
        reason = _bounded(reason, "why it stopped", share)
        why = _bounded(why, "the suggestion's reason", SUGGESTED_MAX_BYTES)
    line = f"Why it is stopped: {reason}\n"
    if suggested:
        line += (
            f"What Kraft suggests a person do: {suggested['action']} -- {why} "
            f"(`kraft item {suggested['action']}`)\n"
        )
    return line


#: Events that close an episode, so a judge verdict before one of them describes
#: a trend that is over. Modelled on `kraft.store.gates`' `_REJECTION_SPENT` --
#: deliberately NOT on `_reason` above, which has no boundary at all.
#: `node_started` stays out because `dispatch.measure_node` fires one per
#: measurement round.
_JUDGE_SPENT = (WorkItemEvent.RETRIED, GateEvent.APPROVED, GateEvent.REJECTED)


def _judge_line(db, work_item_id: str, node_id: str | None, evts: list | None = None) -> str:
    """The `{judge_line}` slot: the fix-loop judge's own read of why this node's
    rounds were not converging, or "" (Kraft-s7c04.5).

    The judge is asked to explain every verdict, its reasoning is already paid
    for, and nothing downstream read it -- so on 43717ee6 the escalation
    re-derived the root cause the judge had already named, 17 minutes and $3.72
    later.

    Bounded on two axes. `_JUDGE_SPENT`, because a verdict from a closed episode
    is stale rather than context; and on `node_id`, because `judge_verdict`
    payloads name their node and an earlier node's fix-loop trend says nothing
    about the node this escalation is actually about.
    """
    if node_id is None:
        return ""
    evts = evts if evts is not None else db.read(lambda c: events.read_after(c, 0, work_item_id))
    for e in reversed(evts):
        if e["type"] in _JUDGE_SPENT:
            return ""
        if e["type"] == ChainEvent.JUDGE_VERDICT and e["payload"].get("node_id") == node_id:
            reasoning = (e["payload"].get("reasoning") or "").strip()
            if not reasoning:
                return ""
            return f"What the fix-loop judge made of it: {reasoning}\n"
    return ""


def escalation_running(db, work_item_id: str) -> str | None:
    """The id of a `pending`/`running` escalation session for
    `work_item_id`, or None.

    Moved out of `kraft.api.routes.lifecycle` (Kraft-lpdd) so
    `kraft.executor.gates.auto_escalate_stuck` can run the same check
    `retry`, `resume`, `escalate`, and `skip` already do before
    dispatching a fresh agent into a worktree an escalation turn may
    already be live in.

    `retry` (lifecycle.py) also uses this to tell a caller apart from an
    *unrelated* second escalation turn: it compares the id this returns
    against the caller's own `X-Kraft-Session-Id` rather than excluding
    that session from the search here -- a genuine self-retry still has to
    be recognised as "an escalation turn is live", just handled differently
    (deferred, not refused) than a stranger's call landing mid-turn.

    Should two be live at once, the newer: a self-retry is the newest turn's.
    While an open agent runs a turn, that turn's row is the one: the agent's calls carry
    its launch id, which `store.agents.turn_of` maps to it.
    """
    rows = db.read(
        lambda c: c.execute(
            "SELECT id FROM worker_sessions WHERE work_item_id = ? AND hook_point = 'escalation' "
            f"AND status IN ({in_list(LIVE)}) ORDER BY rowid DESC",
            (work_item_id,),
        ).fetchall()
    )
    if not rows:
        return None
    rec = db.read(lambda c: store.agents.get(c, work_item_id))
    if rec is not None and rec.current_turn_sid in {r["id"] for r in rows}:
        return rec.current_turn_sid
    return rows[0]["id"]


def last_escalation_status(db, work_item_id: str) -> str | None:
    """The status of `work_item_id`'s most recently *created* escalation
    session, finished or still running -- unlike `escalation_running`, which
    only ever returns an id for a `pending`/`running` one. Lets
    `gates.auto_escalate_stuck` tell "the last turn asked a question and is
    still waiting on a human to answer it" (status `needs_context`) from "the
    last turn finished some other way and nobody has looked since"
    (Kraft-b52cm) -- the existing `needs_context:` reason guard only catches
    a *chain node's* needs_context stop, not the escalation session's own.
    """
    row = db.read(
        lambda c: c.execute(
            "SELECT status FROM worker_sessions WHERE work_item_id = ? "
            "AND hook_point = 'escalation' ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (work_item_id,),
        ).fetchone()
    )
    return row["status"] if row else None


def session_status(db, session_id: str, *, work_item_id: str) -> str | None:
    """The status of a single `worker_sessions` row by its own id, or None if
    no such session exists. `gates._current_run_escalation_session_id`'s
    counterpart: that picks out *which* session id belongs to the current
    run of `needs_human` stuckness (scoped by `RUN_BOUNDARY`), this reads
    that specific session's status rather than `last_escalation_status`'s
    unscoped "newest ever" (Kraft-b52cm)."""
    row = db.read(
        lambda c: c.execute(
            "SELECT status FROM worker_sessions WHERE work_item_id = ? AND id = ?",
            (work_item_id, session_id),
        ).fetchone()
    )
    return row["status"] if row else None


#: The escalation role, as an ordinary agent task
#: (`agent-roles-use-ordinary-agent-task-runtime-configuration`): its launch
#: resolves `harness:` through `adapters.agent.harness_profile` like every other
#: V1 agent launch, so the runtime is a `harnesses.yaml` profile -- its
#: executable and defaults -- and no field special to escalation exists.
#: Which profile is policy's `escalation_harness` (Kraft-wge0e), `claude`
#: unless a layer says otherwise; this constant's is only the default's. The
#: turn is a resumable conversation, so the thread id is read off the log with
#: the provider's own reader (`adapters.agent.log_reader`). A disabled or
#: missing profile stops the turn as a config error rather than substituting
#: another (`unavailable-selected-harness-needs-human`).
ESCALATION_TASK = AgentTask(
    id="escalation",
    kind=TaskKind.AGENT,
    harness=_policy.DEFAULT_ESCALATION_HARNESS,
    prompt="Help resolve a stopped work item.",
)


def item_harness(db, row) -> str | None:
    """The `harnesses.yaml` profile `row`'s own work last ran on, for an
    `escalation_harness: item` (Kraft-wge0e): the latest session of an agent
    task of an execution node -- a gate's reviewer and an escalation turn are
    not the item's work -- on the profile that task declares, or the one a
    fallback switched that session to (`launch_fallback`). None when no agent
    task of the item has run."""
    snapshot = store.materialized_chain_of(row)
    if snapshot is None:
        return None
    declared = {
        t.path: t.task.harness
        for n in snapshot.chain.nodes
        if not isinstance(n.node, GateNode)
        for t in n.tasks()
        if isinstance(t.task, AgentTask)
    }
    wid = row["id"]
    ran = db.read(
        lambda c: c.execute(
            "SELECT id, hook_point FROM worker_sessions WHERE work_item_id = ? ORDER BY rowid DESC",
            (wid,),
        ).fetchall()
    )
    last = next((r for r in ran if r["hook_point"] in declared), None)
    if last is None:
        return None
    switched = [
        e["payload"]["to"]["harness"]
        for e in db.read(lambda c: events.read_after(c, 0, wid))
        if e["type"] == LimitEvent.LAUNCH_FALLBACK
        and e["payload"].get("session_id") == last["id"]
        and e["payload"].get("to")
    ]
    return switched[-1] if switched else declared[last["hook_point"]]


async def _refused(
    db,
    run_dirs,
    *,
    session_id: str,
    row,
    log: str,
    record=None,
    chat_message_id: int | None = None,
) -> str:
    """An escalation turn that could not launch, recorded as its own session so
    the stop names why (the same shape `dispatch.config_error_session` gives a chain
    task). The row consumes the turn's chat message, if it has one, and only
    then is `record` (its `escalation_message`) written: a message withdrawn
    first raises `MessageWithdrawn` and leaves nothing."""
    from kraft import builtins as _builtins
    from kraft.executor.context import CONFIG_ERROR

    _, log_path, result_path = await _builtins.start_session(
        db,
        run_dirs,
        session_id=session_id,
        work_item_id=row["id"],
        node_id=row["current_node_id"],
        hook_point="escalation",
        round=0,
        chat_message_id=chat_message_id,
    )
    if record is not None:
        await record()
    return await _builtins.finish_session(
        db,
        log_path,
        result_path,
        session_id=session_id,
        work_item_id=row["id"],
        status=CONFIG_ERROR,
        log=log,
    )


@dataclasses.dataclass(frozen=True)
class Refusal:
    """Why the pre-turn check refuses a turn: `reason`, a person's sentence, and
    `breach`, the cap it hit -- `{scope, raisable, where}` and what else the cap
    says (`path`, `spent_usd`, `cap_usd`, `unknown_launches`) -- or None when
    no cap is at fault (no policy)."""

    reason: str
    breach: dict | None = None


class _On:
    """A connection read as `db.read` reads: the pre-turn check's form for a
    caller already inside a write."""

    def __init__(self, conn):
        self._conn = conn

    def read(self, fn):
        return fn(self._conn)


_DAILY_WHERE = "raise budget.daily_usd on Settings › Policy, or wait for local midnight"


def _caps_in_effect(budget, spend) -> str:
    """The caps an uncountable agent is refused under, by the names a person changes:
    the item's dollar cap, the daily one, and any `budget_usd` or `token_budget` a
    chain or the item's policy sets."""
    names = []
    if budget.work_item_usd is not None:
        names.append(f"the item's cap (budget.work_item_usd, ${budget.work_item_usd:g})")
    if budget.daily_usd is not None:
        names.append(f"budget.daily_usd (${budget.daily_usd:g})")
    if spend.usd and not names:
        names.append("budget_usd")
    if spend.tokens:
        names.append("token_budget")
    return ", ".join(names)


def breach_facts(breach, work_item_id: str, *, scoped: bool = True) -> dict:
    """A spend cap's breach as a refused message keeps it: its scope, whether
    `/budget/raise` takes it from the message (`raisable`), and where a person
    changes it otherwise (`where`). `scoped`: a chain or policy scope's cap
    (`caps.budget_breach`) hit it, not the item's own (`budget.work_item_usd`,
    which refuses spend an ACP agent never reported under the same shape)."""
    facts = {
        k: v
        for k, v in breach.model_dump().items()
        if k in ("scope", "path", "spent_usd", "cap_usd", "unknown_launches")
    }
    if isinstance(breach, caps.WorkItemBreach):
        where = f"raise this item's own cap (`kraft item raise-budget {work_item_id} --usd N`)"
        raisable = True
    elif isinstance(breach, caps.UsdBreach) and not breach.path:
        raisable = True
        if not breach.unknown_launches:
            where = "raise the item-wide budget_usd of this item's policy"
        elif scoped:
            where = "clear the item-wide budget_usd: spend a harness never reported passes no cap"
        else:
            where = (
                f"clear this item's own cap (`kraft item raise-budget {work_item_id} --usd none`): "
                "spend a harness never reported passes no cap"
            )
    elif isinstance(breach, caps.DailyBreach):
        raisable, where = False, _DAILY_WHERE
    else:
        raisable = False
        name = "token_budget" if isinstance(breach, caps.TokenBreach) else "budget_usd"
        at = f"`{breach.path}`" if breach.path else "the work item"
        where = f"change the {name} set on {at} in the item's chain or policy, or skip the node"
    return {**facts, "raisable": raisable, "where": where}


def _turn_runtime(db, row, launch, policy, *, new_thread: bool):
    """`(inv, harnesses)`: what the item's next turn would run on, resolved as
    `dispatch` resolves it, or None when it cannot be (that turn fails on its
    own, as a config error). Never fetches: an add-on store that is missing
    reads as unresolvable here, and so does a `repos.yaml` that cannot be read
    (`deps.launch`'s poisoned entry): the detail that asks still answers."""
    harness_id = policy.escalation_harness
    if harness_id == _policy.FOLLOW_ITEM:
        harness_id = item_harness(db, row)
        if harness_id is None:
            return None
    try:
        harnesses = _agent.item_harnesses(
            executor.frozen_steering(row)["addons"], launch.item_repo_id
        )
        inv = _agent.resolve_agent_task(
            ESCALATION_TASK.model_copy(update={"harness": harness_id}),
            launch.repo_entry,
            launch.library_steering,
            skills_dir=launch.skills_dir,
            harnesses=harnesses,
            **executor.frozen_steering(row),
            item_repo=row["repo"],
            policy=policy,
            repo_id=launch.item_repo_id,
        )
    except (_agent.HarnessUnavailable, _steering.SteeringError, _config.ConfigError):
        return None
    if not new_thread and row["escalation_session_id"]:
        latest = db.read(lambda c: store.latest_escalation_thread(c, row["id"]))
        original = _thread_runtime(db, row["id"], latest or 1)
        if original is not None:
            inv = inv._replace(**original)
    return inv, harnesses


def turn_refusal(
    db, row, launch, *, new_thread: bool = False, conn=None, harness: bool = True
) -> Refusal | None:
    """The pre-turn check: why a turn on `row` may not start now, or None. One
    function for the door, which runs it when a message is posted, and for
    `dispatch`, which runs it again as the turn starts.

    It refuses a turn with no policy to run under, a spend cap already reached
    over the node -- the item's effective budget (its own cap or the policy's
    `work_item_usd`), `budget.daily_usd`, and every scoped cap the node sits
    under -- and, for an ACP agent, spend it cannot count under the caps in
    effect or, under the daily cap, ACP launches today that reported no cost.

    `conn`: a caller inside a write passes its connection. `harness=False`
    leaves out the checks that need the turn's agent resolved (the board
    list's door facts)."""
    reader = _On(conn) if conn is not None else db
    wid, node = row["id"], row["current_node_id"]
    policy = _node_policy(row)
    if policy is None:
        return Refusal(
            f"escalation has no policy to run under: work item {wid} has "
            f"no node {node!r} in a materialized chain"
        )
    budget = store.effective_budget(row, launch.budget)
    # As `stops.budget_breach` with the node's path: its scopes first, then the
    # item's own cap and the daily one. Split, so the refusal names which.
    scoped = reader.read(lambda c: caps.budget_breach(c, row, node))
    breach = scoped or stops.budget_breach(reader, wid, budget)
    if breach is not None:
        facts = breach_facts(breach, wid, scoped=scoped is not None)
        return Refusal(f"{stops.budget_reason(breach)} To send it, {facts['where']}.", facts)
    if not harness:
        return None
    resolved = _turn_runtime(reader, row, launch, policy, new_thread=new_thread)
    if resolved is None:
        return None
    inv, harnesses = resolved
    h = harnesses.valid.get(inv.harness)
    if h is None or h.kind != "acp":
        return None
    return acp_refusal(reader, row, h, inv.model, budget)


def acp_refusal(reader, row, h, model: str | None, budget) -> Refusal | None:
    """The pre-turn check's ACP half: why a turn on ACP harness `h` and `model` may not start,
    or None. Spend it cannot count under the caps in effect, or under the daily cap, ACP
    launches today that reported no cost. Split from `turn_refusal` so a delivery, which has
    the agent's harness and thread model on its record and needs no resolution, runs the same
    two checks inside its write (`reader` is a `db` or `_On(conn)`)."""
    wid, node = row["id"], row["current_node_id"]
    spend = _agent._spend_caps(reader, row, node, budget)
    if why := _acp.cap_refusal(h, spend, model):
        return Refusal(
            why,
            {
                "scope": "uncountable",
                "raisable": False,
                "where": "pick another escalation_harness, or remove the caps in effect: "
                + _caps_in_effect(budget, spend),
            },
        )
    if n := _agent._unknown_acp_today(reader, wid, budget):
        return Refusal(
            f"daily_usd cannot be checked: {n} ACP launch(es) today reported no cost, and "
            "unknown spend is never counted as free",
            {"scope": "unknown_today", "raisable": False, "where": _DAILY_WHERE},
        )
    return None


def _walk():
    # Local: `kraft.executor.walk` imports `gates`, which imports this module.
    from kraft.executor import walk

    return walk


#: What an escalation thread's runtime is: fixed for the life of a thread.
_RUNTIME = ("command", "harness", "model", "effort", "permission_mode")


def message_payload(
    session_id, message, auto, thread, turn, runtime, *, merge_node: dict | None = None
) -> dict:
    """A turn's `escalation_message` payload. A turn on a merge node carries the node and its
    branch tips (`merge_node`), which `walk.hold_after_escalation` compares once the turn is
    over."""
    payload = {
        "session_id": session_id,
        "message": message,
        "auto": auto,
        "thread": thread,
        "turn": turn,
    }
    if runtime is not None:
        payload["runtime"] = runtime
    if merge_node is not None:
        payload["merge_node"] = merge_node
    return payload


async def _record_message(
    db,
    work_item_id,
    session_id,
    message,
    auto,
    thread,
    turn,
    runtime,
    *,
    node_id=None,
    merge_node: dict | None = None,
):
    """The turn's `escalation_message`, before it launches -- a refused launch
    included, so every turn counts toward the auto-escalation bound. A turn
    on a merge node carries the node and its branch tips (`merge_node`), which
    `walk.hold_after_escalation` compares once the turn is over."""
    payload = message_payload(
        session_id, message, auto, thread, turn, runtime, merge_node=merge_node
    )
    await db.write(
        lambda c: events.append(
            c, work_item_id, EscalationEvent.ESCALATION_MESSAGE, payload, node_id=node_id
        )
    )


def _thread_runtime(db, work_item_id: str, thread: int) -> dict | None:
    """The runtime escalation `thread` started on, off its first turn's
    `escalation_message`; None for a thread that predates the record."""
    evts = db.read(lambda c: events.read_after(c, 0, work_item_id))
    for e in evts:
        if e["type"] == EscalationEvent.ESCALATION_MESSAGE and e["payload"].get("thread") == thread:
            runtime = e["payload"].get("runtime")
            return {k: runtime[k] for k in _RUNTIME if k in runtime} if runtime else None
    return None


async def dispatch(
    db,
    run_dirs,
    *,
    work_item_id: str,
    message: str,
    launch: LaunchContext,
    auto: bool = False,
    #: Start a fresh agent session instead of continuing the item's latest
    #: escalation thread (ESCALATION_THREADS_SPEC.md §1). No-op on an item's
    #: very first escalation -- there is no prior thread to be "new" from,
    #: and `row["escalation_session_id"]` is already `None` either way.
    new_thread: bool = False,
    #: A timeline the caller already fetched, reused instead of a fresh
    #: `events.read_after` here. `None` (the manual `/escalate` route's
    #: only call site) falls back to reading it fresh -- that path calls
    #: this once per human action, not once per `run()`/`resume()`, so the
    #: extra read there costs nothing worth threading a parameter through
    #: `deps.spawn` for.
    evts: list | None = None,
    #: The person's chat message this turn answers (`store.chat`): its row
    #: consumes it, a refusal at the pre-turn check is kept on it, and a turn
    #: whose message was withdrawn first starts nothing ("withdrawn").
    chat_message_id: int | None = None,
    #: Awaited once the turn's session row exists and holds the checkout, before the agent
    #: starts: what the caller notes only for a turn that really began (a refusal, a withdrawn
    #: message or a busy checkout never gets here).
    on_started: Callable[[], Awaitable[None]] | None = None,
) -> str:
    """One escalation turn: send `message` into `work_item_id`'s escalation
    thread, resuming it if `work_items.escalation_session_id` is already set
    (unless `new_thread` starts a fresh one instead).

    Assumes its caller already checked the item is `needs_human` and that no
    escalation turn is currently running for it (`escalation_running`) --
    `kraft.api.routes.lifecycle`'s manual `/escalate` route and
    `kraft.executor.gates.auto_escalate_stuck`'s unattended trigger both do,
    the same separation `executor.run`/`resume` keep from their own
    preconditions.
    """
    row = db.read(
        lambda c: c.execute("SELECT * FROM work_items WHERE id = ?", (work_item_id,)).fetchone()
    )
    if row is None:
        raise LookupError(f"unknown work_item {work_item_id!r}")

    latest_thread = db.read(lambda c: store.latest_escalation_thread(c, work_item_id))
    thread = latest_thread + 1 if new_thread else (latest_thread or 1)
    resume_session_id = None if new_thread else row["escalation_session_id"]
    turn = db.read(lambda c: store.escalation_thread_turn_count(c, work_item_id, thread)) + 1

    session_id = db.read(lambda c: store.new_session_id(c, work_item_id))
    worktree = inplace.item_folder(run_dirs, row)

    async def refuse(log: str) -> str:
        """The turn ends before it launches: a config-error row, which consumes
        its chat message, then its `escalation_message` (so a refused turn
        counts toward the auto-escalation bound all the same)."""
        return await _refused(
            db,
            run_dirs,
            session_id=session_id,
            row=row,
            log=log,
            chat_message_id=chat_message_id,
            record=lambda: _record_message(
                db,
                work_item_id,
                session_id,
                message,
                auto,
                thread,
                turn,
                None,
                node_id=row["current_node_id"],
            ),
        )

    try:
        # Before the pre-turn check, which resolves the agent from the add-on
        # versions the item pinned: put back any that is gone.
        await executor.restore_pins(row)
        # The pre-turn check (`turn_refusal`), again as the turn starts: the
        # door ran it when the message was posted, and caps move. A person's
        # message keeps the refusal on its record, with the cap it hit, and
        # starts nothing; Kraft's own turn is a config-error row, as before.
        #
        # Node-scoped: the turn runs under the policy of the node the item
        # stopped at, resolved from its snapshot like every other agent launch.
        # No snapshot, or no such node in it, is refused rather than run unbounded.
        refusal = turn_refusal(db, row, launch, new_thread=new_thread)
        if refusal is not None:
            if chat_message_id is not None:
                await db.write(
                    lambda c: _chat.refuse(
                        c,
                        work_item_id,
                        reason=refusal.reason,
                        breach=refusal.breach,
                        message_id=chat_message_id,
                    )
                )
                return "refused"
            return await refuse(refusal.reason + "\n")
        policy = _node_policy(row)
        return await _launch(
            db,
            run_dirs,
            row=row,
            launch=launch,
            policy=policy,
            message=message,
            auto=auto,
            thread=thread,
            turn=turn,
            session_id=session_id,
            worktree=worktree,
            resume_session_id=resume_session_id,
            evts=evts,
            refuse=refuse,
            chat_message_id=chat_message_id,
            on_started=on_started,
        )
    except store.MessageWithdrawn:
        # Withdrawn, or returned by a door, before its row: nothing started.
        return "withdrawn"


#: The most a person's message may be, as JSON encodes it (`message_too_long`). An open agent is
#: sent each turn's prompt as one control frame, which `control_frames.LINE_LIMIT` (1 MiB) bounds;
#: the message takes at most a quarter of it, and the parts that come from the item (its
#: description, its last stop, the judge's line) 64 KiB each (`PART_MAX_BYTES`). The rest is
#: Kraft's own text and names, so a message the door takes always fits the frame.
MESSAGE_MAX_BYTES = 256 * 1024


def message_too_long(message: str) -> str | None:
    """Why `message` is too long to be a chat message, or None. Measured as JSON writes it (a
    control character is six bytes there), so its share of the frame is what is bounded."""
    size = len(json.dumps(message)) - 2  # without the quotes
    if size <= MESSAGE_MAX_BYTES:
        return None
    return f"message is too long: {size} bytes as sent, and the most is {MESSAGE_MAX_BYTES}"


def turn_prompt(
    db, row, *, message: str, auto: bool, sandbox: dict | None, evts=None, bound: bool = False
) -> str:
    """What an escalation turn is told: the item's state as it stands, then `message`. The
    first turn's, and every later turn's, an open agent's delivered ones included.

    `bound`: a delivered turn's, sent as one control frame. The parts that come from the item
    are cut to `PART_MAX_BYTES` each and the message is left whole, so the frame always fits.
    A launch's prompt is not cut here: past 24 KiB the launch writes it whole to a file."""
    work_item_id = row["id"]

    def part(line: str, what: str) -> str:
        return _bounded(line, what) if bound else line

    return _STATE.format(
        opening=_AUTO_OPENING if auto else _MANUAL_OPENING,
        status=row["status"],
        node_id=row["current_node_id"],
        reason_line=_reason_line(_last_stop(db, work_item_id, evts), row["status"], bound=bound),
        judge_line=part(
            _judge_line(db, work_item_id, row["current_node_id"], evts=evts), "the judge's read"
        ),
        description_line=part(_description_line(row), "the description"),
        action_line=_action_line(row["status"], sandbox),
        merge_line=_merge_line(row),
        hands_off=_HANDS_OFF.format(work_item_id=work_item_id),
        push_line=_PUSH.format(branch=store.branch_for(row)),
        message=message,
    )


@dataclasses.dataclass(frozen=True)
class BegunTurn:
    """What starting a turn leaves for its launch: the files it writes, and the tips its row
    records (`reviewed_head.pin_for`)."""

    files: item_paths.SessionFiles
    tips: reviewed_head.Tips | None


async def begin_turn(
    db,
    run_dirs,
    *,
    row,
    launch,
    worktree,
    thread: int,
    session_id: str,
    agent_open: bool = False,
) -> BegunTurn:
    """What a turn needs before its row is written, once for the first turn of a thread
    (`_launch`) and for each later one an open agent is delivered (`delivery`): the thread's
    files, the last turn's result archived (idempotent: a second run finds nothing to move), and
    the branch tips its row pins. While the item has an open agent (`agent_open`) the tips are
    read through the repository's git dir, never by running git in a worktree its sandbox can
    write. Nothing is written to the database."""
    work_item_id = row["id"]
    files = thread_files(db, run_dirs, work_item_id, thread, session_id)
    await _archive_last_turn(db, run_dirs, work_item_id, files)
    node_id = row["current_node_id"]
    pinned = node_id is not None and node_id == reviewed_head.final_gate(row)
    git_dirs = stops.tip_dirs(row, launch, worktree) if agent_open and pinned else None
    tips = reviewed_head.pin_for(db, row, node_id, worktree, git_dirs=git_dirs)
    return BegunTurn(files, tips)


async def _launch(
    db,
    run_dirs,
    *,
    row,
    launch: LaunchContext,
    policy,
    message: str,
    auto: bool,
    thread: int,
    turn: int,
    session_id: str,
    worktree,
    resume_session_id: str | None,
    evts: list | None,
    refuse,
    chat_message_id: int | None,
    on_started: Callable[[], Awaitable[None]] | None = None,
) -> str:
    """`dispatch`'s turn, past the pre-turn check: resolve its agent and run it."""
    work_item_id = row["id"]
    # Which profile the turn runs on is policy too: the node's
    # `escalation_harness`, or the item's own harness for `item`.
    harness_id = policy.escalation_harness
    if harness_id == _policy.FOLLOW_ITEM:
        harness_id = item_harness(db, row)
        if harness_id is None:
            return await refuse(
                f"escalation_harness is {_policy.FOLLOW_ITEM!r}, and no agent task of "
                f"work item {work_item_id} has run for it to follow\n"
            )

    # Its own `escalate:` kwarg (left at the `False` default) is the fix loop's
    # unrelated "buy a stronger model" bump -- same word, different feature;
    # not to be confused with this module.
    #
    # `harness:`, **not** `command: "claude"`. Same shape Task 4b removed from
    # `gate_review.py`, and removed here for the same reason: a hardcoded
    # `command` bypasses the harness declaration entirely, so an operator who
    # overlays `~/.kraft/config/harnesses/claude.yaml` is ignored and a test
    # fixture cannot substitute a fake. `run_agent_task` falls through to the
    # harness's own declared command when `command` is empty
    # (`adapters/agent.py`'s `command=command or None`), which is what every
    # other V1 agent launch already does.
    try:
        # The item's sandbox, as for every launch of it (Ruling 189).
        sandbox = executor.item_sandbox(row, launch)
    except executor.SandboxUnresolved as exc:
        return await refuse(f"{exc}\n")
    task_instruction = turn_prompt(db, row, message=message, auto=auto, sandbox=sandbox, evts=evts)
    harnesses = _agent.item_harnesses(executor.frozen_steering(row)["addons"], launch.item_repo_id)
    try:
        inv = _agent.resolve_agent_task(
            ESCALATION_TASK.model_copy(update={"harness": harness_id}),
            launch.repo_entry,
            launch.library_steering,
            skills_dir=launch.skills_dir,
            harnesses=harnesses,
            # The repository's steering, frozen with the item at intake.
            **executor.frozen_steering(row),
            # The item's own repo as recorded at intake (Kraft-jzdyp): an
            # escalation turn runs in the item's own checkout.
            item_repo=row["repo"],
            policy=policy,
            repo_id=launch.item_repo_id,
        )
    except _agent.HarnessUnavailable as exc:
        return await refuse(
            f"escalation selects harness {harness_id!r}, which is not available: {exc}\n"
        )
    except _steering.SteeringError as exc:
        # A snapshot stored before repository steering was frozen selecting a
        # profile the live library no longer defines (`for_repository`'s
        # pre-freeze branch) stops this turn the same clean way a harness
        # problem does, rather than the walk's generic guard catching it.
        return await refuse(f"{exc}\n")
    # A turn that resumes a thread runs on the runtime the thread started on
    # (`resumed-escalation-preserves-original-runtime`): the profile may have
    # changed since, and a resumed conversation on another model or harness is
    # not the session it claims to be. Only a new thread takes the current
    # profile.
    original = _thread_runtime(db, work_item_id, thread) if resume_session_id else None
    if original is not None:
        inv = inv._replace(**original)
    runtime = {k: getattr(inv, k) for k in _RUNTIME}
    # A person's turn on an ACP agent keeps it open (`stays_open`), under the rules it starts
    # with (`policy_hash`); rules that cannot be read open nothing, and the turn runs once.
    open_agent = None
    if stays_open(db, row, harnesses.valid.get(inv.harness), thread=thread, auto=auto):
        digest = policy_hash(db, row, launch, new_thread=resume_session_id is None)
        if digest is not None:
            from kraft.supervisor import OpenSpec  # it imports the launch adapters

            open_agent = OpenSpec(
                thread=thread,
                job_ref=ids.session_ref(work_item_id, session_id),
                policy_hash=digest,
                harness=inv.harness,
                prompt="",  # the launch's own, filled by `run_agent_task`
            )
    # An automatic turn is its node running, so the node's time cap bounds it
    # (Kraft-8en38). A person's turn is a person talking: no cap.
    time_cap = None
    if auto:
        hit = db.read(lambda c: caps.for_turn(c, row, row["current_node_id"]))
        if hit is not None and hit.remaining_s <= 0:
            return await refuse(f"not started: {hit.reason}\n")
        time_cap = caps.Deadline(caps.monotonic() + hit.remaining_s, hit) if hit else None
    recorded = False

    async def record(*, began: bool = True) -> None:
        nonlocal recorded
        recorded = True
        if began and on_started is not None:
            try:
                await on_started()
            except Exception:  # the caller's note never fails the turn it is about
                logger.exception("escalation %s: on_started failed", session_id)
        await _record_message(
            db,
            work_item_id,
            session_id,
            message,
            auto,
            thread,
            turn,
            runtime,
            node_id=row["current_node_id"],
            # Read once the session holds the checkout, before the agent runs.
            merge_node=_walk().merge_node_tips(db, work_item_id, row, worktree, launch=launch),
        )

    try:
        begun = await begin_turn(
            db,
            run_dirs,
            row=row,
            launch=launch,
            worktree=worktree,
            thread=thread,
            session_id=session_id,
        )
        files = begun.files
        status = await _agent.run_agent_task(
            db,
            run_dirs,
            session_id=session_id,
            work_item_id=work_item_id,
            node_id=row["current_node_id"],
            hook_point="escalation",
            command=inv.command,
            harness=inv.harness,
            harnesses=harnesses,
            model=inv.model,
            effort=inv.effort,
            permission_mode=inv.permission_mode,
            deny_tools=inv.deny_tools,
            allowed_tools=inv.allowed_tools,
            grants=inv.grants,
            steering_texts=inv.steering_texts,
            sandbox=sandbox,
            checkout=stops.sandbox_checkout(row, launch, worktree) if sandbox else None,
            task_instruction=task_instruction,
            title=row["title"],
            repo_path=row["repo"],
            cwd=worktree,
            resume_session_id=resume_session_id,
            autocompact="auto",
            identify_as_worker=False,
            harness_id=harness_id,
            repo_entry=launch.repo_entry,
            thread=thread,
            files=files,
            time_cap=time_cap,
            takes_checkout=True,
            budget=launch.budget,
            # The head it starts over when the item stands on its final gate:
            # a person's approval that stops it pins only a head it did not
            # move (`reviewed_head.moved_under`).
            tips=begun.tips,
            # Recorded once the session holds the checkout: a turn refused it
            # has started nothing, and its queued replay records the message.
            on_session=record,
            chat_message_id=chat_message_id,
            runner=_placement.remote(_placement.node_runner(row, row["current_node_id"])),
            follow_node=True,
            # A person's turn may put a tool call to them; Kraft's own automatic turn may not.
            asks=not auto,
            open_agent=open_agent,
        )
    except (store.CheckoutBusy, store.MessageWithdrawn):
        raise
    except _agent.LaunchRefused as exc:
        if recorded:
            return await _refused(db, run_dirs, session_id=session_id, row=row, log=f"{exc}\n")
        return await refuse(f"{exc}\n")  # a refused launch counts as a turn all the same
    except Exception:
        if not recorded:
            await record(began=False)  # a refused launch counts as a turn all the same
        raise

    # The thread's own harness's reader: `inv.harness` is the provider the turn
    # ran on, the thread's original one when it resumed.
    provider = harnesses.valid.get(inv.harness)  # the item's own view, its pins' entries
    reader = _agent.log_reader(provider) if provider is not None else None
    cli_session_id = _usage.READERS[reader].session_id(files.log) if reader else None
    if cli_session_id:
        await db.write(lambda c: store.set_escalation_session(c, work_item_id, cli_session_id))
    return status


def thread_files(
    db, run_dirs, work_item_id: str, thread: int, session_id: str
) -> item_paths.SessionFiles:
    """The result file and session summary every turn of one escalation
    thread writes (Kraft-s7c04.54,
    `a-resumed-escalation-turn-writes-where-it-remembers`); the log, exit code
    and container id are always this turn's own (`session_id`'s).

    Per thread, not per turn: a `--resume`d conversation remembers the
    literal paths an earlier turn wrote to, and a model that trusts that
    memory over the fresh instruction wrote to the earlier turn's file
    (b5afe84c), which `require_result_file` then recorded as `failed`. With
    one place per thread, the path it remembers is this turn's path.

    So a thread keeps the place its first turn was given. One from before
    the upgrade, told by its first turn's log not being in a session folder
    (`item_paths.is_legacy_log`), keeps `results/escalation-<id>-<thread>.json`
    and the worktree's `.engineering/sessions/escalation-<id>-<thread>.md`.
    The log, because nothing rewrites it: `_archive_last_turn` rewrites
    `result_path`, so after one turn that no longer says where the thread
    began. Every other thread uses `sessions/escalation-<thread>/out/` in the
    item's folder."""
    own = item_paths.session_files(run_dirs, work_item_id, session_id)
    if legacy_thread(db, work_item_id, thread):
        result, summary = item_paths.legacy_thread_files(run_dirs, work_item_id, thread)
        return dataclasses.replace(own, result=result, summary=summary, writable=run_dirs.results)
    out = item_paths.thread_out(run_dirs, work_item_id, thread)
    return dataclasses.replace(
        own, result=out / "result.json", summary=out / "summary.md", writable=out
    )


def legacy_thread(db, work_item_id: str, thread: int) -> bool:
    """Whether the thread began before the upgrade that gave each thread a folder: its first
    turn's log is not in a session folder (`item_paths.is_legacy_log`). A thread with no turn
    yet is not."""
    first = db.read(
        lambda c: c.execute(
            "SELECT log_path FROM worker_sessions WHERE work_item_id = ? "
            "AND hook_point = 'escalation' AND thread = ? ORDER BY created_at, rowid LIMIT 1",
            (work_item_id, thread),
        ).fetchone()
    )
    return first is not None and item_paths.is_legacy_log(first["log_path"])


def _summary_place(run_dirs, work_item_id: str, summary: Path) -> tuple[Path, str, str]:
    """`summary` as `(base, name, ref)`: the folder a no-follow read of it
    starts at, the name walked from there, and the `session_summary_ref` a
    row records for it. A thread folder's starts at the item's folder
    (`item_paths.locate`'s root, so a `run/items` that is a link still
    reads) and is recorded relative to the run folder; an older thread's is
    under the worktree, named as it always was."""
    item = item_paths.item_dir(run_dirs, work_item_id)
    if summary.is_relative_to(item):
        name = summary.relative_to(item).as_posix()
        return item, name, f"{item_paths.ITEMS}/{work_item_id}/{name}"
    base = run_dirs.worktrees / work_item_id
    name = summary.relative_to(base).as_posix()
    return base, name, name


async def _archive_last_turn(db, run_dirs, work_item_id: str, files: item_paths.SessionFiles):
    """Give the thread's last turn its own files back before the next turn
    writes, so this turn starts with no result file or summary to be
    mistaken for its own, and the last turn's stay readable from its row.

    A turn with a session folder gets its result moved into its own `out/`;
    a turn from before the upgrade gets its result family (`.json` and its
    `.exit`/`.cid` sidecars) back under its session id in `results/`, as it
    always did. Its row records where.

    The summary goes by the thread. A thread folder's is copied into the
    turn's own `out/`, never following a link, recorded as Kraft names it
    (`recorded_summary`), and removed, so the next turn starts with an empty
    one. An older thread's, in the worktree, is the worker's to name: when
    the turn's ref is the shared name it is copied to
    `.engineering/sessions/<id>.md` and the ref follows, as before the
    upgrade. It is copied, never moved: a repo that does not ignore
    `.engineering/` may track it.
    """
    shared_base, shared_name, shared_ref = _summary_place(run_dirs, work_item_id, files.summary)
    legacy_thread = files.writable == run_dirs.results
    last = db.read(
        lambda c: c.execute(
            "SELECT id, log_path, session_summary_ref FROM worker_sessions "
            "WHERE work_item_id = ? AND result_path = ?",
            (work_item_id, str(files.result)),
        ).fetchone()
    )
    if last is not None:
        ref = last["session_summary_ref"]
        own = item_paths.session_files(run_dirs, work_item_id, last["id"])
        if item_paths.is_legacy_log(last["log_path"]):
            result = run_dirs.results / f"{last['id']}.json"
            for suffix in (".json", ".exit", ".cid"):
                if files.result.with_suffix(suffix).exists():
                    files.result.with_suffix(suffix).replace(result.with_suffix(suffix))
        else:
            result = own.result
            if os.path.lexists(files.result):
                own.writable.mkdir(parents=True, exist_ok=True)
                # Both folders are Kraft's to name: the move follows nothing.
                os.replace(files.result, own.result)
        if legacy_thread:
            kept = f"{_SESSIONS}/{last['id']}.md"
            if ref == shared_ref and item_paths.copy_in(shared_base, ref, shared_base, kept):
                ref = kept
        else:
            item = item_paths.item_dir(run_dirs, work_item_id)
            item_paths.copy_in(
                shared_base, shared_name, item, own.summary.relative_to(item).as_posix()
            )
            ref = item_paths.recorded_summary(run_dirs, work_item_id, own) or (
                None if ref == shared_ref else ref
            )
        await db.write(
            lambda c: c.execute(
                "UPDATE worker_sessions SET result_path = ?, session_summary_ref = ? "
                "WHERE work_item_id = ? AND id = ?",
                (str(result), ref, work_item_id, last["id"]),
            )
        )
    # A turn that never got a row (refused before launch) owns nothing here.
    # `remove_entry`, not `unlink`: a worker can plant a folder at either name,
    # and removing one is a walk, kept off the event loop.
    await asyncio.to_thread(item_paths.remove_entry, files.result)
    if legacy_thread:
        for suffix in (".exit", ".cid"):
            files.result.with_suffix(suffix).unlink(missing_ok=True)
    else:
        await asyncio.to_thread(item_paths.remove_entry, files.summary)


def _node_policy(row) -> _policy.InstancePolicy | None:
    """The policy of the node `row` stopped at, from its snapshot; None when
    there is no snapshot or no such node in it."""
    snapshot = store.materialized_chain_of(row)
    nodes = snapshot.chain.nodes if snapshot is not None else ()
    node = next((n for n in nodes if n.id == row["current_node_id"]), None)
    return turn_policy(executor.scope_policy(row, node)) if node is not None else None


def turn_policy(policy: _policy.InstancePolicy) -> _policy.InstancePolicy:
    """`policy`, a node's, as an escalation turn at that node runs under it:
    its grants plus `defaults.escalation_grants` (Kraft-4in7z), so the turn
    can rebase and push the branch it is rescuing."""
    return dataclasses.replace(
        policy, grants=tuple(dict.fromkeys((*policy.grants, *policy.escalation_grants)))
    )


#: A harness's name as a person knows it; anything else shows its id.
AGENT_NAMES = {
    "claude": "Claude Code",
    "codex": "Codex",
    "cursor": "Cursor",
    "gemini": "Gemini",
    "amp": "Amp",
    "opencode": "OpenCode",
    "antigravity": "Antigravity",
}

#: Log schemas whose turns stream: their text and each action show as they happen.
STREAMING_READERS = frozenset(
    {"claude-stream-json", "cursor-stream-json", "amp-stream-json", "acp"}
)


def reader_of(h) -> str | None:
    """The log schema a harness's sessions are read with."""
    if h is None:
        return None
    return "acp" if h.kind == "acp" else _agent.log_reader(h)


def _open_reason(row, harness_id: str, h) -> str | None:
    """Why the item's escalation agent on `harness_id` (its profile `h`, or None) cannot be kept
    open, as the chat says it, or None: the item runs on another machine, or in place, or its
    agent is one Kraft has no open driver for."""
    runner = (
        _placement.remote(_placement.node_runner(row, row["current_node_id"]))
        if row["current_node_id"]
        else None
    )
    if runner is not None:
        return f"the item runs on {runner}"
    if store.is_in_place(row):
        return "the item runs in place"
    acp = h is not None and h.kind == "acp"
    if harness_id != _policy.DEFAULT_ESCALATION_HARNESS and not acp:
        return f"{AGENT_NAMES.get(harness_id, harness_id)} isn't kept open"
    return None


def stays_open(db, row, h, *, thread: int, auto: bool) -> bool:
    """Whether a turn on the item's escalation `thread`, on the profile `h`, keeps its agent open
    between messages: a person's turn (never Kraft's own, `auto`) on an ACP harness, on an item
    with no reason against it (`_open_reason`), on a thread whose result and summary are its own
    folder's (a legacy thread's are single files, which a turn of its own cannot archive). A
    Claude agent is not kept open yet."""
    if auto or h is None or h.kind != "acp":
        return False
    if _open_reason(row, h.id, h) is not None:
        return False
    return not legacy_thread(db, row["id"], thread)


def policy_hash(db, row, launch, *, new_thread: bool = False) -> str | None:
    """A digest of what the item's open agent was launched under, which a message delivered to
    it is checked against (an agent runs under the rules it started with). It covers the policy
    as resolved for the escalation turn (denied and allowed tools, grants, steering texts), the
    item's sandbox, the repository's `env` and the names of its `env_passthrough`, and the
    bytes of the harness profile's file (its `repr` when it has none).

    It leaves out what a thread fixes by itself (`_RUNTIME`: command, harness, model, effort,
    permission mode) and every cap (budget, tokens, time): a raised cap changes no rule the
    agent is running under, so "Raise cap" never closes it. None when the policy cannot be
    resolved, which counts as changed: an agent is only kept under rules that can be read.

    `new_thread`: hash the agent a new thread opens, on the profile's own harness, not on the
    latest thread's. A launch on a new thread passes it; a delivery reads the thread the agent
    opened, which is the latest one by then."""
    policy = _node_policy(row) if row["current_node_id"] else None
    if policy is None:
        return None
    resolved = _turn_runtime(db, row, launch, policy, new_thread=new_thread)
    if resolved is None:
        return None
    inv, harnesses = resolved
    try:
        sandbox = executor.item_sandbox(row, launch)
    except executor.SandboxUnresolved:
        return None
    h = harnesses.valid.get(inv.harness)
    try:
        harness = h.path.read_bytes().hex() if h is not None and h.path is not None else repr(h)
    except OSError:
        return None
    # What the item's worker is given: a sandboxed item's env is cut to the names it was filed
    # with, so a repos.yaml name added since changes nothing the agent runs under.
    entry = executor.frozen_repo_entry(row, launch.repo_entry)
    facts = {
        "deny_tools": list(inv.deny_tools),
        "allowed_tools": None if inv.allowed_tools is None else list(inv.allowed_tools),
        "grants": list(inv.grants),
        "steering": list(inv.steering_texts),
        "sandbox": sandbox,
        "env": dict(entry.env) if entry is not None else {},
        "env_passthrough": sorted(entry.env_passthrough) if entry is not None else [],
        "harness": harness,
    }
    return hashlib.sha256(json.dumps(facts, sort_keys=True, default=str).encode()).hexdigest()


def chat_agent(db, row, launch) -> dict:
    """Which agent the item's chat talks to, as the chat introduces it: the
    thread's own runtime once one exists, else the node's `escalation_harness`.
    `stays_open` says whether the next message keeps it open (`stays_open`), and
    `why_not_open` why it cannot be when there is a reason the chat can name (a
    remote machine, an in-place item, an agent that is not kept open), else None."""
    policy = _node_policy(row) if row["current_node_id"] else None
    resolved = _turn_runtime(db, row, launch, policy, new_thread=False) if policy else None
    if resolved is None:
        named = policy.escalation_harness if policy is not None else ESCALATION_TASK.harness
        harness_id, h = named, None
    else:
        inv, harnesses = resolved
        harness_id, h = inv.harness, harnesses.valid.get(inv.harness)
    if h is None:
        # Unresolved (no node yet, a repos.yaml that won't read): the profile
        # shipped under that name still says what the agent is.
        h = _harness.load(None, addons=False).valid.get(harness_id)
    reader = reader_of(h)
    acp = h is not None and h.kind == "acp"
    label = AGENT_NAMES.get(harness_id, harness_id)
    thread = db.read(lambda c: store.latest_escalation_thread(c, row["id"])) or 1
    return {
        "harness": harness_id,
        "label": label,
        "acp": acp,
        "streams": reader in STREAMING_READERS,
        # Gemini's `--resume` takes no session id: each message stands alone.
        "remembers": acp or h is None or "resume" in h.capabilities,
        # The next message's: a person's, on the latest thread.
        "stays_open": stays_open(db, row, h, thread=thread, auto=False),
        "why_not_open": _open_reason(row, harness_id, h),
    }
