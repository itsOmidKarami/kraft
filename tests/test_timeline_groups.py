"""A slice parent's frames carry its children as they stood, over hand-built logs: each child is
folded by the rules of an item of its own, and a child's event cuts a frame of the parent."""

from __future__ import annotations

import time

from support.timeline_fold import CHAIN, NOW, START, ev

from kraft import item_rules, timeline

FORK = ev(4, "slices_forked", {"generation": 1, "children": ["c1", "c2"]})


def kid(cid, key, *events):
    return timeline.Child(cid, key, f"slice {key}", list(events))


def _filed(seq):
    return ev(seq, "work_item_created", {"title": "s", "repo": "r", "status": "paused"})


def _group(parent, children):
    body = timeline.build(parent, chain=CHAIN, now=NOW, children=children)
    return body, timeline.expand(body["frames"])


def test_a_groups_frames_carry_its_children_as_they_stood_and_a_childs_event_cuts_one():
    c1 = kid(
        "c1",
        1,
        _filed(20),
        ev(21, "work_item_resumed"),
        ev(22, "node_started", {"node_id": "build"}),
    )
    c2 = kid("c2", 2, _filed(30))
    body, frames = _group([*START, FORK], [c1, c2])
    last = frames[-1]
    assert [(c["id"], c["status"], c["current_node_id"]) for c in last["children"]] == [
        ("c1", "active", "build"),
        ("c2", "paused", None),
    ]
    assert last["slices"] == {
        "done": 0,
        "needs_you": 0,
        "paused": 1,
        "running": 1,
        "queued": 0,
        "dropped": 0,
        "total": 2,
    }
    assert [(f["seq"], f["type"], f["child_id"]) for f in frames if f.get("child_id")] == [
        (20, "work_item_created", "c1"),
        (21, "work_item_resumed", "c1"),
        (22, "node_started", "c1"),
        (30, "work_item_created", "c2"),
    ]
    assert (body["events_total"], body["children_events_total"], body["last_seq"]) == (4, 4, 30)


def test_a_childs_event_shares_the_index_of_the_parents_latest_event_and_frames_are_keyed_by_seq():
    c1 = kid(
        "c1",
        1,
        _filed(20),
        ev(21, "work_item_resumed"),
        ev(22, "node_started", {"node_id": "build"}),
    )
    _, frames = _group([*START, FORK, ev(31, "pause_requested")], [c1, kid("c2", 2, _filed(30))])
    assert [(f["seq"], f["index"]) for f in frames if f.get("child_id")] == [
        (20, 4),
        (21, 4),
        (22, 4),
        (30, 4),
    ]
    assert (frames[-1]["seq"], frames[-1]["index"]) == (31, 5)  # the parent's own fifth event
    assert len({f["seq"] for f in frames}) == len(frames)


def test_a_child_with_no_event_yet_is_listed_as_not_started_and_counts_as_queued():
    _, frames = _group([*START, FORK], [kid("c1", 1), kid("c2", 2, _filed(30))])
    assert [(c["id"], c["status"], c["display_status"]) for c in frames[-1]["children"]] == [
        ("c1", "not_started", "not_started"),
        ("c2", "paused", "paused"),
    ]
    assert frames[-1]["slices"]["queued"] == 1 and frames[-1]["slices"]["total"] == 2


def test_a_slice_that_needs_you_puts_the_parent_under_needs_you_and_the_strip_follows():
    c1 = kid(
        "c1", 1,
        _filed(20), ev(21, "work_item_resumed"),
        ev(22, "work_item_needs_human", {"node_id": "build", "reason": "boom", "kind": "failed"}),
    )  # fmt: skip
    body, frames = _group([*START, FORK], [c1])
    assert (frames[-2]["display_status"], frames[-1]["display_status"]) == ("running", "needs_you")
    assert frames[-1]["children"][0]["display_status"] == "failed"  # the child's own badge
    kinds = [s["kind"] for v in body["visits"] for s in v["segments"]]
    assert kinds == [
        "working",
        "you",
    ]  # the parent's visit splits where the slice began to need you


def test_a_childs_events_never_enter_the_rules_the_parents_events_feed():
    """A child's `gate_requested` is not the parent's pending gate."""
    c1 = kid("c1", 1, _filed(20), ev(21, "gate_requested", {"gate": "review", "node_id": "build"}))
    last = _group([*START, FORK], [c1])[1][-1]
    assert last["pending_gate"] is None
    assert last["children"][0]["status"] == "needs_human"


