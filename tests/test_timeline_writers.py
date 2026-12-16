"""`kraft.timeline.fold_row` against the store's own writers: after each write the row
rebuilt from the events equals the `work_items` row. A writer with no row here is one the
table in `kraft.timeline.advance` has not been checked against.

Unpinned here on purpose: `approve_one_off` (it needs a one-off chain whose review digest
matches) and `stand_at` (only the walk's restart hold writes it). Both are rows of
`test_timeline.OLD_ITEMS`, as hand-built logs. `load_chain` is in every row's setup."""

from __future__ import annotations

import pytest
from support.api import _take_lock
from support.harness import IN_PLACE, v1_node, v1_task
from support.pidfile import this_pid

from kraft import events, store, timeline

CHAIN = [
    v1_node("build", tasks=[v1_task("work")]),
    v1_node("review", "gate"),
    v1_node("ship", tasks=[v1_task("go")]),
]
LATER = "2999-01-01T00:00:00+00:00"


def _stored(it) -> dict:
    row = it.row()
    return {
        "status": row["status"],
        "stop_kind": row["stop_kind"],
        "current_node_id": row["current_node_id"],
        "retry_at": row["retry_at"],
        "archived": row["archived_at"] is not None,
        "paused_by_parent": bool(row["paused_by_parent"]),
        "takeover": row["takeover_started_at"] is not None,
        # kept while `queued` or `blocked` (`work_item_unblocked` queues a blocked item with it)
        "queued": (store.queued_request_of(row) or {}).get("verb")
        if row["status"] in ("queued", "blocked")
        else None,
    }


def _folded(it) -> dict:
    row = timeline.fold_row(it.events())
    return {
        "status": row.status,
        "stop_kind": row.stop_kind,
        "current_node_id": row.current_node_id,
        "retry_at": row.retry_at,
        "archived": row.archived_at is not None,
        "paused_by_parent": row.paused_by_parent,
        "takeover": row.takeover is not None,
        "queued": (row.queued or {}).get("verb"),
    }


def _claim(c, wid, *from_statuses):
    assert store.claim_for_run(c, wid, from_statuses=list(from_statuses))
    store.resume_work_item(c, wid, None)


def _queue(c, w):
    assert store.queue_work_item(c, w, verb="resume", body={}, headers={}, from_statuses=["paused"])


