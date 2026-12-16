"""The driver puts an unlisted tool to the person (`kraft.acp.asks`): the `ask` frame, the answer,
and what ends an ask unanswered. The fake agent asks before every call; the gate says `askable`
for a driver that asks it to. What an allow covers is in test_client_asks_binding.py."""

from __future__ import annotations

import asyncio
import hashlib
import json

import pytest
from support.acp import (
    ASK_CALL,
    ASK_INPUT,
    ASK_TOOLS,
    client_inprocess,
    events,
    fake_gate,
    message,
    open_inprocess,
    play_asks,
    recorded,
)

from kraft.acp import asks
from kraft.acp.client import POLICY_VIOLATION_EXIT

pytestmark = pytest.mark.usefixtures("asks_on")
TOOLS, INPUT, CALL, _play = ASK_TOOLS, ASK_INPUT, ASK_CALL, play_asks


def _option(tmp_path, cid="c1"):
    """The optionId the client answered the agent's ask about `cid` with."""
    got = [m for m in recorded(tmp_path) if m.get("id") == f"ask-{cid}" and "result" in m]
    return got[0]["result"]["outcome"].get("optionId", got[0]["result"]["outcome"]["outcome"])


@pytest.mark.parametrize(
    ("allow", "option"), [(True, "once"), (False, "no")], ids=["allowed", "declined"]
)
async def test_an_askable_ask_goes_out_as_a_frame_and_the_answer_is_the_option(
    tmp_path, monkeypatch, allow, option
):
    seen: list = []
    client, control, out, task = client_inprocess(
        tmp_path,
        monkeypatch,
        "ask_all",
        ask=fake_gate({"Bash": "askable"}, seen, ask_s=42),
        calls=[CALL],
        policy=True,
        allowlist=True,
        tool_names=TOOLS,
    )
    control.allow = allow
    assert await asyncio.wait_for(task, 30) == 0

    (frame,) = [f for f in control.sent if f["t"] == "ask"]
    text = json.dumps(INPUT, sort_keys=True, separators=(",", ":"))
    assert frame == {
        "t": "ask",
        "id": "ask-1",
        "call": "c1",
        "tool": "Bash",
        "names": ["Bash"],
        "title": "shell",
        "input": text,
        "sha": hashlib.sha256(text.encode()).hexdigest(),
        "why": "Bash: decided",
        "ask_s": 42,
    }
    assert seen[0][1]["ask"] is True
    assert _option(tmp_path) == option
    assert not [f for f in control.sent if f["t"] == "ask_end"]  # answered: nothing to end


@pytest.mark.parametrize(
    "case",
    [
        "dark",
        "entry-off",
        "only-always",
        "no-control",
        "dead-control",
        "not-askable",
        "no-input",
        "id-not-a-string",
    ],
)
async def test_a_call_that_cannot_be_answered_is_rejected_as_today_and_sends_no_frame(
    tmp_path, monkeypatch, case
):
    """Unless the person could be asked and could answer, `ask=True` is not even said to the gate,
    so it cannot answer askable."""
    if case == "dark":
        monkeypatch.setattr(asks, "ENABLED", False)
    seen: list = []
    gate = fake_gate({"Bash": "deny" if case == "not-askable" else "askable"}, seen)
    client, control, out, task = client_inprocess(
        tmp_path,
        monkeypatch,
        "only_always,ask_all" if case == "only-always" else "ask_all",
        ask=gate,
        calls=[
            {**CALL, "input": {}}
            if case == "no-input"
            else {**CALL, "id": 5}
            if case == "id-not-a-string"
            else CALL
        ],
        policy=True,
        allowlist=True,
        tool_names=TOOLS,
        asks=case != "entry-off",
    )
    if case == "no-control":
        client.control = None
    control.dead = case == "dead-control"
    assert await asyncio.wait_for(task, 30) == 0

    assert not [f for f in control.sent if f["t"] == "ask"]
    assert all(("ask" in kw) == (case == "not-askable") for _, kw in seen)  # said, and refused
    assert _option(tmp_path, 5 if case == "id-not-a-string" else "c1") in ("no", "cancelled")


