"""`kraft.timeline_chain`: the chain an item ran at each event, from its forks and the
chain writes in its log, and the gaps and changes that come with it."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from support.harness import v1_chain, v1_node, v1_task
from support.timeline_fold import NOW, START, ev

from kraft import timeline
from kraft import timeline_chain as tc


def raw(*ids: str) -> str:
    return v1_chain([v1_node(i, tasks=[v1_task("t")]) for i in ids], repo="r").to_json()


def nodes(span: tc.Span) -> list[str]:
    return [n["id"] for n in span.chain["nodes"]]


def stamp(seq: int) -> str:
    return ev(seq, "x")["created_at"]


EVS = [ev(s, "node_started") for s in (2, 4, 6, 8, 10, 12, 14)]


def hist(current: str, evs=EVS, forks=(), intake: str | None = None):
    return tc.history(
        current=tc.view_of(current),
        current_raw=current,
        forks=forks,
        evs=evs,
        intake_raw=intake,
    )


def test_with_no_change_the_chain_is_one_span_and_there_is_no_gap():
    h = hist(raw("a", "b"))
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "b"])]
    assert (h.gaps, h.changes) == ([], [])


def test_a_fork_takes_over_after_its_after_seq_and_the_chain_before_it_is_the_forks_copy():
    fork = SimpleNamespace(after_seq=8, materialized_chain=raw("a", "b"))
    h = hist(raw("a", "b"), forks=[fork])
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "b"]), (9, ["a", "b"])]
    assert [h.at(s).seq for s in (2, 8, 9, 14)] == [0, 0, 9, 9]
    assert h.gaps == []
    # the change is the first event after `after_seq`: seq 10, the fifth event
    assert h.changes == [{"kind": "fork", "seq": 10, "index": 5, "at": stamp(10)}]


def test_a_fork_with_no_event_after_it_is_marked_from_its_own_run_forked_event():
    """The fork's first later event is the usual mark. With none (the log ends at `after_seq`),
    the mark is the fork's own `run_forked` event, found by the fork's id: a retry always has it."""
    fork = SimpleNamespace(id="f1", after_seq=99, materialized_chain=raw("a", "b"))
    evs = [ev(2, "node_started"), ev(4, "run_forked", {"fork": "f1"}), ev(6, "node_started")]
    h = hist(raw("a", "b"), evs=evs, forks=[fork])
    assert h.changes == [{"kind": "fork", "seq": 4, "index": 2, "at": stamp(4)}]
    other = SimpleNamespace(id="f2", after_seq=99, materialized_chain=raw("a", "b"))
    assert (
        hist(raw("a", "b"), evs=evs, forks=[other]).changes == []
    )  # a stranger's run_forked is not its own


@pytest.mark.parametrize(
    "replaced",
    [
        {"replaced": raw("a", "b", "c")},
        {"replaced": {"materialized_chain": raw("a", "b", "c"), "run_chain": None}},
        {"replaced": {"materialized_chain": raw("x"), "run_chain": raw("a", "b", "c")}},
    ],
    ids=["revision-text", "sandbox-reread-intake-column", "sandbox-reread-run-column"],
)
def test_a_write_that_recorded_the_chain_it_replaced_is_undone_exactly(replaced):
    type_ = "chain_revised" if isinstance(replaced["replaced"], str) else "sandbox_reread"
    h = hist(raw("a", "b"), evs=[*EVS[:2], ev(5, type_, replaced), *EVS[3:]])
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "b", "c"]), (5, ["a", "b"])]
    assert h.gaps == []
    assert [c["kind"] for c in h.changes] == ["revision" if type_ == "chain_revised" else "reread"]


def test_a_revision_then_a_fork_reads_the_forks_copy_for_the_chain_between_them():
    """Revision at 5 (recorded), fork after 9, a later revision at 12 (recorded what ran)."""
    fork = SimpleNamespace(after_seq=9, materialized_chain=raw("a", "b"))
    evs = [
        ev(5, "chain_revised", {"replaced": raw("a", "b", "c")}),
        ev(12, "chain_revised", {"replaced": raw("a", "b")}),
        ev(14, "node_started"),
    ]
    h = hist(raw("a"), evs=evs, forks=[fork])
    assert [(s.seq, nodes(s)) for s in h.spans] == [
        (0, ["a", "b", "c"]),
        (5, ["a", "b"]),
        (10, ["a", "b"]),
        (12, ["a"]),
    ]


def _retry(after_seq: int, chain: str, *, override: bool = True, id: str = "f"):
    return SimpleNamespace(
        id=id,
        after_seq=after_seq,
        materialized_chain=chain,
        override={"path": "a"} if override else None,
    )


def test_a_retry_with_an_override_draws_the_chain_before_it_from_the_intake_chain():
    """The fork's copy has the override written in: it is the chain after the retry. The first
    retry's chain before is the item's intake chain, and a stretch drawn with the copy would
    show the changed node `x` for the whole first run."""
    h = hist(raw("a", "x"), forks=[_retry(8, raw("a", "x"))], intake=raw("a", "b"))
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "b"]), (9, ["a", "x"])]
    assert h.gaps == []


def test_a_second_retry_with_an_override_draws_the_chain_before_it_from_the_first_forks_copy():
    forks = [_retry(4, raw("a", "x"), id="f1"), _retry(10, raw("a", "y"), id="f2")]
    h = hist(raw("a", "y"), forks=forks, intake=raw("a", "b"))
    assert [(s.seq, nodes(s)) for s in h.spans] == [
        (0, ["a", "b"]),
        (5, ["a", "x"]),
        (11, ["a", "y"]),
    ]
    assert h.gaps == []


@pytest.mark.parametrize(
    "intake", [None, "not json"], ids=["no-intake-column", "unreadable-intake-column"]
)
def test_a_retry_with_an_override_and_no_known_chain_before_it_says_so(intake):
    h = hist(raw("a", "x"), forks=[_retry(8, raw("a", "x"))], intake=intake)
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "x"]), (9, ["a", "x"])]
    (g,) = h.gaps
    assert (g["kind"], g["start_seq"], g["end_seq"]) == ("chain_not_recorded", 2, 10)


def test_a_retry_with_an_override_after_a_revision_has_no_chain_before_it_either():
    """Between the revision and the retry the chain is neither the intake chain nor a fork's
    copy: it is not recorded, and the later chain stands in for it."""
    evs = [*EVS[:2], ev(5, "chain_revised", {"replaced": raw("a", "b", "c")}), *EVS[3:]]
    h = hist(raw("a", "x"), evs=evs, forks=[_retry(8, raw("a", "x"))], intake=raw("a", "b"))
    assert [(s.seq, nodes(s)) for s in h.spans] == [
        (0, ["a", "b", "c"]),
        (5, ["a", "x"]),
        (9, ["a", "x"]),
    ]
    assert [g["kind"] for g in h.gaps] == ["chain_not_recorded"]


def test_a_retry_with_no_override_still_draws_the_chain_before_it_as_its_own_copy():
    h = hist(raw("a", "b"), forks=[_retry(8, raw("a", "b"), override=False)], intake=raw("x"))
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "b"]), (9, ["a", "b"])]
    assert h.gaps == []


def test_a_revision_after_a_fork_prefers_the_chain_it_recorded_as_replaced():
    fork = _retry(3, raw("a", "b"), override=False)
    evs = [ev(2, "node_started"), ev(5, "chain_revised", {"replaced": raw("a", "c")})]
    h = hist(raw("a"), evs=[*evs, ev(8, "node_started")], forks=[fork])
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "b"]), (4, ["a", "c"]), (5, ["a"])]


def test_a_write_that_recorded_nothing_right_after_a_fork_keeps_the_forks_copy_and_makes_no_gap():
    """Rule 1 decides alone: the splice recorded nothing, so rule 3 has nothing to read, and the
    chain now (`a`) differs from the fork's copy (`a`, `b`). Skip rule 1 and the stretch between
    them shows `a`, with a gap."""
    fork = SimpleNamespace(after_seq=4, materialized_chain=raw("a", "b"))
    evs = [
        ev(2, "node_started"),
        ev(6, "node_started"),
        ev(8, tc.CHAIN_SPLICED),
        ev(10, "node_started"),
    ]
    h = hist(raw("a"), evs=evs, forks=[fork])
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "b"]), (5, ["a", "b"]), (8, ["a"])]
    assert h.gaps == []


@pytest.mark.parametrize(
    ("event", "kind", "change"),
    [
        (ev(5, tc.CHAIN_SPLICED), "chain_not_recorded", "unrecorded"),
        (ev(5, "sandbox_reread", {"old": None, "new": None}), "chain_not_recorded", "reread"),
        (ev(5, "chain_revised", {"gate": "g"}), "chain_not_recorded", "revision"),
        (
            ev(5, "chain_template_changed", {"from": "x", "to": "y"}),
            "chain_not_recorded",
            "unrecorded",
        ),
        (
            ev(5, "attachments_changed", {"from": [], "to": ["spec"]}),
            "chain_not_recorded",
            "unrecorded",
        ),
    ],
    ids=[
        "chain-spliced",
        "sandbox-reread-without-replaced",
        "revision-without-replaced-or-diff",
        "chain-template-changed",
        "attachments-changed",
    ],
)
def test_a_write_that_recorded_nothing_leaves_a_gap_and_shows_the_later_chain(event, kind, change):
    h = hist(raw("a", "b"), evs=[ev(2, "node_started"), event, ev(8, "node_started")])
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "b"]), (5, ["a", "b"])]
    (g,) = h.gaps
    assert g["kind"] == kind
    assert g["note"] == tc.NOTES[kind]
    # the gap covers the event of the span before the write (seq 2) and ends where visits end:
    # at the next event, the write (seq 5)
    assert (g["start_seq"], g["end_seq"], g["start_index"], g["end_index"]) == (2, 5, 1, 2)
    assert (g["start"], g["end"]) == (stamp(2), stamp(5))
    assert [c["kind"] for c in h.changes] == [change]


def test_a_span_with_no_events_in_it_makes_no_gap_but_is_still_a_change():
    h = hist(raw("a"), evs=[ev(5, tc.CHAIN_SPLICED), ev(8, "node_started")])
    assert h.gaps == []  # nothing happened before the splice; there is nothing to be unsure of
    assert [(c["kind"], c["seq"], c["index"]) for c in h.changes] == [("unrecorded", 5, 1)]


def test_a_legacy_row_with_no_chain_text_still_reports_a_write_that_recorded_nothing():
    """The 92 items a splice touched have no `materialized_chain` and no `run_chain`: the later
    chain is `current` and the gap and the change are still reported."""
    current = tc.view_of(raw("a", "b"))
    evs = [ev(2, "node_started"), ev(5, tc.CHAIN_SPLICED), ev(8, "node_started")]
    h = tc.history(current=current, current_raw=None, forks=[], evs=evs)
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "b"]), (5, ["a", "b"])]
    assert [g["kind"] for g in h.gaps] == ["chain_not_recorded"]
    assert [c["kind"] for c in h.changes] == ["unrecorded"]


def test_the_rank_of_a_node_is_its_place_in_the_chain_as_it_stood_at_that_event():
    h = hist(raw("b", "a"), evs=[ev(5, "chain_revised", {"replaced": raw("a", "b")})])
    assert (h.rank("a", 3), h.rank("a", 5), h.rank("zzz", 5)) == (0, 1, 2)


def test_a_span_that_runs_to_the_last_event_is_open():
    span = tc.Log.of([ev(2, "node_started"), ev(4, "node_started")]).span(2, 99)
    assert span == {
        "start": stamp(2),
        "end": None,
        "start_seq": 2,
        "end_seq": None,
        "start_index": 1,
        "end_index": None,
    }


def test_the_same_chain_text_is_read_once():
    text = raw("a", "b")
    assert tc.view_of(text) is tc.view_of(text)
    assert tc.view_of(None) is None and tc.view_of("not json") is None


A = {"nodes": [{"id": "plan"}, {"id": "build"}, {"id": "ship"}]}
B = {"nodes": [{"id": "plan"}, {"id": "build"}]}


def test_each_frame_carries_the_chain_of_its_event_and_sends_it_only_when_it_changes():
    evs = [*START, ev(4, "chain_revised", {}), ev(5, "node_started", {"node_id": "build"})]
    hist = tc.History([tc.Span(0, A), tc.Span(4, B)], [])
    body = timeline.build(evs, chain=B, now=NOW, history=hist)
    frames = timeline.expand(body["frames"])
    assert [
        (f["seq"], [n["id"] for n in f["chain"]["nodes"]], f["summary"]["nodes_total"])
        for f in frames
    ] == [
        (1, ["plan", "build", "ship"], 3),
        (2, ["plan", "build", "ship"], 3),
        (3, ["plan", "build", "ship"], 3),
        (4, ["plan", "build"], 2),
    ]  # seq 5 repeats seq 4's frame and is dropped
    assert ["chain" in f for f in body["frames"]] == [True, False, False, True]


def test_the_send_back_rule_reads_the_chain_as_it_stood_when_the_node_was_entered_again():
    """`build` then `review`, then `build` again. With review after build (chain A) that is a
    send-back; the revision at seq 5 moved review before build (chain B), where it is not."""
    a = {"nodes": [{"id": "plan"}, {"id": "build"}, {"id": "review"}]}
    b = {"nodes": [{"id": "plan"}, {"id": "review"}, {"id": "build"}]}
    evs = [
        *START,
        ev(4, "node_started", {"node_id": "review"}),
        ev(5, "chain_revised", {}),
        ev(6, "node_started", {"node_id": "build"}),
    ]
    hist = tc.History([tc.Span(0, a), tc.Span(5, b)], [])
    visits = timeline.build(evs, chain=b, now=NOW, history=hist)["visits"]
    assert [(v["node_id"], v["send_back"]) for v in visits] == [
        ("build", False),
        ("review", False),
        ("build", False),
    ]
    visits = timeline.build(evs, chain=a, now=NOW)["visits"]  # the chain never changed: a send-back
    assert [v["send_back"] for v in visits] == [False, False, True]


def test_the_answer_lists_the_gaps_and_the_changes_the_history_found():
    gap = {
        "kind": "chain_not_recorded",
        "note": "n",
        "start": "x",
        "end": "y",
        "start_seq": 1,
        "end_seq": 2,
        "start_index": 1,
        "end_index": 2,
    }
    change = {"kind": "revision", "seq": 2, "index": 2, "at": "x"}
    hist = tc.History([tc.Span(0, A)], [gap], [change])
    body = timeline.build(START, chain=A, now=NOW, history=hist)
    assert (body["gaps"], body["changes"]) == ([gap], [change])
    body = timeline.build(START, chain=A, now=NOW)
    assert (body["gaps"], body["changes"]) == ([], [])


def _revised(after, diff):
    evs = [
        ev(2, "node_started"),
        ev(5, "chain_revised", {"gate": "g", "diff": diff}),
        ev(8, "node_started"),
    ]
    return hist(raw(*after), evs=evs)


@pytest.mark.parametrize(
    ("after", "diff", "before"),
    [
        (["a", "c"], ["  a", "- b", "  c"], ["a", "b", "c"]),
        (["a", "x", "c"], ["  a", "+ x", "  c"], ["a", "c"]),
        (["a", "x", "c"], ["  a", "- b", "+ x", "  c"], ["a", "b", "c"]),
    ],
    ids=["removed-node-comes-back", "added-node-goes", "swapped-node"],
)
def test_an_old_revision_is_undone_in_part_from_its_diff(after, diff, before):
    h = _revised(after, diff)
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, before), (5, after)]
    (g,) = h.gaps
    assert g["kind"] == "chain_partly_reconstructed"
    kept = {n["id"]: n for n in h.spans[1].chain["nodes"]}
    for n in h.spans[0].chain["nodes"]:
        if n["id"] in kept:
            assert n == kept[n["id"]]  # a node that is still there keeps its steps
        else:
            assert (n["kind"], n["steps"], n["tasks"]) == (None, None, [])  # known by name only


def test_a_revision_of_field_values_only_leaves_the_view_exact_and_makes_no_gap():
    """37 of the 38 real `chain_revised` diffs are only `~` lines: the same nodes in the same
    order, and a chain view holds no field values, so there is nothing the view is unsure of."""
    h = _revised(["a", "b"], ["  a", "~ a.t.model: 'x' -> 'y'", "  b"])
    assert [(s.seq, nodes(s)) for s in h.spans] == [(0, ["a", "b"]), (5, ["a", "b"])]
    assert h.gaps == []
    assert [c["kind"] for c in h.changes] == ["revision"]  # still a change: part 4 marks it


def test_a_diff_that_names_no_node_leaves_the_later_chain_and_says_it_was_not_recorded():
    h = _revised(["a"], [])
    assert nodes(h.spans[0]) == ["a"]
    assert [g["kind"] for g in h.gaps] == ["chain_not_recorded"]


def test_two_nodes_known_by_name_only_do_not_share_their_task_list():
    """The shared view must never be mutated, so the stubs must not share a list either."""
    h = _revised(["a"], ["- x", "- y", "  a"])
    x, y = h.spans[0].chain["nodes"][:2]
    assert x["tasks"] is not y["tasks"]