# Each row: callables `(connection, work_item_id)` run one write at a time, in order.
ROWS = {
    "stop-and-resume": [
        lambda c, w: store.mark_needs_human(c, w, "build", "boom", kind="failed"),
        lambda c, w: _claim(c, w, "needs_human"),
    ],
    "wait-and-reenter": [
        lambda c, w: store.mark_waiting(c, w, "build", LATER),
        lambda c, w: store.mark_reentered(c, w),
        lambda c, w: store.enter_node(c, w, "build"),
    ],
    "rate-limit-and-reenter": [
        lambda c, w: store.mark_rate_limited(c, w, "build", LATER),
        lambda c, w: store.mark_reentered(c, w),
        lambda c, w: store.enter_node(c, w, "build"),
    ],
    "waiting-on-slices": [
        lambda c, w: store.mark_waiting_on_slices(c, w, "build"),
        lambda c, w: store.mark_reentered(c, w),
        lambda c, w: store.enter_node(c, w, "build"),
    ],
    "pause-and-resume": [
        lambda c, w: store.pause_work_item(c, w, []),
        lambda c, w: _claim(c, w, "paused"),
    ],
    "blocked-by-dependency": [
        lambda c, w: store.mark_blocked_by_dependency(c, w, "build", ["other"]),
        lambda c, w: _claim(c, w, "paused"),
    ],
    "gate-send-back-and-approve": [
        lambda c, w: store.complete_node(c, w, "build"),
        lambda c, w: store.enter_node(c, w, "review"),
        lambda c, w: store.request_gate(c, w, "review", "review"),
        lambda c, w: store.reject_gate(c, w, "review", "redo", reopen=True, node="build"),
        lambda c, w: store.enter_node(c, w, "build"),
        lambda c, w: store.request_gate(c, w, "review", "review"),
        lambda c, w: store.approve_gate(c, w, "review"),
    ],
    "reject-without-reopening": [
        lambda c, w: store.request_gate(c, w, "build", "review"),
        lambda c, w: store.reject_gate(c, w, "review", "no", reopen=False),
    ],
    "skip": [
        lambda c, w: store.skip_node(c, w, "build", None, None, next_node_id="review"),
        lambda c, w: store.enter_node(c, w, "review"),
    ],
    "queue-and-put-back": [
        lambda c, w: store.pause_work_item(c, w, []),
        _queue,
        lambda c, w: store.take_queued(c, w),
    ],
    "dequeue": [
        lambda c, w: store.pause_work_item(c, w, []),
        _queue,
        lambda c, w: store.dequeue_work_item(c, w, why="paused"),
    ],
    "overtaken-hold": [  # a stop moves a queued item: a dequeue comes before its own event
        lambda c, w: store.pause_work_item(c, w, []),
        _queue,
        lambda c, w: store.mark_needs_human(c, w, "build", "boom", kind="failed"),
    ],
    "block-and-release": [  # `block_work_item` checks nothing; `release_blocked` moves it on
        lambda c, w: store.pause_work_item(c, w, []),
        lambda c, w: store.block_work_item(
            c, w, verb="resume", body={}, headers={}, from_statuses=["paused"]
        ),
        lambda c, w: store.release_blocked(c),
        lambda c, w: store.take_queued(c, w),
    ],
    "paused-by-broken-base": [
        lambda c, w: store.pause_for_broken_base(c, w, [], broken_by="abc", follow_up_bead=None),
    ],
    "slice-cascade-pause-and-wake": [  # `cascade_pause`, `resume_family` (executor/slices.py)
        lambda c, w: store.pause_work_item(c, w, []),
        lambda c, w: (
            c.execute("UPDATE work_items SET paused_by_parent = 1 WHERE id = ?", (w,)),
            events.append(c, w, "slice_paused", {"by": "human", "parent": "p"}),
        ),
        lambda c, w: (
            c.execute("UPDATE work_items SET paused_by_parent = 0 WHERE id = ?", (w,)),
            _queue(c, w),
        ),
    ],
    "takeover": [
        lambda c, w: (
            _take_lock(c, w, this_pid()),
            events.append(
                c, w, "takeover_started", {"session_id": f"take-{w}", "resumed_from": None}
            ),
        ),
        lambda c, w: (
            store.clear_takeover_lock(c, w),
            events.append(
                c,
                w,
                "takeover_ended",
                {"recorded": False, "warnings": [], "in_place": False, "session_id": None},
            ),
        ),
    ],
    "complete-archive-restore": [
        lambda c, w: store.mark_completed(c, w),
        lambda c, w: store.archive_work_item(c, w, "you"),
        lambda c, w: store.restore_work_item(c, w),
    ],
    "complete-then-abandon": [  # an ending is never refused: completed -> abandoned is real
        lambda c, w: store.mark_completed(c, w),
        lambda c, w: store.abandon_work_item(c, w, "dropped"),
    ],
    "cancel-after-complete": [
        lambda c, w: store.mark_completed(c, w),
        lambda c, w: store.end_work_item(c, w, "cancel", "too late"),
    ],
    "cancel-then-complete": [
        lambda c, w: store.end_work_item(c, w, "cancel", "dropped"),
        lambda c, w: store.end_work_item(c, w, "complete", "it was done"),
    ],
    "complete-by-hand-then-cancel": [
        lambda c, w: store.end_work_item(c, w, "complete", "done by hand"),
        lambda c, w: store.end_work_item(c, w, "cancel", "too late"),
    ],
    "abandon-then-complete": [
        lambda c, w: store.abandon_work_item(c, w, "dropped"),
        lambda c, w: store.mark_completed(c, w),
    ],
    "resume-after-complete": [
        lambda c, w: store.mark_completed(c, w),
        lambda c, w: store.resume_work_item(c, w, None),
    ],
    "stop-then-pause": [
        lambda c, w: store.mark_needs_human(c, w, "build", "boom", kind="failed"),
        lambda c, w: store.pause_work_item(c, w, []),
    ],
    "cancel": [lambda c, w: store.end_work_item(c, w, "cancel", "no longer needed")],
    "complete-by-hand": [lambda c, w: store.end_work_item(c, w, "complete", "done by hand")],
    "abandon": [lambda c, w: store.abandon_work_item(c, w, "dropped")],
}


