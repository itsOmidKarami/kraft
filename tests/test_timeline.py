"""`kraft.timeline.build`: the fold of one item's events into frames, visits, quiet
stretches and ticks, over hand-built logs (no database)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from kraft import timeline

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
NOW = T0 + timedelta(days=1)
CHAIN = {
    "nodes": [
        {"id": "plan"},
        {"id": "build"},
        {"id": "review", "gate_after": "review"},
        {"id": "ship"},
    ]
}


def ev(seq, type_, payload=None, *, at=None):
    """An event `seq` stamped `at` seconds after T0 (default: ten seconds per seq)."""
    when = T0 + timedelta(seconds=seq * 10 if at is None else at)
    return {"seq": seq, "type": type_, "payload": payload or {}, "created_at": when.isoformat()}


def build(evs, now=NOW):
    return timeline.build(evs, chain=CHAIN, now=now)


def full(evs, now=NOW):
    return timeline.expand(build(evs, now)["frames"])


def session(seq, sid, node, hook, *, round=0, attempt=1):
    return ev(
        seq,
        "worker_session_created",
        {
            "session_id": sid,
            "node_id": node,
            "hook_point": hook,
            "round": round,
            "attempt": attempt,
            "thread": 1,
        },
    )


CREATED = ev(1, "work_item_created", {"title": "t", "repo": "r", "status": "paused"})
START = [CREATED, ev(2, "work_item_resumed"), ev(3, "node_started", {"node_id": "build"})]


def test_a_session_is_pending_then_running_then_its_exit_status():
    evs = [
        *START,
        session(4, "s1", "build", "build.main.work"),
        ev(5, "worker_session_started", {"session_id": "s1", "pid": 1}),
        ev(6, "worker_session_exited", {"session_id": "s1", "status": "done", "wall_ms": 5}),
    ]
    got = [[s["status"] for s in f.get("worker_sessions", [])] for f in full(evs)[-3:]]
    assert got == [["pending"], ["running"], ["done"]]


def test_a_frame_names_the_event_that_closed_its_write_and_the_response_counts_the_events():
    """PR 5 steps by event ("event 14 of 63") and counts new ones ("12 new events"): each
    frame says which event closed it, and the answer says how many events there are."""
    evs = [
        *START,
        ev(4, "plan_progress", {"node_id": "build", "task": 1, "total": 2, "title": "a"}),
    ]
    body = build(evs)
    assert [(f["seq"], f["type"]) for f in body["frames"]] == [
        (1, "work_item_created"),
        (2, "work_item_resumed"),
        (3, "node_started"),
    ]  # the `plan_progress` frame repeats the one before it and is dropped
    assert (body["last_seq"], body["events_total"]) == (4, 4)


def test_a_gate_is_pending_until_it_is_decided_and_its_round_is_recorded():
    evs = [
        *START,
        ev(4, "gate_requested", {"gate": "review", "node_id": "review"}),
        ev(5, "gate_approved", {"gate": "review", "by": "human"}),
    ]
    frames = full(evs)
    assert (frames[-2]["pending_gate"], frames[-2]["display_status"]) == ("review", "needs_you")
    assert frames[-1]["pending_gate"] is None
    assert frames[-1]["gate_rounds"]["review"][0]["outcome"] == "approved"
    assert frames[-1]["status"] == "active"


def test_a_frames_gate_rounds_carry_no_review_or_thread_defaults():
    """`fold_rounds` fills `review`, `threads` and `first_threads` with empty defaults for the
    live route to overwrite. A frame has no reviews to fetch, and an empty default would read
    as "0 threads": the keys are stripped."""
    evs = [
        *START,
        ev(4, "gate_requested", {"gate": "review", "node_id": "review"}),
        ev(5, "gate_approved", {"gate": "review", "by": "human"}),
    ]
    (round_,) = full(evs)[-1]["gate_rounds"]["review"]
    assert not {"review", "threads", "first_threads"} & set(round_)
    assert round_["outcome"] == "approved"


def test_a_stop_names_its_task_attempt_and_reason_and_ends_at_the_next_boundary():
    evs = [
        *START,
        session(4, "s1", "build", "build.main.work", attempt=2),
        ev(5, "worker_session_exited", {"session_id": "s1", "status": "failed", "wall_ms": 1}),
        ev(6, "work_item_needs_human", {"node_id": "build", "reason": "boom", "kind": "failed"}),
        ev(7, "work_item_resumed"),
    ]
    frames = full(evs)
    assert frames[-2]["stop"] == {
        "kind": "failed",
        "node": "build",
        "task": "build.main.work",
        "attempt": 2,
        "resume_at": None,
        "reason": "boom",
    }
    assert (frames[-2]["display_status"], frames[-1]["stop"]) == ("failed", None)


@pytest.mark.parametrize(
    ("gap_s", "frames_added"),
    [pytest.param(0.001, 1, id="one-write"), pytest.param(60, 2, id="two-writes")],
)
def test_events_of_one_write_make_one_frame(gap_s, frames_added):
    """A held approval appends `gate_approved` (the item is active) and then
    `work_item_queued` (it waits for a checkout) in one transaction, microseconds apart: one
    frame, the queued one. The same two events a minute apart are two frames. A timing rule,
    not a guarantee: two real writes inside 50 ms would also make one."""
    base = [*START, ev(4, "gate_requested", {"gate": "review", "node_id": "review"}, at=100)]
    held = [
        ev(5, "gate_approved", {"gate": "review", "by": "human"}, at=200),
        ev(6, "work_item_queued", {"verb": "continue", "why": "checkout"}, at=200 + gap_s),
    ]
    assert len(build(base + held)["frames"]) - len(build(base)["frames"]) == frames_added


def test_a_frame_that_changes_nothing_the_page_shows_is_dropped():
    evs = [
        *START,
        ev(4, "plan_progress", {"node_id": "build", "task": 1, "total": 2, "title": "a"}),
    ]
    assert len(build(evs)["frames"]) == len(build(START)["frames"])


def test_the_last_frame_is_read_at_the_clock_it_is_given_and_only_a_fresh_one_is_clock_sensitive():
    """An `escalation_message` with no session row reads as a live turn for 60 s. Only while
    it can still change with time is the answer clock sensitive: a message a minute old is
    settled (the route may cache it), so a launch-refused one is not uncached for ever."""
    evs = [
        *START,
        ev(4, "work_item_needs_human", {"node_id": "build", "reason": "x", "kind": "failed"}),
        ev(5, "escalation_message", {"session_id": "e1", "thread": 1}),
    ]
    fresh = build(evs, T0 + timedelta(seconds=51))
    stale = build(evs, T0 + timedelta(seconds=500))
    assert timeline.expand(fresh["frames"])[-1]["display_status"] == "escalated"
    assert timeline.expand(stale["frames"])[-1]["display_status"] == "failed"
    assert (fresh["clock_sensitive"], stale["clock_sensitive"]) == (True, False)


def test_an_earlier_frame_is_read_at_its_own_event_time_and_the_last_at_the_clock():
    """Frame k answers "what did the page show then": the escalation turn was new at its own
    event, whatever `now` says. Only the last frame is read at `now`."""
    evs = [
        *START,
        ev(4, "work_item_needs_human", {"node_id": "build", "reason": "x", "kind": "failed"}),
        ev(5, "escalation_message", {"session_id": "e1", "thread": 1}),
        ev(6, "steer_context_set", {}, at=600),
        ev(7, "plan_progress", {"node_id": "build", "task": 1, "total": 2, "title": "a"}, at=700),
    ]
    assert [(f["seq"], f["display_status"]) for f in full(evs)[-2:]] == [
        (5, "escalated"),
        (6, "failed"),  # seq 6 is read at 600 s, past the window; seq 7 repeats it
    ]


def test_compact_frames_carry_only_the_sessions_that_changed_and_expand_back():
    evs = [*START]
    for i in range(1, 4):
        evs += [
            session(10 * i, f"s{i}", "build", f"build.main.t{i}"),
            ev(10 * i + 1, "worker_session_exited", {"session_id": f"s{i}", "status": "done"}),
        ]
    body = build(evs)
    assert [len(f.get("worker_sessions", [])) for f in body["frames"][3:]] == [1, 1, 1, 1, 1, 1]
    assert [len(f["worker_sessions"]) for f in timeline.expand(body["frames"])[-1:]] == [3]


def test_a_node_skipped_after_a_session_marks_it_skipped_and_a_fork_clears_the_marks():
    evs = [
        *START,
        session(4, "s1", "build", "build.main.work"),
        ev(5, "worker_session_started", {"session_id": "s1", "pid": 1}),
        ev(6, "node_skipped", {"node_id": "build", "gate": None, "note": None}),
        ev(7, "scope_skipped", {"path": "build.main.work", "note": None}),
    ]
    assert full(evs)[-1]["skipped_paths"] == ["build.main.work"]
    assert full(evs)[-1]["worker_sessions"][0]["skipped"] is True
    forked = [
        *evs,
        ev(
            8,
            "run_forked",
            {
                "fork": "f",
                "parent": None,
                "scope": "node",
                "path": "build",
                "reopened": [],
                "preserved": [],
            },
        ),
    ]
    assert full(forked)[-1]["skipped_paths"] == []
