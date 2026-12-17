"""The question an item is stopped on, a claim that expects it, and a steer
stamped with who wrote it (Kraft asks agents, part 5)."""

import pytest
from support import schema

from kraft import events, store
from kraft.vocab import GateEvent, StopKind, WorkItemEvent

AGENT = {"harness": "claude-code", "name": "payments-reviewer", "session": "s-1"}


def _asked(conn, question="which db?", kind=StopKind.QUESTION) -> int:
    reason = f"needs_context: {question}" if kind == StopKind.QUESTION else "capped 3/3"
    store.mark_needs_human(conn, "w1", "implementation", reason, kind=kind)
    (seq,) = conn.execute("SELECT MAX(seq) FROM events").fetchone()
    return seq


_AFTER = {
    "resumed": lambda c: events.append(c, "w1", WorkItemEvent.RESUMED, {"steer": None}),
    "gate_requested": lambda c: events.append(c, "w1", GateEvent.REQUESTED, {"gate": "g"}),
    "cap_stop": lambda c: _asked(c, kind=StopKind.CAP),
}


@pytest.mark.parametrize(
    ("after", "want"),
    [([], True), (["resumed"], False), (["gate_requested"], False), (["cap_stop"], False)],
    ids=["question-stop", "resumed-since", "gate-since", "cap-stop-since"],
)
def test_question_stop_is_the_current_question_or_none(tmp_path, after, want):
    conn = schema.fresh(tmp_path)
    schema.insert_item(conn)
    seq = _asked(conn)
    for a in after:
        _AFTER[a](conn)
    expected = {"seq": seq, "node": "implementation", "question": "which db?"} if want else None
    assert store.question_stop(conn, "w1") == expected


@pytest.mark.parametrize(
    ("expect", "stopped_again", "claimed"),
    [(False, False, True), (True, False, True), (True, True, False)],
    ids=["no-expectation", "same-question", "stopped-on-a-new-question"],
)
def test_a_claim_expecting_a_question_refuses_once_it_changed(
    tmp_path, expect, stopped_again, claimed
):
    conn = schema.fresh(tmp_path)
    schema.insert_item(conn)
    first = _asked(conn)
    if stopped_again:
        _asked(conn, "and which version?")
    got = store.claim_for_run(
        conn, "w1", from_statuses=["needs_human"], expect_question_seq=first if expect else None
    )
    assert got is claimed
    status = conn.execute("SELECT status FROM work_items WHERE id = 'w1'").fetchone()[0]
    assert status == ("active" if claimed else "needs_human")


@pytest.mark.parametrize(
    ("writes", "want"),
    [
        ([("a", {"source": "outside_answer", "agent": AGENT})], "outside_answer"),
        ([("a", {})], "human"),
        ([("a", {"source": "outside_answer", "agent": AGENT}), ("b", {})], "human"),
    ],
    ids=["stamped", "unstamped", "a-person-steered-after"],
)
def test_a_stamped_steer_keeps_its_source(tmp_path, writes, want):
    conn = schema.fresh(tmp_path)
    schema.insert_item(conn)
    for text, stamp in writes:
        store.set_steer(conn, "w1", text, **stamp)
    last = writes[-1][0]
    assert store.steer_source(conn, "w1", last) == want
    stamp = store.steer_stamp(conn, "w1", last)
    assert (stamp or {}).get("agent") == (AGENT if want == "outside_answer" else None)
