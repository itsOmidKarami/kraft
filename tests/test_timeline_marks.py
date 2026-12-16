"""The marks, the idle pieces and the inferred-status gaps the fold adds to a timeline, over
hand-built logs."""

from __future__ import annotations

import pytest
from support.timeline_fold import NOW, START, build, ev, session


@pytest.mark.parametrize(
    ("events", "seq", "end"),
    [
        (
            [
                *START,
                ev(4, "gate_rejected", {"gate": "review", "note": "n", "node_id": "build"}),
                ev(5, "steer_context_set"),
            ],
            4,
            5,
        ),
        (
            [
                *START,
                ev(4, "work_item_queued", {"verb": "resume"}),
                ev(5, "work_item_dequeued", {}),
            ],
            5,
            None,
        ),
        (
            [
                *START,
                ev(4, "work_item_waiting", {"node_id": "build", "retry_at": "x"}),
                ev(5, "node_started", {"node_id": "build"}),
            ],
            5,
            None,
        ),
    ],
    ids=["rejection-without-to", "dequeue-without-to", "node-started-over-a-wait"],
)
def test_a_status_the_fold_had_to_infer_is_a_gap(events, seq, end):
    gaps = [g for g in build(events)["gaps"] if g["kind"] == "status_inferred"]
    # the span is the one event, ending where a visit does: at the event after it (None when it
    # is the last)
    assert [(g["start_seq"], g["end_seq"]) for g in gaps] == [(seq, end)]


def test_events_that_name_their_status_make_no_gap_and_neither_does_an_old_creation():
    """All 357 real `work_item_created` events lack `status`: they are read as paused, which
    they were."""
    evs = [
        ev(1, "work_item_created", {"title": "t", "repo": "r"}),
        ev(2, "work_item_resumed"),
        ev(3, "gate_rejected", {"gate": "g", "to": "active"}),
    ]
    assert [g for g in build(evs)["gaps"] if g["kind"] == "status_inferred"] == []


def test_a_session_is_a_mark_from_its_creation_to_its_exit_inside_the_visit_it_ran_in():
    evs = [
        *START,
        session(4, "s1", "build", "build.main.work", round=0, attempt=1),
        ev(5, "worker_session_started", {"session_id": "s1", "pid": 1}),
        ev(6, "worker_session_exited", {"session_id": "s1", "status": "done", "wall_ms": 5}),
        session(7, "s2", "build", "build.main.work", round=1, attempt=2),
    ]
    (visit,) = build(evs)["visits"]
    assert [
        (
            m["session_id"],
            m["round"],
            m["attempt"],
            m["status"],
            m["start_seq"],
            m["end_seq"],
            m["start_index"],
            m["end_index"],
        )
        for m in visit["marks"]
    ] == [("s1", 0, 1, "done", 4, 6, 4, 6), ("s2", 1, 2, None, 7, None, 7, None)]


def test_a_session_paused_before_it_started_ends_its_mark_as_paused():
    evs = [
        *START,
        session(4, "s1", "build", "build.main.work"),
        ev(5, "worker_session_paused", {"session_id": "s1"}),
    ]
    assert [m["status"] for m in build(evs)["visits"][0]["marks"]] == ["paused"]


def test_a_stretch_of_over_thirty_minutes_with_no_event_inside_a_visit_is_idle():
    progress = {"node_id": "build", "task": 1, "total": 2, "title": "a"}
    evs = [
        *START,
        ev(4, "plan_progress", progress, at=40),
        ev(5, "plan_progress", progress, at=40 + 31 * 60),  # 31 minutes after the last event: idle
        ev(6, "plan_progress", progress, at=40 + 61 * 60),  # exactly 30 minutes: not idle
    ]
    (visit,) = build(evs)["visits"]
    assert [
        (i["start_seq"], i["end_seq"], i["start_index"], i["end_index"], i["seconds"])
        for i in visit["idle"]
    ] == [(4, 5, 4, 5, 31 * 60)]


def test_the_time_since_the_last_event_is_never_idle_so_a_cached_answer_does_not_age():
    evs = [
        *START,
        ev(4, "plan_progress", {"node_id": "build", "task": 1, "total": 1, "title": "a"}),
    ]
    assert build(evs, now=NOW)["visits"][0]["idle"] == []  # NOW is a day later


def test_a_pause_inside_a_visit_is_a_quiet_stretch_and_not_an_idle_piece():
    evs = [
        *START,
        ev(4, "pause_requested", {}, at=40),
        ev(5, "work_item_resumed", {}, at=40 + 7200),
    ]
    body = build(evs)
    assert body["visits"][0]["idle"] == []
    # `START` is paused for its first ten seconds, then the pause under test
    assert [(q["kind"], q["seconds"]) for q in body["quiet"]] == [("paused", 10), ("paused", 7200)]


def test_a_long_wait_for_a_person_is_a_you_segment_and_not_also_an_idle_piece():
    """Six hours at a gate: one strip piece, not a `you` segment with an idle piece laid over it."""
    evs = [
        *START,
        ev(4, "gate_requested", {"gate": "review", "node_id": "build"}, at=40),
        ev(5, "gate_approved", {"gate": "review", "by": "human"}, at=40 + 6 * 3600),
    ]
    (visit,) = build(evs)["visits"]
    assert "you" in [s["kind"] for s in visit["segments"]]  # the wait is on the strip already
    assert visit["idle"] == []
