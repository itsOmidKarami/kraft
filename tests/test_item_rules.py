"""`kraft.item_rules`: the status, stop and gate rules as pure functions of rows, events
and a clock. The live detail route and `kraft.timeline` both call them."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from support.harness import v1_node, v1_task

from kraft import events, item_rules, store
from kraft.vocab import GATE_CLOSED, GateEvent, WorkItemEvent

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def ev(seq, type_, payload=None, *, at=0):
    return {
        "seq": seq,
        "type": type_,
        "payload": payload or {},
        "created_at": (T0 + timedelta(seconds=at)).isoformat(),
    }


def _stop():
    return ev(1, WorkItemEvent.NEEDS_HUMAN, {"node_id": "n", "reason": "boom", "kind": "failed"})


@pytest.mark.parametrize(
    ("window_s", "session", "escalated"),
    [
        pytest.param(30, None, True, id="new-message-no-session-row"),
        pytest.param(90, None, False, id="old-message-no-session-row"),
        pytest.param(90, "running", True, id="session-running"),
        pytest.param(30, "done", False, id="session-exited"),
    ],
)
def test_the_escalation_turn_is_live_by_its_session_or_the_launch_window(
    window_s, session, escalated
):
    evs = [_stop(), ev(2, "escalation_message", {"session_id": "e1"}, at=0)]
    stop, got = item_rules.stop_episode(
        evs, "needs_human", lambda sid: session, T0 + timedelta(seconds=window_s)
    )
    assert stop["reason"] == "boom"
    assert got is escalated


def test_a_boundary_after_the_stop_ends_it_and_the_turn_with_it():
    evs = [_stop(), ev(2, "escalation_message", {"session_id": "e1"}), ev(3, "work_item_resumed")]
    assert item_rules.stop_episode(evs, "active", lambda sid: "running", T0) == (None, False)


@pytest.mark.parametrize("closing", sorted(GATE_CLOSED))
async def test_pending_gate_in_agrees_with_the_store_for_every_closing_type(item_on, closing):
    it = await item_on(
        [v1_node("build", tasks=[v1_task("work")]), v1_node("review", "gate")], "build"
    )
    appended = [
        (GateEvent.REQUESTED, {"gate": "review", "node_id": "review"}),
        (closing, {"gate": "review", "node_id": "review"}),
    ]
    await it.database.write(lambda c: [events.append(c, it.id, t, p) for t, p in appended])
    evts = it.database.read(lambda c: events.read_after(c, 0, it.id))
    assert item_rules.pending_gate_in(evts) is None
    assert it.database.read(lambda c: store.gate_waiting(c, it.id)) is None
    assert item_rules.pending_gate_in(evts[:-1]) == "review"


def test_the_scanning_rules_read_only_the_log_up_to_the_index_they_are_given():
    """`upto` is how the fold asks "as of event i" without copying `evs[:i]` each time."""
    evs = [_stop(), ev(2, "work_item_resumed")]
    got = item_rules.stop_episode(evs, "needs_human", lambda sid: None, T0, upto=1)
    assert got[0]["reason"] == "boom"
    assert item_rules.stop_episode(evs, "active", lambda sid: None, T0) == (None, False)
    gate = [ev(1, "gate_requested", {"gate": "g"}), ev(2, "gate_approved", {"gate": "g"})]
    assert item_rules.pending_gate_in(gate, upto=1) == "g"
    assert item_rules.pending_gate_in(gate) is None


def test_cut_short_marks_the_newest_session_of_a_skipped_path_unless_it_finished():
    sessions = [
        {
            "id": "a",
            "hook_point": "build.main.work",
            "repository": None,
            "status": "done",
            "node_id": "build",
            "created_at": "2026-12-01T09:00:00+00:00",
        },
        {
            "id": "b",
            "hook_point": "build.main.work",
            "repository": None,
            "status": "running",
            "node_id": "build",
            "created_at": "2026-12-01T09:01:00+00:00",
        },
    ]
    assert item_rules.cut_short_ids(sessions, frozenset({"build.main.work"}), {}) == {"b"}
    sessions[1]["status"] = "done"
    assert item_rules.cut_short_ids(sessions, frozenset({"build.main.work"}), {}) == set()


@pytest.mark.parametrize(
    ("waiting", "stop_reason"),
    [
        pytest.param({"reason": "waiting for gpu-box"}, "waiting for gpu-box", id="says-why"),
        pytest.param({"retry_at": "2999-01-01T00:00:00+00:00"}, None, id="external-wait"),
    ],
)
def test_a_waiting_event_ends_the_stop_before_it_and_is_one_itself_when_it_says_why(
    waiting, stop_reason
):
    """A `work_item_waiting` is a boundary: the stop it follows is over, so the earlier stop's
    reason must not show while the item waits. With a reason it is the stop; without one (an
    external wait) there is none."""
    evs = [_stop(), ev(2, WorkItemEvent.WAITING, waiting)]
    stop, escalated = item_rules.stop_episode(evs, "waiting", lambda sid: None, T0)
    assert (stop or {}).get("reason") == stop_reason
    assert escalated is False


@pytest.mark.parametrize(
    ("statuses", "taken", "expected"),
    [
        ([], (), None),
        (
            ["completed", "needs_human", "paused"],
            (),
            {
                "done": 1,
                "needs_you": 1,
                "paused": 1,
                "running": 0,
                "queued": 0,
                "dropped": 0,
                "total": 3,
            },
        ),
        (
            ["needs_human"],
            ("k0",),
            {
                "done": 0,
                "needs_you": 0,
                "paused": 0,
                "running": 1,
                "queued": 0,
                "dropped": 0,
                "total": 1,
            },
        ),
        (
            ["waiting", "rate_limited", "blocked", "abandoned"],
            (),
            {
                "done": 0,
                "needs_you": 0,
                "paused": 0,
                "running": 2,
                "queued": 1,
                "dropped": 1,
                "total": 4,
            },
        ),
    ],
    ids=[
        "no-children",
        "one-of-each",
        "a-taken-over-slice-counts-as-running",
        "waiting-counts-as-running-blocked-as-queued",
    ],
)
def test_slice_counts(statuses, taken, expected):
    kids = [{"id": f"k{i}", "status": s} for i, s in enumerate(statuses)]
    assert item_rules.slice_counts(kids, set(taken)) == expected
