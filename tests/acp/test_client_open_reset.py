"""An open driver forgets a turn's tool calls when it ends: an agent reuses call ids from one
prompt to the next, so a verdict, a check or a rejection count that outlived its turn would judge
the next one wrongly. What can only be learned later (a call a turn took with it) is kept."""

from __future__ import annotations

import asyncio
import json

import pytest
from support.acp import events, fake_gate, message, open_inprocess

from kraft.acp import log

BASH = {"execute": ["Bash"]}


def _call(cid="tc-1", **over) -> dict:
    return {"id": cid, "name": "shell", "kind": "execute", **over}


async def _play(tmp_path, monkeypatch, turns, *, gate, flags="", after=None, **fields):
    """One `message` per entry of `turns` (each a fake-agent prompt script), the next sent once
    the last turn ended and `after(n)` ran; then `close`. `(exit code, log records)`."""
    client, control, out, task = open_inprocess(
        tmp_path,
        monkeypatch,
        flags,
        ask=gate,
        env={"KRAFT_FAKE_ACP_PROMPTS": json.dumps(turns)},
        policy=True,
        tool_names=BASH,
        **fields,
    )
    async with asyncio.timeout(30):
        await control.until("ready")
        for n in range(1, len(turns) + 1):
            control.send(message(n, f"prompt {n}"))
            while sum(f["t"] == "turn_end" for f in control.sent) < n and not task.done():
                await asyncio.sleep(0.01)
            if after is not None and not task.done():
                after(n)
        if not task.done():
            control.send({"t": "close"})
        code = await task
    return code, list(log.records(out.getvalue().splitlines()))


@pytest.mark.parametrize(
    ("first", "second", "gate_1", "gate_2", "violates", "stop_2"),
    [
        # turn 1 rejected tc-1; in turn 2 the same id runs unasked, and the gate allows it now
        (_call(ask=True), _call(ask=False), "deny", "allow", False, None),
        # turn 1 allowed tc-1's ask; in turn 2 it runs unasked, and the gate denies it now
        (_call(ask=True), _call(ask=False), "allow", "deny", True, None),
        # turn 1's backstop looked at tc-1 and allowed it; in turn 2 the same id is looked at again
        (_call(ask=False), _call(ask=False), "allow", "deny", True, None),
        # turn 1 asked about tc-1; in turn 2 it fails unasked, and that still is looked at
        (_call(ask=True), _call(ask=False, end="failed"), "allow", "deny", True, None),
        # turn 1 ran tc-1; in turn 2 the id is a queued call that never ran, and went with a
        # cancelled turn: turn 1's `in_progress` is not turn 2's
        (_call(ask=True), _call(end="declined"), "allow", "deny", False, "cancelled"),
    ],
    ids=[
        "a-stale-deny-is-forgotten",
        "a-stale-allow-is-forgotten",
        "a-stale-check-is-forgotten",
        "a-stale-ask-is-forgotten",
        "a-stale-run-is-forgotten",
    ],
)
async def test_a_repeated_call_id_in_the_next_turn_is_judged_afresh(
    tmp_path, monkeypatch, first, second, gate_1, gate_2, violates, stop_2
):
    decisions = {"Bash": gate_1}
    code, recs = await _play(
        tmp_path,
        monkeypatch,
        [{"calls": [first]}, {"calls": [second], **({"stop": stop_2} if stop_2 else {})}],
        gate=fake_gate(decisions),
        after=lambda _n: decisions.update(Bash=gate_2),
    )

    assert bool(events(recs, "policy_violation")) is violates
    assert code == (77 if violates else 143)
    assert len(events(recs, "turn_end")) == (1 if violates else 2)


@pytest.mark.parametrize(
    ("late", "violates"),
    [
        # the agent's own late word that tc q1 never ran: nothing to check
        (_call("q1", ask=False, end="failed", announce=False), False),
        # the same id announced again is a new call, and a new call that fails unasked is checked
        (_call("q1", ask=False, end="failed"), True),
        # a bare late `completed` (no name, no kind): it ran after all, as the tool announced
        (_call("q1", ask=False, end="completed", announce=False), True),
    ],
    ids=[
        "a-late-failure-of-a-call-that-never-ran",
        "a-reused-id-that-fails-is-a-new-call",
        "a-late-completion-is-still-checked",
    ],
)
async def test_a_call_a_turn_took_with_it_is_still_judged_when_its_end_arrives_later(
    tmp_path, monkeypatch, late, violates
):
    queued = _call("q1", end="declined")  # announced, never run: the turn ends `cancelled`
    code, recs = await _play(
        tmp_path,
        monkeypatch,
        [{"calls": [queued], "stop": "cancelled"}, {"calls": [late]}],
        gate=fake_gate({"Bash": "deny"}),
    )

    assert [e["stop"] for e in events(recs, "turn_end")][:1] == ["cancelled"]
    assert bool(events(recs, "policy_violation")) is violates
    assert code == (77 if violates else 143)


async def test_the_continuation_limit_is_per_turn(tmp_path, monkeypatch):
    code, recs = await _play(
        tmp_path,
        monkeypatch,
        [{"calls": [_call("a1")]}, {"calls": [_call("a2")]}],
        gate=fake_gate({"Bash": "deny"}),
        flags="ask_all,end_on_reject",
        max_continuations=1,
    )

    assert code == 143 and not events(recs, "rejection_limit")
    assert [e["n"] for e in events(recs, "continuing")] == [1, 1]
