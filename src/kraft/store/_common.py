from __future__ import annotations

import json
from datetime import UTC, datetime

from kraft import events

# ENDED: an item never leaves these (Kraft-dncfg)
from kraft.vocab import ENDED, ForgeEvent, WorkItemEvent, WorkItemStatus
from kraft.vocab.sql import marks


def write_status(conn, sql: str, params: tuple) -> bool:
    """Run `sql`, an `UPDATE work_items ... WHERE ...` that moves an item to a
    status other than an ending one, unless the item has already ended. True
    when it wrote; a caller appends its event only then (Kraft-y6f08).

    Every non-ending status write in `store/` goes through here. `sql` stays a
    whole literal at its call site, so `dev/check_claim_handoff.py` still sees
    each claim. The ending writes (`mark_completed`, `MANUAL_ENDS`,
    `abandon_work_item`) do not: ending is the one move an item may always make.

    A write that took also ends every hold it finds overtaken
    (`_end_overtaken_holds`): normally the one item this write just moved out
    of `queued` or `blocked` without the start queue, whose `work_item_dequeued`
    then comes before the caller's own event. It looks at the whole table, so a
    row left that way by anything else is ended here too.
    """
    wrote = (
        conn.execute(f"{sql} AND status NOT IN ({marks(ENDED)})", (*params, *ENDED)).rowcount == 1
    )
    if wrote:
        _end_overtaken_holds(conn)
    return wrote


def _end_overtaken_holds(conn) -> None:
    """A row that carries a start request and is not `queued` or `blocked` was
    held, and something other than the start queue has just moved it: a stop,
    a gate review's verdict, a skip. The start it held is over, so the request
    goes and its timeline says so, ahead of the mover's own event.

    Here, not at each write: every non-ending status write passes through
    `write_status`, the next one written included. The queue's own moves clear
    the request in the same `UPDATE` (`work_items._PUT_BACK`), so they never
    match. An ended row is left alone: its ending event already says what
    happened. One scan of `work_items`, a row per work item, per status write."""
    apart = (WorkItemStatus.QUEUED, WorkItemStatus.BLOCKED, *ENDED)
    for wid, status, saved in conn.execute(
        "SELECT id, status, queued_request FROM work_items "
        f"WHERE queued_request IS NOT NULL AND status NOT IN ({marks(apart)})",
        apart,
    ).fetchall():
        conn.execute("UPDATE work_items SET queued_request = NULL WHERE id = ?", (wid,))
        from kraft.store import chat  # it imports this module

        chat.return_held(conn, wid, json.loads(saved), chat.CANCELLED_START)
        events.append(
            conn,
            wid,
            WorkItemEvent.DEQUEUED,
            {"why": "superseded", "detail": dropped(json.loads(saved)), "to": status},
        )


def joined(detail: str | None, request: dict) -> str:
    """A dequeue's `detail` (a refusal, an error, what it came after), then
    what was dropped with it (`dropped`)."""
    return "; ".join(filter(None, [detail, dropped(request)]))


