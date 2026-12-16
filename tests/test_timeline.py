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


def starts(*nodes, extra=()):
    """Resume, then `node_started` for each node, a minute apart, then `extra`."""
    evs = [CREATED, ev(2, "work_item_resumed")]
    for n, node in enumerate(nodes):
        evs.append(ev(10 + n, "node_started", {"node_id": node}, at=100 + 60 * n))
    return [*evs, *extra]


def test_restarts_of_one_node_while_it_waits_merge_into_one_visit():
    evs = starts(
        "build",
        extra=[
            ev(20, "work_item_waiting", {"node_id": "build", "retry_at": "2999-01-01"}, at=200),
            ev(21, "node_started", {"node_id": "build"}, at=300),
        ],
    )
    visits = build(evs)["visits"]
    assert [(v["node_id"], [s["kind"] for s in v["segments"]]) for v in visits] == [
        ("build", ["working", "waiting", "working"])
    ]
    assert visits[0]["open"] is True and visits[0]["end"] is None


def test_a_node_visited_again_after_a_later_one_ran_is_a_send_back():
    visits = build(starts("plan", "build", "review", "build", "review"))["visits"]
    assert [(v["node_id"], v["number"], v["of"], v["send_back"]) for v in visits] == [
        ("plan", 1, 1, False),
        ("build", 1, 2, False),
        ("review", 1, 2, False),
        ("build", 2, 2, True),
        ("review", 2, 2, False),
    ]


def _state(seq, node):
    return {
        "seq": seq,
        "at": ev(seq, "x", at=seq * 10)["created_at"],
        "status": "active",
        "active_node_id": node,
        "display_status": "running",
    }


def test_the_send_back_rule_asks_the_rank_it_is_given_for_the_node_and_the_event():
    """PR 3 passes the chain as it stood at `seq`; the fold must not read a fixed order."""
    states = [_state(1, "a"), _state(2, "b"), _state(3, "a")]
    seen = []

    def forward(node, seq):
        seen.append((node, seq))
        return {"a": 0, "b": 1}[node]

    visits, _ = timeline._spans(states, forward)
    assert [v["send_back"] for v in visits] == [False, False, True]
    assert ("a", 3) in seen
    visits, _ = timeline._spans(states, lambda node, seq: {"a": 1, "b": 0}[node])
    assert [v["send_back"] for v in visits] == [False, False, False]


def test_nodes_entered_within_one_write_still_make_a_visit_each():
    """A skip chain enters nodes microseconds apart. The 50 ms rule folds them into one
    frame, but each node was visited: visits read the state after every event."""
    evs = [
        CREATED,
        ev(2, "work_item_resumed", at=20),
        ev(3, "node_started", {"node_id": "plan"}, at=100),
        ev(4, "node_skipped", {"node_id": "plan", "gate": None, "note": None}, at=100.001),
        ev(5, "node_started", {"node_id": "build"}, at=100.002),
        ev(6, "node_skipped", {"node_id": "build", "gate": None, "note": None}, at=100.003),
        ev(7, "node_started", {"node_id": "review"}, at=100.004),
    ]
    body = build(evs)
    assert [f["seq"] for f in body["frames"] if f["seq"] > 2] == [7]  # one frame for the chain
    assert [v["node_id"] for v in body["visits"]] == ["plan", "build", "review"]


def test_a_stretch_with_no_node_running_is_quiet_and_has_a_length():
    evs = starts(
        "build",
        extra=[
            ev(30, "pause_requested", {"sessions": []}, at=400),
            ev(31, "work_item_resumed", at=400 + 6 * 3600 + 28 * 60),
        ],
    )
    quiet = build(evs)["quiet"]
    assert [q["kind"] for q in quiet] == ["paused", "paused"]  # the filing, then the pause
    assert quiet[-1]["seconds"] == 6 * 3600 + 28 * 60
    assert quiet[0]["start_seq"] == 1 and quiet[0]["end_seq"] == 2


def test_a_plan_task_start_is_a_tick():
    evs = starts(
        "build",
        extra=[
            ev(
                40, "plan_progress", {"node_id": "build", "task": 2, "total": 5, "title": "Wire it"}
            ),
        ],
    )
    assert build(evs)["ticks"] == [
        {
            "seq": 40,
            "at": ev(40, "x")["created_at"],
            "node_id": "build",
            "task": 2,
            "total": 5,
            "title": "Wire it",
        }
    ]


def test_unknown_event_types_are_skipped_and_never_an_error():
    """Real logs from before 27 September carry these; they change nothing."""
    base = starts("build", "review")
    noisy = [
        *base,
        ev(50, "chain_spliced", {}, at=500),
        ev(51, "loop_counters_reset", {}, at=510),
        ev(52, "task_recovery_started", {}, at=520),
        ev(53, "a_type_from_the_future", {"x": 1}, at=530),
    ]
    assert build(noisy)["frames"] == build(base)["frames"]
    assert build(noisy)["visits"][0]["node_id"] == "build"


def test_a_quiet_stretch_goes_on_when_a_node_is_entered_while_the_item_stays_paused():
    """An item filed paused has its chain loaded and its first node entered before anyone
    resumes it: one stretch of quiet, not one for each node it stood at."""
    evs = [
        CREATED,
        ev(2, "node_started", {"node_id": "plan"}, at=20),
        ev(3, "node_started", {"node_id": "build"}, at=30),
        ev(4, "work_item_resumed", at=40),
    ]
    (stretch,) = build(evs)["quiet"]
    assert (stretch["kind"], stretch["start_seq"], stretch["end_seq"]) == ("paused", 1, 4)