async def test_a_backstop_never_asks(tmp_path, monkeypatch):
    """A call that ran with no ask is judged by the backstop with the gate's plain answer: an
    askable call it denies is a violation, and no person is asked after the fact."""
    seen: list = []
    code, records, control = await _play(
        tmp_path,
        monkeypatch,
        calls=[{**CALL, "ask": False}],
        gate=fake_gate({"Bash": "askable"}, seen),
    )
    assert code == POLICY_VIOLATION_EXIT
    assert not [f for f in control.sent if f["t"] == "ask"]
    assert events(records, "unasked_call")[0]["allowed"] is False


async def test_an_ask_nobody_answers_is_denied_at_its_deadline_and_resent_until_then(
    tmp_path, monkeypatch
):
    """The deadline is the time the person has plus the grace: until then the frame is resent."""
    monkeypatch.setattr(asks, "GRACE_S", 0.5)
    monkeypatch.setattr(asks, "RESEND_S", 0.02)
    code, _, control = await _play(
        tmp_path, monkeypatch, gate=fake_gate({"Bash": "askable"}, [], ask_s=0.1)
    )
    assert code == 0
    sent = [f for f in control.sent if f["t"] == "ask"]
    assert len(sent) >= 10 and {f["id"] for f in sent} == {"ask-1"}  # a short deadline sends ~4
    assert [f for f in control.sent if f["t"] == "ask_end"] == [
        {"t": "ask_end", "id": "ask-1", "why": "timeout"}
    ]
    assert _option(tmp_path) == "no"


@pytest.mark.parametrize(
    ("offered", "seconds"),
    [(42, 42), (1e9, asks.ASK_S), (None, asks.ASK_S), (True, asks.ASK_S), (-1, asks.ASK_S)],
    ids=["shorter", "capped", "absent", "bool", "negative"],
)
def test_a_person_has_what_the_gate_offered_up_to_five_minutes(offered, seconds):
    assert asks.window(offered) == seconds


@pytest.mark.parametrize("how", ["withdrawn", "cancelled", "closed", "turn-ended"])
async def test_an_ask_that_ends_unanswered_ends_with_ask_end(tmp_path, monkeypatch, how):
    client, control, out, task = client_inprocess(
        tmp_path,
        monkeypatch,
        "ask_all",
        ask=fake_gate({"Bash": "askable"}, []),
        calls=[{**CALL, "withdraw": how == "withdrawn", "abandon": how == "turn-ended"}],
        policy=True,
        allowlist=True,
        tool_names=TOOLS,
    )
    await control.until("ask")
    if how == "cancelled":
        client.interrupted.set()
    elif how == "closed":
        control.send({"t": "close"})
    await asyncio.wait_for(task, 30)

    why = {"withdrawn": "withdrawn", "cancelled": "cancelled"}.get(how, "ended")
    assert [f["why"] for f in control.sent if f["t"] == "ask_end"] == [why]
    if how == "turn-ended":  # the agent is told, as a pause tells it, not left waiting
        assert _option(tmp_path) == "cancelled"


@pytest.mark.parametrize(
    ("answer", "option"),
    [
        ({"id": "nope"}, "once"),  # not an ask we hold: ignored, the real answer still counts
        ({"sha": "0" * 64}, "no"),  # for other arguments than we asked with: a denial
        ({"allow": "yes"}, "no"),  # not `true`
    ],
    ids=["unknown-id-ignored", "wrong-sha-denied", "not-a-bool-denied"],
)
async def test_an_answer_for_another_id_is_ignored_and_for_other_arguments_is_a_denial(
    tmp_path, monkeypatch, answer, option
):
    client, control, out, task = client_inprocess(
        tmp_path,
        monkeypatch,
        "ask_all",
        ask=fake_gate({"Bash": "askable"}, []),
        calls=[CALL],
        policy=True,
        allowlist=True,
        tool_names=TOOLS,
    )
    await control.until("ask")
    ask = control.sent[-1]
    control.answer(ask, **answer)
    if answer.get("id") == "nope":
        control.answer(ask)
    assert await asyncio.wait_for(task, 30) == 0
    assert _option(tmp_path) == option