def test_a_new_generation_replaces_the_children_and_an_earlier_frame_keeps_the_old_ones():
    c1, c3 = kid("c1", 1, _filed(20)), kid("c3", 1, _filed(40))
    again = ev(41, "slices_forked", {"generation": 2, "children": ["c3"]})
    parent = [*START, ev(4, "slices_forked", {"generation": 1, "children": ["c1"]}), again]
    ids = [[c["id"] for c in f["children"]] for f in _group(parent, [c1, c3])[1] if "children" in f]
    assert ids[0] == ["c1"] and ids[-1] == ["c3"]


def test_frames_of_an_item_with_no_children_carry_no_slices_or_children_keys():
    body = timeline.build(START, chain=CHAIN, now=NOW)
    assert not any({"slices", "children", "child_ids", "child_id"} & set(f) for f in body["frames"])
    assert body["children_events_total"] == 0


def test_a_group_frame_sends_only_the_children_that_changed_and_expand_restores_the_rest():
    ids = [f"c{n}" for n in range(1, 9)]
    parent = [*START, ev(4, "slices_forked", {"generation": 1, "children": ids})]
    kids = [kid(c, n, _filed(20 + n)) for n, c in enumerate(ids, 1)]
    kids[2] = kid("c3", 3, _filed(23), ev(40, "work_item_resumed"))  # one more event, on c3 alone
    body, frames = _group(parent, kids)
    first = next(
        f for f in body["frames"] if "children" in f
    )  # the group's first frame: the fork's
    last = body["frames"][-1]
    assert (
        len(first["children"]) == 8 and first["child_ids"] == ids
    )  # the first frame names them all
    # the wire carries the one that moved
    assert [c["id"] for c in last["children"]] == ["c3"] and "child_ids" not in last
    assert [c["id"] for c in frames[-1]["children"]] == ids  # expand puts the list back, in order
    assert frames[-1]["children"][2]["status"] == "active"


def test_a_childs_event_does_not_make_the_parent_read_its_stop_again(monkeypatch):
    """Passing `last or cid is not None` marks the parent's stop dirty at every child event and
    `stop_episode` rescans the parent's events each time: with 300 child events the calls would
    run into the hundreds."""
    calls = []
    real = item_rules.stop_episode
    monkeypatch.setattr(
        item_rules, "stop_episode", lambda *a, **k: calls.append(1) or real(*a, **k)
    )
    progress = {"node_id": "build", "task": 1, "total": 9, "title": "t"}
    c1 = kid("c1", 1, _filed(20), *[ev(21 + n, "plan_progress", progress) for n in range(300)])
    _group([*START, FORK], [c1])
    assert len(calls) < 20


def test_the_childrens_views_are_read_again_only_after_a_child_event_or_a_new_generation(
    monkeypatch,
):
    calls = []
    real = item_rules.slice_counts
    monkeypatch.setattr(
        item_rules, "slice_counts", lambda *a, **k: calls.append(1) or real(*a, **k)
    )
    parent = [*START, FORK, *[ev(100 + n, "steer_context_set") for n in range(50)]]
    _group(parent, [kid("c1", 1, _filed(20)), kid("c2", 2, _filed(30))])
    # the fork, the two child events, the last event: not one for each of the 50 parent events
    assert len(calls) <= 5


def test_a_family_of_two_thousand_events_folds_inside_a_generous_ceiling():
    """A ceiling, not a benchmark (the replay script prints the real times): a fold that rescans
    the log for every event is quadratic and runs far past it. Measured once on the
    implementer's machine: 0.02 s for these 2,000 events, so ten seconds is far past any honest
    fold."""
    progress = {"node_id": "build", "task": 1, "total": 9, "title": "t"}
    ids = ["c1", "c2", "c3", "c4"]
    parent = [*START, ev(4, "slices_forked", {"generation": 1, "children": ids})]
    parent += [ev(1000 + n, "plan_progress", progress) for n in range(1000)]
    kids = [
        kid(c, n, _filed(10 * n + 100), ev(10 * n + 101, "work_item_resumed"),
            *[ev(3000 * n + k, "plan_progress", progress) for k in range(300)])
        for n, c in enumerate(ids, 1)
    ]  # fmt: skip
    started = time.perf_counter()
    body, _ = _group(parent, kids)
    assert time.perf_counter() - started < 10
    assert body["events_total"] + body["children_events_total"] > 2000