def _without_the_new_fields(evs):
    """What an item filed before PR 1 left in its log: no `work_item_state_recorded`, no
    `status` on `work_item_created`, no `to` or `cursor` on `gate_rejected`, no `to` on
    `work_item_dequeued`."""
    dropped = {
        "work_item_created": ("status",),
        "gate_rejected": ("to", "cursor"),
        "work_item_dequeued": ("to",),
    }
    out = []
    for e in evs:
        if e["type"] == "work_item_state_recorded":
            continue
        payload = {k: v for k, v in e["payload"].items() if k not in dropped.get(e["type"], ())}
        out.append({**e, "payload": payload})
    return out


def _recorded(seq, status, node="build", *, stop_kind=None, retry_at=None, by="claim_for_run"):
    return ev(
        seq,
        "work_item_state_recorded",
        {"status": status, "stop_kind": stop_kind, "node_id": node, "retry_at": retry_at, "by": by},
        at=seq * 10 + 0.001,
    )


def _shown(evs):
    last = full(evs)[-1]
    return {"status": last["status"], "current_node_id": last["current_node_id"]}


def _at_build(status):
    return {"status": status, "current_node_id": "build"}


STOP = ev(4, "work_item_needs_human", {"node_id": "build", "reason": "boom", "kind": "failed"})

# id: (events, what the page shows with the new fields, what an old item shows)
OLD_ITEMS = {
    # the next event settles these: the same answer with and without the new fields
    "claimed-by-resume": (
        [CREATED, _recorded(2, "active"), ev(3, "work_item_resumed", at=20.002)],
        {"status": "active", "current_node_id": "build"},
        {"status": "active", "current_node_id": None},
    ),
    "wait-reentered-then-the-node-starts": (
        [
            *START,
            ev(4, "work_item_waiting", {"node_id": "build", "retry_at": "2999"}),
            _recorded(5, "active", by="mark_reentered"),
            ev(6, "node_started", {"node_id": "build"}),
        ],
        _at_build("active"),
        _at_build("active"),
    ),
    "rejection-reopened": (
        [
            *START,
            ev(4, "gate_requested", {"gate": "review", "node_id": "review"}),
            ev(
                5,
                "gate_rejected",
                {
                    "gate": "review",
                    "note": "n",
                    "node": "build",
                    "by": "human",
                    "to": "active",
                    "cursor": None,
                },
            ),
        ],
        _at_build("active"),
        _at_build("active"),
    ),
    "filed-queued-then-started": (
        [
            ev(1, "work_item_created", {"title": "t", "repo": "r", "status": "queued"}),
            ev(2, "work_item_queued", {"verb": "start", "from": "paused"}),
            _recorded(3, "active"),
            ev(4, "work_item_resumed", at=40.002),
        ],
        {"status": "active", "current_node_id": "build"},
        {"status": "active", "current_node_id": None},
    ),
    # where the new fields carry the answer: an old item shows the earlier state till the next event
    "take-queued-put-back-to-paused": (
        [
            *START,
            ev(4, "pause_requested", {"sessions": []}),
            ev(5, "work_item_queued", {"verb": "resume", "from": "paused"}),
            _recorded(6, "paused", by="take_queued"),
            ev(7, "work_item_dequeued", {"why": "paused", "detail": "", "to": "paused"}, at=60.002),
        ],
        _at_build("paused"),
        _at_build("queued"),
    ),
    "take-queued-put-back-to-needs-human": (
        [
            *START,
            STOP,
            ev(5, "work_item_queued", {"verb": "retry", "from": "needs_human"}),
            _recorded(6, "needs_human", stop_kind="failed", by="take_queued"),
            ev(
                7,
                "work_item_dequeued",
                {"why": "paused", "detail": "", "to": "needs_human"},
                at=60.002,
            ),
        ],
        _at_build("needs_human"),
        _at_build("queued"),
    ),
    "one-off-chain-approved": (
        [
            ev(1, "work_item_created", {"title": "t", "repo": "r", "status": "paused"}),
            ev(
                2, "work_item_needs_human", {"node_id": None, "reason": "changed", "kind": "config"}
            ),
            _recorded(3, "paused", None, by="approve_one_off"),
            ev(4, "one_off_chain_approved", {}, at=30.002),
        ],
        {"status": "paused", "current_node_id": None},
        {"status": "needs_human", "current_node_id": None},
    ),
    "chain-loaded": (
        [CREATED, ev(2, "chain_loaded", {}), _recorded(3, "paused", by="load_chain")],
        _at_build("paused"),
        {"status": "paused", "current_node_id": None},
    ),
    "stood-at-the-restart-node": (
        [*START, STOP, _recorded(5, "needs_human", "plan", stop_kind="failed", by="stand_at")],
        {"status": "needs_human", "current_node_id": "plan"},
        _at_build("needs_human"),
    ),
}


@pytest.mark.parametrize(("evs", "now_", "old"), OLD_ITEMS.values(), ids=OLD_ITEMS)
def test_without_the_new_fields_the_fold_shows_what_an_old_item_shows(evs, now_, old):
    assert _shown(evs) == now_
    assert _shown(_without_the_new_fields(evs)) == old