async def test_two_asks_are_answered_by_id(tmp_path, monkeypatch):
    calls = [
        {**CALL, "id": "c1", "wait": False},
        {**CALL, "id": "c2", "wait": False, "input": {"command": "pwd"}},
    ]
    client, control, out, task = client_inprocess(
        tmp_path,
        monkeypatch,
        "ask_all",
        ask=fake_gate({"Bash": "askable"}, []),
        calls=calls,
        policy=True,
        allowlist=True,
        tool_names=TOOLS,
    )
    await control.until("ask", 2)
    first, second = (
        next(f for f in control.sent if f["t"] == "ask" and f["call"] == c) for c in ("c1", "c2")
    )
    control.answer(first, False)
    control.answer(second, True)
    assert await asyncio.wait_for(task, 30) == 0
    assert (_option(tmp_path, "c1"), _option(tmp_path, "c2")) == ("no", "once")


@pytest.mark.parametrize("limit", [3, 0], ids=["continues", "at-the-limit"])
async def test_a_declined_ask_is_a_rejection_the_turn_continues_past(tmp_path, monkeypatch, limit):
    """OpenCode ends its turn `cancelled` after a rejection: a person's Deny gets the continuation
    a policy rejection gets, and counts toward its limit."""
    code, records, _ = await _play(
        tmp_path, monkeypatch, flags="ask_all,end_on_reject", allow=False, max_continuations=limit
    )
    prompts = [m for m in recorded(tmp_path) if m.get("method") == "session/prompt"]
    if limit:
        assert code == 0 and len(prompts) == 2
        assert "Bash: the person declined it" in json.dumps(prompts[1])
    else:
        assert code != 0 and events(records, "rejection_limit")


async def test_a_worker_that_went_away_denies_the_ask_and_asks_no_more(tmp_path, monkeypatch):
    client, control, out, task = client_inprocess(
        tmp_path,
        monkeypatch,
        "ask_all",
        ask=fake_gate({"Bash": "askable"}, []),
        calls=[CALL, {**CALL, "id": "c2"}],
        policy=True,
        allowlist=True,
        tool_names=TOOLS,
    )
    await control.until("ask")
    control.queue.put_nowait(None)  # EOF: the worker is gone
    assert await asyncio.wait_for(task, 30) == 0
    assert len([f for f in control.sent if f["t"] == "ask"]) == 1  # c2 was not asked
    assert (_option(tmp_path, "c1"), _option(tmp_path, "c2")) == ("no", "no")


async def test_a_turns_asks_and_allows_are_forgotten_when_it_ends():
    from kraft.acp.client import TurnState

    ts = TurnState()
    held = ts.asks.hold(
        cid="c", rid=1, tool="Bash", names=("Bash",), title="t", text="{}", why="w", ask_s=1
    )
    ts.asks.allowed["c"] = held.sha
    ts.reset()
    assert (ts.asks.held, ts.asks.allowed) == ({}, {})
    assert ts.asks.count == 1  # ids never repeat within a launch


async def test_an_open_agents_turn_that_ends_with_an_ask_out_ends_the_ask_with_the_turn(
    tmp_path, monkeypatch
):
    """The agent stays open: nothing else would end the ask or tell the agent."""
    _, control, _, task = open_inprocess(
        tmp_path,
        monkeypatch,
        "ask_all",
        ask=fake_gate({"Bash": "askable"}, []),
        env={"KRAFT_FAKE_ACP_PROMPTS": json.dumps([{"calls": [{**CALL, "abandon": True}]}])},
        policy=True,
        allowlist=True,
        tool_names=TOOLS,
    )
    await control.until("ready")
    control.send(message(1))
    await control.until("turn_end")
    kinds = [f["t"] for f in control.sent]
    assert kinds.index("ask_end") < kinds.index("turn_end")
    assert _option(tmp_path) == "cancelled"
    control.send({"t": "close"})
    await asyncio.wait_for(task, 30)
