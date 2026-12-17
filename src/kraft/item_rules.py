"""The rules that decide an item's status, stop and gate, as pure functions.

`kraft.api.routes.board` reads the database and calls these; `kraft.timeline` calls the
same ones over a row rebuilt from the event log, so the past and the present cannot
disagree on a rule. Nothing here reads a database, a file or the wall clock."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import datetime

from kraft.vocab import (
    FAILURE_KINDS,
    GATE_CLOSED,
    LIVE,
    STOPPED,
    TRAITS,
    ChainEvent,
    DisplayStatus,
    EscalationEvent,
    GateEvent,
    StopKind,
    WorkItemEvent,
    WorkItemStatus,
)

#: The event types that bound a `work_item_needs_human` stop, newest wins --
#: the same shape of boundary `pending_gate` models. A stop needs one because
#: `store.request_gate` also sets status 'needs_human' while appending no
#: `work_item_needs_human`: without this set a first-match scan reads an
#: answered-and-resumed stop, or a pending gate, as a live one forever. A
#: `work_item_waiting` is one too, and is itself a stop when it has a reason.
STOP_BOUNDARY = (
    WorkItemEvent.NEEDS_HUMAN,
    GateEvent.REQUESTED,
    GateEvent.REJECTED,
    WorkItemEvent.RESUMED,
    WorkItemEvent.RETRIED,
    WorkItemEvent.COMPLETED,
    WorkItemEvent.RATE_LIMITED,
    WorkItemEvent.WAITING,
)

#: How long an `escalation_message` with no session row yet still reads as a
#: turn that is starting: the message is recorded before the turn launches, and
#: a launch that fails writes its own (failed) session row.
LAUNCH_WINDOW_S = 60.0


def stop_payload(event_type: str, payload: dict, status: str | None) -> dict | None:
    """A boundary event's payload when it is a stop: a `work_item_needs_human`,
    or, while the item still waits, a `work_item_waiting` that says why (a step
    waiting for its machine, `store.mark_waiting`). The scheduler's re-entry
    writes no event, so `status` is what ends the wait. An external wait's
    says nothing: no stop reason."""
    if event_type == WorkItemEvent.NEEDS_HUMAN:
        return payload
    waits = event_type == WorkItemEvent.WAITING and status == WorkItemStatus.WAITING
    return payload if waits and "reason" in payload else None


def turn_live(session_status: str | None, message_at: str, now: datetime) -> bool:
    """Whether the escalation turn an `escalation_message` announced is still
    working: its session is pending or running, or has no row yet and the
    message is new. A turn that exited (failed, done, asked a question) is
    not live: the item is back with the person. `now` is the clock."""
    if session_status is not None:
        return session_status in LIVE
    age = now - datetime.fromisoformat(message_at)
    return age.total_seconds() < LAUNCH_WINDOW_S


def _newest_first(evs: Sequence[Mapping], upto: int | None):
    """`evs[:upto]` newest first, read by index: the fold asks this once per event, and a
    slice copy per event would make a long log quadratic."""
    return (evs[i] for i in range((len(evs) if upto is None else upto) - 1, -1, -1))


def stop_episode(
    evs: Sequence[Mapping],
    status: str | None,
    session_status_of: Callable[[str | None], str | None],
    now: datetime,
    upto: int | None = None,
) -> tuple[dict | None, bool]:
    """The `work_item_needs_human` payload of the stop the item is *currently*
    sitting on (or None if anything in `STOP_BOUNDARY` superseded it), and
    whether an escalation turn is working on it: an `escalation_message` landed
    after that boundary event (an escalation from an earlier, already-superseded
    stop must not read as live) and that turn's session has not exited.

    Over a list of events instead of a database. `status` is the row's status;
    `session_status_of(session_id)` is the status of that session, None when it
    has no row; `now` is the clock `turn_live` reads; `upto` reads only
    `evs[:upto]` (None: all of it)."""
    boundary = next((e for e in _newest_first(evs, upto) if e["type"] in STOP_BOUNDARY), None)
    stop = (
        stop_payload(boundary["type"], boundary["payload"], status)
        if boundary is not None
        else None
    )
    last = next(
        (e for e in _newest_first(evs, upto) if e["type"] == EscalationEvent.ESCALATION_MESSAGE),
        None,
    )
    escalated = False
    if boundary is not None and last is not None and last["seq"] > boundary["seq"]:
        escalated = turn_live(
            session_status_of(last["payload"].get("session_id")), last["created_at"], now
        )
    return stop, escalated


def pending_gate_in(evts: Sequence[Mapping], upto: int | None = None) -> str | None:
    """`executor.gates.pending_gate`'s `evts` branch: the newest `gate_requested` with no
    gate-closing event after it, over `evts[:upto]` (None: all of it)."""
    for e in _newest_first(evts, upto):
        if e["type"] in GATE_CLOSED or e["type"] == GateEvent.REQUESTED:
            return e["payload"].get("gate") if e["type"] == GateEvent.REQUESTED else None
    return None


def completed_nodes(evs: Sequence[Mapping]) -> set[str | None]:
    """The distinct `node_id` of every `node_completed` event."""
    return {e["payload"].get("node_id") for e in evs if e["type"] == ChainEvent.NODE_COMPLETED}


def display_status(
    row,
    stop_kind: str | None,
    escalated: bool,
    pending_gate: str | None,
    slices: dict | None = None,
    *,
    taken_over: bool = False,
    asking: bool = False,
) -> DisplayStatus:
    """The design vocabulary's status badge (Kraft Design Decisions §1, §14):
    exactly one of `archived`, `done`, `cancelled`, `paused`, `running`,
    `waiting`, `needs_you`, `escalated`, `failed`, `taken_over`. The stored `status` column
    (`kraft.store.work_items`) is unchanged by this -- `display_status` is a
    read-side view over it, `stop_kind`, whether an escalation is live, and
    whether a gate is pending.

    `infra` shows as `failed`, not `needs_you`: a daemon restart
    that lost a session, a git refresh that failed, or a forge that 403'd
    three times in a row (Decisions §14's own example) are all stops where no
    handler applies and no timer will change that -- auto-escalation did not
    or cannot run for them (Item States requirement 1). A `stuck` stop still
    counts as `needs_you` until its escalation turn actually starts, at which
    point `escalated` takes over.

    `slices` is the parent's `slices_summary`: a slice that needs a person
    puts its parent under Needs you, whatever the parent's own status. The
    list and the detail both pass it, so they show the same badge.

    `taken_over` is `takeover.lock_live(row)`: a person holds the item's
    agent session, whatever it stopped on.

    `asking`: an agent put a tool call to the person and waits (`store.asks.pending`). The
    item needs them, whatever it is otherwise doing, so it reads `needs_you` ahead of the
    escalation that is running. The Time Machine's replay leaves it off: its frames hold no asks.
    """
    if row["archived_at"] is not None:
        return DisplayStatus.ARCHIVED
    if taken_over:
        return DisplayStatus.TAKEN_OVER
    if asking or (slices and slices["needs_you"]):
        return DisplayStatus.NEEDS_YOU
    shown = TRAITS[WorkItemStatus(row["status"])].display
    if shown is not None:
        return shown
    # needs_human: the badge depends on the stop. An unrecognised stored kind
    # (a downgrade, a future kind) is simply not a failure.
    if pending_gate:
        return DisplayStatus.NEEDS_YOU
    if escalated:
        return DisplayStatus.ESCALATED
    return DisplayStatus.FAILED if stop_kind in FAILURE_KINDS else DisplayStatus.NEEDS_YOU


#: Which `slices` count a child's stored status falls in.
SLICE_COUNT = {
    WorkItemStatus.COMPLETED: "done",
    WorkItemStatus.NEEDS_HUMAN: "needs_you",
    WorkItemStatus.PAUSED: "paused",
    WorkItemStatus.ACTIVE: "running",
    WorkItemStatus.WAITING: "running",
    WorkItemStatus.RATE_LIMITED: "running",
    WorkItemStatus.QUEUED: "queued",
    WorkItemStatus.BLOCKED: "queued",
    WorkItemStatus.ABANDONED: "dropped",
}


def slice_counts(children: Sequence[Mapping], taken: Collection[str] = frozenset()) -> dict | None:
    """`{done, needs_you, paused, running, queued, dropped, total}` over a parent's children of its
    current generation (each a mapping with `id` and `status`), or None for none. `taken` is the
    ids of the children a person has taken over: such a slice needs no one else and counts as
    running."""
    counts = dict.fromkeys(("done", "needs_you", "paused", "running", "queued", "dropped"), 0)
    for kid in children:
        shown = "running" if kid["id"] in taken else None
        counts[shown or SLICE_COUNT.get(WorkItemStatus(kid["status"]), "running")] += 1
    return {**counts, "total": len(children)} if children else None


def legacy_needs_human_kind(payload: dict | None) -> str:
    """The kind of a `needs_human` row from before migration 45, which has no
    `stop_kind`: what its `work_item_needs_human` event still says (the
    `needs_context:` reason, a `budget` or `capped` figure), else `failed`: a
    stop nobody can name is one a person has to look at, and `failed` is the
    kind that offers Retry."""
    payload = payload or {}
    if payload.get("kind"):
        return payload["kind"]
    if str(payload.get("reason") or "").startswith("needs_context:"):
        return "question"
    if "budget" in payload:
        return "budget"
    if "capped" in payload:
        return "cap"
    return "failed"


def stop_kind(
    stop_kind: str | None, status: str, pending_gate: str | None, payload: dict | None = None
) -> str | None:
    """`stop.kind` (B.3): the stored `stop_kind`, unless a gate is pending
    (`gate` -- a gate stop writes no `stop_kind`, it is `gate_requested`), or
    the row predates migration 45 and carries none. Then the status says
    whether it was a wait or a rate limit, and a `needs_human` row is read off
    its stop event (`payload`): never called a rate limit. None off the
    stopped statuses."""
    if pending_gate:
        return StopKind.GATE
    if stop_kind is not None:
        return stop_kind
    status = WorkItemStatus(status)
    implied = TRAITS[status].implied_stop_kind
    if implied is not None:
        return implied
    if status is WorkItemStatus.NEEDS_HUMAN:
        return legacy_needs_human_kind(payload)
    return None


def stop_task_and_attempt(sessions, node_id: str | None) -> tuple[str | None, int | None]:
    """The `hook_point`/`attempt` of `node_id`'s latest session that is not an
    escalation turn -- `sessions` ordered oldest first, as `get_work_item`
    already loads them, so the latest match scanning backward is the one."""
    for s in reversed(sessions):
        if s["node_id"] == node_id and s["hook_point"] != "escalation":
            return s["hook_point"], s["attempt"]
    return None, None


def step_of(row, chain: dict, task: str | None, *, with_task: bool = False) -> dict | None:
    """The current node's step (1-based) out of its steps, when it declares
    more than one and `task` (a `node.step.task` path) is in one of them;
    `with_task` adds the step's id and the task's, which the list row draws
    as `step › task` (the detail's `summary.step` does not)."""
    node = next((n for n in chain.get("nodes") or [] if n["id"] == row["current_node_id"]), None)
    steps = node.get("steps") if node else None
    if not steps or len(steps) < 2:
        return None
    index = next((i for i, group in enumerate(steps) if task in group), None)
    if index is None:
        return None
    step = {"index": index + 1, "count": len(steps)}
    if not with_task:
        return step
    parts = task.split(".", 2)
    # A path with no step or task segment (a hand-written chain) names neither.
    return {**step, "name": parts[1], "task": parts[2]} if len(parts) == 3 else step


def summary(chain: dict, completed: set, row, sessions) -> dict:
    """`summary` on the detail response (H.4): a run's progress at a glance --
    nodes done out of the frozen chain's total, how many of those were gates,
    and the current node's step (1-based) out of its steps when it declares
    more than one. `completed` is `completed_nodes`."""
    nodes = chain.get("nodes") or []
    gates_passed = sum(1 for n in nodes if n["id"] in completed and n.get("gate_after") is not None)
    task, _attempt = stop_task_and_attempt(sessions, row["current_node_id"])
    return {
        "nodes_done": len(completed),
        "nodes_total": len(nodes),
        "gates_passed": gates_passed,
        "step": step_of(row, chain, task),
    }


def stop_core(row, sessions, pending_gate: str | None, stop_payload_: dict | None) -> dict | None:
    """The part of `board._stop` that reads no counter and no policy: kind, node, task,
    attempt, resume_at, reason, scope. None unless the row's status is a stopped one."""
    status = row["status"]
    if status not in STOPPED:
        return None
    node = row["current_node_id"]
    task, attempt = stop_task_and_attempt(sessions, node)
    kind = stop_kind(row["stop_kind"], status, pending_gate, stop_payload_)
    # Which cap stopped a budget stop (`caps.Breach.scope`): `work_item`, the
    # item's own, is the one `/budget/raise` takes; it refuses the rest.
    scope = (
        ((stop_payload_ or {}).get("budget") or {}).get("scope")
        if kind == StopKind.BUDGET
        else None
    )
    return {
        "kind": kind,
        "node": node,
        "task": task,
        "attempt": attempt,
        "resume_at": row["retry_at"],
        "reason": stop_payload_.get("reason") if stop_payload_ else None,
        "scope": scope,
    }


def cut_short_ids(
    sessions: Sequence[Mapping], skipped: frozenset[str], nodes: Mapping[str, str]
) -> set[str]:
    """The ids of the sessions `board._sessions_out` marks `skipped`: the newest session of a
    task under a skipped path, or of a node skipped after it began, unless it had finished.
    A fanned-out task has a newest session per repository, and an escalation turn is no task
    of the node: a node skip does not mark it. `sessions` carry
    `id, hook_point, repository, status, node_id, created_at`."""
    newest = {(s["hook_point"], s["repository"]): s["id"] for s in sessions}

    def cut(s) -> bool:
        hook = s["hook_point"]
        return (
            newest[hook, s["repository"]] == s["id"]
            and not s["status"].startswith("done")
            and (
                any(hook == p or hook.startswith(p + ".") for p in skipped)
                or (
                    hook.startswith(s["node_id"] + ".")
                    and not hook.endswith(".escalation")
                    and s["created_at"] < nodes.get(s["node_id"], "")
                )
            )
        )

    return {s["id"] for s in sessions if cut(s)}
