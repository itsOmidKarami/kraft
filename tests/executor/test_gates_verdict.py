"""`executor.gates.apply_verdict`, and Kraft's own reviewer's verdict going
through it from `review_gates`: a verdict applies only while the gate request
it was about still stands."""

from __future__ import annotations

import pytest
from support.gate_review import (  # noqa: F401 -- autouse
    _IN_PLACE,
    POLICY,
    _chain2,
    _claude_profile,
    _passthrough_approve,
    _review_gates,
    _seed_at_gate,
    _stub_walk,
    _types,
)
from support.harness import v1_item
from support.store_fixtures import pause_w1

from kraft import events, executor, gate_review, store
from kraft.executor import walk
from kraft.executor.gates import VerdictOutcome, apply_verdict
from kraft.vocab.stop import StopKind

GATE = "human_review_approval"


def _person_approves(c):
    store.approve_gate(c, "w1", GATE)


def _asked_again(c):
    events.append(c, "w1", "gate_requested", {"gate": GATE, "node_id": GATE})


@pytest.mark.parametrize(
    ("meanwhile", "verdict", "status", "reason", "during"),
    [
        pytest.param(pause_w1, "approve", "paused", "stopped", "review", id="paused-approve"),
        pytest.param(pause_w1, "reject", "paused", "stopped", "review", id="paused-reject"),
        pytest.param(pause_w1, "undecided", "paused", "stopped", "review", id="paused-undecided"),
        pytest.param(
            _person_approves,
            "reject",
            "active",
            "gate no longer pending",
            "review",
            id="a-person-decided-first",
        ),
        pytest.param(
            _person_approves,
            "approve",
            "active",
            "gate no longer pending",
            "review",
            id="a-person-decided-first-approve",
        ),
        pytest.param(_asked_again, "approve", "needs_human", "stale", "review", id="asked-again"),
        pytest.param(
            _person_approves,
            "approve",
            "active",
            "gate no longer pending",
            "on_approve",
            id="a-person-decided-while-on-approve-ran",
        ),
        pytest.param(
            pause_w1,
            "approve",
            "paused",
            "stopped",
            "refusing",
            id="paused-while-on-approve-refused",
        ),
    ],
)
async def test_krafts_own_late_verdict_is_discarded(
    monkeypatch, database, run_dirs, meanwhile, verdict, status, reason, during
):
    """The reviewer worked for minutes, and meanwhile a person paused the item,
    decided the gate, or the gate was asked for again. Its verdict was about a
    request that no longer stands: dropped, never written over what happened,
    and nothing counted against the reject loop."""
    walks = []

    async def fake_review(db, run_dirs, *, work_item_id, **kw):
        if during == "review":
            await db.write(meanwhile)
        return verdict, "send it back"

    async def on_approve(row, gate, **kw):
        # `on_approve` awaits (an artifact's ingest): the item can move meanwhile.
        await database.write(meanwhile)
        if during == "refusing":
            return None, "the artifact changed"
        return await _passthrough_approve(row, gate, **kw)

    monkeypatch.setattr(gate_review, "review", fake_review)
    _stub_walk(monkeypatch, walks)
    await _seed_at_gate(database, run_dirs, "w1", _chain2(run_dirs), auto_gate=True)
    started = len(_types(database))

    result = await _review_gates(
        database, run_dirs, on_approve=_passthrough_approve if during == "review" else on_approve
    )

    assert result == status
    assert (
        database.read(
            lambda c: c.execute("SELECT status FROM work_items WHERE id = 'w1'").fetchone()[0]
        )
        == status
    )
    assert "work_item_needs_human" not in _types(database)[started:]
    assert walks == []
    after = _types(database)[started:]
    person = 1 if meanwhile is _person_approves else 0
    assert after.count("gate_approved") == person
    assert "gate_rejected" not in after
    discarded = [
        e
        for e in database.read(lambda c: events.read_after(c, 0, "w1"))
        if e["type"] == "gate_auto_review_discarded"
    ]
    assert (discarded[-1]["type"], discarded[-1]["payload"]["reason"]) == (
        "gate_auto_review_discarded",
        reason,
    )
    key = executor.reject_loop_key(GATE)
    assert database.read(lambda c: store.read_counter(c, "w1", key)) is None


async def _spent_cap(database, run_dirs):
    key = executor.reject_loop_key(GATE)
    for _ in range(POLICY.default.attempts):
        await database.write(lambda c: store.bump_counter(c, "w1", key, POLICY.default))


async def _held_by_w2(database, run_dirs):
    """`w2`, in place in the same checkout and working there."""
    await v1_item(database, _chain2(run_dirs, target=_IN_PLACE), repo=run_dirs.base, wid="w2")


async def _paused(database, run_dirs):
    await database.write(pause_w1)


def _index(row, node_id):
    nodes = store.effective_nodes(walk.chain_of(row), store.node_overrides_of(row))
    return next(i for i, n in enumerate(nodes) if n.id == node_id)


