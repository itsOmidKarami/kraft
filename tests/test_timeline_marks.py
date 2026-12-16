"""The marks, the idle pieces and the inferred-status gaps the fold adds to a timeline, over
hand-built logs."""

from __future__ import annotations

import pytest
from support.timeline_fold import START, build, ev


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
