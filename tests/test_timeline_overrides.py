"""The overrides an item had at each event: what the change events left, what the row says until
one does, and the gap for the stretch before the first change."""

from __future__ import annotations

import pytest
from support.timeline_fold import CHAIN, NOW, START, ev, full

from kraft import timeline

_EMPTY = {"node_overrides": {}, "policy_override": None, "agent_overrides": None}
CASES = [
    # (event type, key, payload that sets it, the value it shows, payload that clears it)
    (
        "node_overrides_changed",
        "node_overrides",
        {"overrides": {"build": {"auto_escalate": True}}},
        {"build": {"auto_escalate": True}},
        {"overrides": {}},
    ),
    (
        "policy_override_changed",
        "policy_override",
        {"policy": {"budget": 5}},
        {"budget": 5},
        {"policy": {}},
    ),
    (
        "agent_overrides_changed",
        "agent_overrides",
        {"overrides": {"model": "opus"}},
        {"model": "opus"},
        {"overrides": {}},
    ),
]  # fmt: skip
IDS = ["node", "policy", "agent"]


@pytest.mark.parametrize(("type_", "key", "set_", "value", "clear"), CASES, ids=IDS)
def test_an_override_stands_as_the_last_change_event_left_it(type_, key, set_, value, clear):
    by_seq = {f["seq"]: f for f in full([*START, ev(4, type_, set_)])}
    assert by_seq[3][key] == _EMPTY[key]  # before the change
    assert by_seq[4][key] == value


@pytest.mark.parametrize(("type_", "key", "set_", "value", "clear"), CASES, ids=IDS)
def test_an_override_that_was_set_and_then_cleared_is_empty_again(type_, key, set_, value, clear):
    by_seq = {f["seq"]: f for f in full([*START, ev(4, type_, set_), ev(5, type_, clear)])}
    assert by_seq[4][key] == value  # it was set first, so the clear is a change the fold must make
    assert by_seq[5][key] == _EMPTY[key]  # policy and agent overrides read as None, node as {}


def test_overrides_set_at_filing_show_from_the_row_until_an_event_changes_them():
    row = {
        "node_overrides": {"build": {"auto_escalate": True}},
        "policy_override": None,
        "agent_overrides": None,
    }
    filed = timeline.expand(timeline.build(START, chain=CHAIN, now=NOW, overrides=row)["frames"])
    # exact: nothing changed it
    assert {f["node_overrides"]["build"]["auto_escalate"] for f in filed} == {True}
    changed = [*START, ev(4, "node_overrides_changed", {"overrides": {}})]
    body = timeline.build(changed, chain=CHAIN, now=NOW, overrides=row)
    frames = timeline.expand(body["frames"])
    # the value before the change was never recorded: none shows (the change's own frame repeats
    # seq 3's and is dropped)
    assert [f["node_overrides"] for f in frames] == [{}, {}, {}]


@pytest.mark.parametrize(("type_", "key", "set_", "value", "clear"), CASES, ids=IDS)
def test_a_change_to_an_override_leaves_a_gap_for_the_stretch_before_it(
    type_, key, set_, value, clear
):
    gaps = timeline.build([*START, ev(4, type_, set_)], chain=CHAIN, now=NOW)["gaps"]
    (g,) = gaps
    assert g["kind"] == f"{key}_unrecorded"
    # the three events before the change, ending where a visit would: at the change (seq 4)
    assert (g["start_seq"], g["end_seq"], g["start_index"], g["end_index"]) == (1, 4, 1, 4)
    assert timeline.build(START, chain=CHAIN, now=NOW)["gaps"] == []  # no change: the row is exact