@pytest.mark.parametrize("writes", ROWS.values(), ids=ROWS)
async def test_the_row_folded_from_the_events_equals_the_row_after_every_write(item_on, writes):
    it = await item_on(CHAIN, "build")
    assert _folded(it) == _stored(it)  # filing, load_chain and the first node_started
    for write in writes:
        await it.database.write(lambda c, write=write: write(c, it.id))
        assert _folded(it) == _stored(it)


HELD = {
    "approve": lambda c, w: store.approve_gate(c, w, "review"),
    "reject": lambda c, w: store.reject_gate(c, w, "review", "redo", reopen=True, node="build"),
}


@pytest.mark.parametrize("decide", HELD.values(), ids=HELD)
async def test_a_gate_decision_held_for_the_checkout_folds_to_queued(item_on, decide):
    """Another in-place item works in the checkout (a live session), so the decision pauses
    the item and queues it: `gate_approved` or `gate_rejected` names a transient status
    (`active`, or `to`: `paused` and the `cursor`), and the `work_item_queued` after it wins."""
    holder = await item_on(CHAIN, "build", wid="a", target=IN_PLACE)
    await holder.session("s1", "build.main.work", running=this_pid())
    it = await item_on(CHAIN, "review", wid="b", target=IN_PLACE)
    await it.database.write(lambda c: store.request_gate(c, "b", "review", "review"))
    assert _folded(it) == _stored(it)
    await it.database.write(lambda c: decide(c, "b"))
    assert _stored(it)["status"] == "queued"  # the hold happened; if not, fix the setup
    assert _folded(it) == _stored(it)


@pytest.mark.parametrize("to", ["paused", "needs_human"])
def test_a_dequeue_names_the_status_the_item_went_back_to(to):
    """The `to` on `work_item_dequeued` holds between that event and the next (a mover's own
    event, a state record): a frame cut there must not read `queued`. The store's rows can't
    pin it, since the event after always names the status too."""
    at = "2026-12-01T09:00:0{}+00:00"
    log = [
        {
            "seq": 1,
            "type": "work_item_created",
            "payload": {"status": "paused"},
            "created_at": at.format(1),
        },
        {
            "seq": 2,
            "type": "work_item_queued",
            "payload": {"verb": "start", "from": "paused"},
            "created_at": at.format(2),
        },
        {
            "seq": 3,
            "type": "work_item_dequeued",
            "payload": {"why": "paused", "detail": "", "to": to},
            "created_at": at.format(3),
        },
    ]
    assert timeline.fold_row(log[:2]).status == "queued"
    assert timeline.fold_row(log).status == to


@pytest.mark.parametrize(
    ("first", "then", "status"),
    [
        pytest.param("work_item_completed", "work_item_abandoned", "abandoned", id="abandoned"),
        pytest.param("work_item_abandoned", "work_item_completed", "completed", id="completed"),
        pytest.param(
            "work_item_abandoned", "work_item_manually_completed", "completed", id="by-hand"
        ),
        pytest.param("work_item_completed", "work_item_cancelled", "abandoned", id="cancelled"),
        pytest.param(
            "work_item_completed", "work_item_resumed", "completed", id="later-write-refused"
        ),
    ],
)
def test_each_ending_event_alone_ends_an_item_that_ended_and_a_later_write_does_not(
    first, then, status
):
    """`end_work_item` appends its audit event and then the ordinary one, which names the same
    status, so the store's rows can't tell the four endings apart: each one is checked on its
    own, as the second event of a log that already ended. Anything else after an ending is
    refused (`write_status`), and its event changes no status."""
    at = "2026-12-01T09:00:0{}+00:00"
    log = [
        {"seq": n, "type": t, "payload": p, "created_at": at.format(n)}
        for n, (t, p) in enumerate(
            [("work_item_created", {"status": "paused"}), (first, {}), (then, {})], 1
        )
    ]
    assert timeline.fold_row(log).status == status