def dropped(request: dict) -> str:
    """What a dropped hold was holding, for its timeline: the verb, and what a
    person attached to it, which reaches no agent now: a steer, or the message
    of an escalation that was never sent, which nothing else records."""
    body = request.get("body") or {}
    said = f"the queued {request.get('verb', 'start')} was dropped"
    if steer := body.get("steer"):
        return f"{said}, with its steer: {steer}"
    if message := body.get("message"):
        return f"{said}, with its message: {message}"
    return said


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _span_ms(start: str | None, end: str) -> int | None:
    """Milliseconds between two ISO timestamps, or None if either is unusable.

    TypeError alongside ValueError: a naive and an aware timestamp can't be
    subtracted, and a row written outside `_now()`'s own format (a raw SQL
    fixture using sqlite's `datetime('now')`, say) can carry one. Same
    contract either way -- unusable is unusable, not a crash.
    """
    if not start:
        return None
    try:
        return int(
            (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() * 1000
        )
    except (ValueError, TypeError):
        return None


def session_wall_ms(row, now: str | None = None) -> int | None:
    """A session's wall time: the recorded one, or derived from its stamps.

    `wall_ms` is only ever written by `session_exited`, and a session that is
    paused, skipped, capped, lost or still running never reaches it -- 82 rows
    on this machine, every one of them carrying the two stamps `session_exited`
    would itself have used (Kraft-s7c04.18). The column is a cache of a value
    the row already holds, so a missing one is derived rather than counted as
    zero. That is also why this is one read-side derivation and not a `wall_ms`
    write bolted onto each of the five paths that reach a terminal status: a
    write fixes nothing retroactively, and no write at all can describe a
    session that has not stopped.

    A still-running row has no `exited_at` and derives against `now`, which is
    what makes a live node report the time it has actually spent instead of
    `0s` (Kraft-s7c04.47's totals half).

    None, never 0, when there is no usable start: zero is an answer, and it
    would be a wrong one.
    """
    if row["wall_ms"] is not None:
        return row["wall_ms"]
    return _span_ms(row["started_at"] or row["created_at"], row["exited_at"] or now or _now())


def wait_sessions(conn, work_item_ids) -> set[tuple[str, str]]:
    """The sessions among `work_item_ids`' that ran an external wait (a forge
    task watching CI, a review, a merge): each observation it made names it in
    an `external_wait_observed` record (`kraft.waits`). Such a session waits;
    it does no work of its own. `(work_item_id, session_id)` pairs: a session
    id is unique only within its item."""
    ids = list(work_item_ids)
    if not ids:
        return set()
    rows = conn.execute(
        "SELECT DISTINCT work_item_id, json_extract(payload, '$.session_id') AS sid FROM events "
        f"WHERE work_item_id IN ({','.join('?' * len(ids))}) "
        "AND type = ?",
        (*ids, ForgeEvent.EXTERNAL_WAIT_OBSERVED),
    ).fetchall()
    return {(r["work_item_id"], r["sid"]) for r in rows if r["sid"]}


def wait_timed_out_sessions(conn, work_item_ids) -> set[tuple[str, str]]:
    """The sessions among `work_item_ids`' that ended because an external
    wait timed out, as `(work_item_id, session_id)` pairs. Such a session exits
    `capped_out`, the status a fix loop's cap also writes; the wait's own
    `external_wait_ended` record (`kraft.waits`) is what tells the two apart
    (Kraft-uwbc8), so no status was added."""
    ids = list(work_item_ids)
    if not ids:
        return set()
    rows = conn.execute(
        "SELECT work_item_id, json_extract(payload, '$.session_id') AS sid FROM events "
        f"WHERE work_item_id IN ({','.join('?' * len(ids))}) "
        "AND type = ? AND json_extract(payload, '$.outcome') = 'timed_out'",
        (*ids, ForgeEvent.EXTERNAL_WAIT_ENDED),
    ).fetchall()
    return {(r["work_item_id"], r["sid"]) for r in rows if r["sid"]}


def record_state(conn, work_item_id: str, *, by: str) -> None:
    """Append `work_item_state_recorded`: the row's `status`, `stop_kind`,
    `current_node_id` and `retry_at` as they stand, and `by`, the write that
    set them.

    Time Machine replays an item's status from its events. Some writes move
    the status or cursor without any event naming the new value (a claim's
    reset, a retry); they call this after the write so the log does too."""
    row = conn.execute(
        "SELECT status, stop_kind, current_node_id, retry_at FROM work_items WHERE id = ?",
        (work_item_id,),
    ).fetchone()
    events.append(
        conn,
        work_item_id,
        WorkItemEvent.STATE_RECORDED,
        {
            "status": row["status"],
            "stop_kind": row["stop_kind"],
            "node_id": row["current_node_id"],
            "retry_at": row["retry_at"],
            "by": by,
        },
    )