@pytest.mark.parametrize(
    ("verdict", "before", "expected", "event"),
    [
        pytest.param(
            "approve",
            None,
            ("applied", "gate"),
            ("gate_approved", {"by": "agent"}),
            id="approve-moves-past-the-gate",
        ),
        pytest.param(
            "reject",
            None,
            ("applied", "implementation"),
            ("gate_rejected", {"verdict": "reject", "node": "implementation"}),
            id="reject-re-enters-reject-to",
        ),
        pytest.param(
            "fixed",
            None,
            ("applied", "implementation"),
            ("gate_rejected", {"verdict": "fixed", "node": "implementation"}),
            id="fixed-re-enters-the-exec-node-before",
        ),
        pytest.param(
            "reject", _spent_cap, VerdictOutcome(True, None), None, id="reject-past-the-cap-parks"
        ),
        pytest.param(
            "approve",
            _held_by_w2,
            VerdictOutcome(True, None, held_by="w2"),
            None,
            id="held-for-the-checkout",
        ),
        pytest.param(
            "decline", None, VerdictOutcome(False, "declined"), None, id="decline-writes-nothing"
        ),
        pytest.param(
            "approve",
            _paused,
            VerdictOutcome(False, "stopped"),
            None,
            id="stale-approve-never-calls-on-approve",
        ),
        pytest.param(
            "approve",
            "refuses",
            VerdictOutcome(False, "refused"),
            None,
            id="on-approve-refuses",
        ),
        pytest.param(
            "approve",
            "pauses-in-on-approve",
            VerdictOutcome(False, "stopped"),
            None,
            id="paused-while-on-approve-ran",
        ),
        pytest.param(
            "approve",
            "pauses-and-refuses",
            VerdictOutcome(False, "stopped"),
            None,
            id="paused-while-on-approve-ran-then-refused",
        ),
        pytest.param(
            "reject",
            "pauses-in-the-reject-write",
            VerdictOutcome(False, "stopped"),
            None,
            id="paused-before-the-reject-write",
        ),
    ],
)
async def test_apply_verdict_outcomes(
    monkeypatch, database, run_dirs, verdict, before, expected, event
):
    held = before is _held_by_w2
    if held:
        await before(database, run_dirs)
    chain = _chain2(run_dirs, target=_IN_PLACE if held else None)
    await _seed_at_gate(database, run_dirs, "w1", chain, auto_gate=True)
    if callable(before) and not held:
        await before(database, run_dirs)
    rnd, seq = database.read(lambda c: store.gate_request(c, "w1", GATE))
    row = database.read(lambda c: c.execute("SELECT * FROM work_items WHERE id = 'w1'").fetchone())
    if isinstance(expected, tuple):
        at = _index(row, GATE) + 1 if expected[1] == "gate" else _index(row, expected[1])
        expected = VerdictOutcome(True, None, start=at)
    approvals = []

    async def on_approve(row, gate, **kw):
        approvals.append(gate)
        if before in ("pauses-in-on-approve", "pauses-and-refuses"):
            # Past `apply_verdict`'s pre-check: only the guard in the write is left.
            await database.write(pause_w1)
        if before in ("refuses", "pauses-and-refuses"):
            return None, "the artifact changed"
        return await _passthrough_approve(row, gate, **kw)

    if before == "pauses-in-the-reject-write":
        bump = store.bump_counter

        def pausing_bump(c, *a, **kw):
            # In the rejection's own write, ahead of `reject_gate`'s guard.
            pause_w1(c)
            return bump(c, *a, **kw)

        monkeypatch.setattr(store, "bump_counter", pausing_bump)

    last = database.read(lambda c: c.execute("SELECT MAX(seq) FROM events").fetchone()[0])

    outcome = await apply_verdict(
        database,
        "w1",
        policy=POLICY,
        on_approve=on_approve,
        gate=GATE,
        round=rnd,
        requested_seq=seq,
        verdict=verdict,
        note="send it back",
        by="agent",
    )

    assert outcome == expected
    written = database.read(lambda c: events.read_after(c, last, "w1"))
    after = database.read(
        lambda c: c.execute("SELECT * FROM work_items WHERE id = 'w1'").fetchone()
    )
    if event is not None:
        kind, fields = event
        payload = next(e["payload"] for e in written if e["type"] == kind)
        assert {k: payload[k] for k in fields} == fields
    if before is _spent_cap:
        assert (after["status"], after["stop_kind"]) == ("needs_human", "cap")
    if held:
        assert after["status"] == "queued"
        assert after["queued_request"] is not None
    paused_meanwhile = before in ("pauses-in-on-approve", "pauses-and-refuses")
    if not outcome.applied and outcome.reason != "refused":
        assert [e["type"] for e in written] == (["pause_requested"] if paused_meanwhile else [])
    if paused_meanwhile:
        assert (after["status"], after["stop_kind"]) == ("paused", None)
    if before == "pauses-in-the-reject-write":
        # The refused write rolled back whole: its pause, and the count it bumped.
        assert after["status"] == "needs_human"
        key = executor.reject_loop_key(GATE)
        assert database.read(lambda c: store.read_counter(c, "w1", key)) is None
    if before is _paused:
        assert approvals == []
    if before == "refuses":
        assert after["stop_kind"] == "config"


async def test_no_reviewer_starts_for_a_request_that_no_longer_stands(
    monkeypatch, database, run_dirs
):
    """Paused at the gate, resumed, and stopped again before the gate was asked
    for anew: whatever a reviewer decided would be discarded, so none runs."""
    reviewed = []

    async def fake_review(db, run_dirs, **kw):
        reviewed.append(kw["gate"])
        return "approve", ""

    monkeypatch.setattr(gate_review, "review", fake_review)
    await _seed_at_gate(database, run_dirs, "w1", _chain2(run_dirs), auto_gate=True)
    await database.write(pause_w1)
    await database.write(lambda c: events.append(c, "w1", "work_item_resumed", {}))
    await database.write(
        lambda c: store.mark_needs_human(c, "w1", GATE, "crashed", kind=StopKind.INFRA)
    )

    assert await _review_gates(database, run_dirs) == "awaiting_gate"
    assert reviewed == []
