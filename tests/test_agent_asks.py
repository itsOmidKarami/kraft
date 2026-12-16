from __future__ import annotations

import asyncio

import pytest
from support.store_fixtures import mk_item

from kraft import agent_asks, events
from kraft.agent_asks import Listening
from kraft.identity import AgentIdentity
from kraft.vocab import AgentEvent

ID = AgentIdentity("claude-code", "rev", "s1")


class Clock:
    def __init__(self, at: float = 0) -> None:
        self.at = at

    def __call__(self) -> float:
        return self.at


def _replay(lst: Listening, clock: Clock, calls) -> None:
    for kind, at in calls:
        clock.at = at
        if kind == "heard":
            lst.heard(ID)
        elif kind == "stream":
            lst.heard(ID, stream=True)
        else:
            lst.closed(ID)


@pytest.mark.parametrize(
    ("calls", "now", "expected", "seen"),
    [
        pytest.param([("heard", 0)], 119, 0, 0, id="inbox-call-listens-two-minutes"),
        pytest.param([("heard", 0)], 121, None, 0, id="then-stops"),
        pytest.param(
            [("stream", 0)], 10_000, 10_000, 10_000, id="an-open-stream-listens-until-closed"
        ),
        pytest.param(
            [("stream", 0), ("closed", 50)], 169, 50, 50, id="closing-the-stream-counts-as-heard"
        ),
        pytest.param(
            [("stream", 0), ("stream", 1), ("closed", 2)],
            10_000,
            10_000,
            10_000,
            id="two-streams-one-closed",
        ),
    ],
)
def test_listening(calls, now, expected, seen):
    clock = Clock()
    lst = Listening(clock=clock)
    _replay(lst, clock, calls)
    clock.at = now
    assert lst.last_heard(ID) == expected
    assert lst.last_seen(ID) == seen


def test_an_agent_identity_without_a_session_hears_its_freshest_session():
    clock = Clock()
    lst = Listening(clock=clock)
    lst.heard(ID)
    clock.at = 5
    lst.heard(AgentIdentity("claude-code", "rev", "s2"))
    agent = AgentIdentity("claude-code", "rev")
    assert lst.last_heard(agent) == 5
    assert lst.freshest(agent) == AgentIdentity("claude-code", "rev", "s2")


@pytest.mark.parametrize(
    ("calls", "asked", "now", "expected"),
    [
        pytest.param(
            [("stream", None, "s1")],
            ("rev", "s1"),
            10_000,
            10_000,
            id="nameless-stream-listens-for-its-session",
        ),
        pytest.param(
            [("stream", None, "s1")],
            ("rev", None),
            10_000,
            None,
            id="nameless-stream-alone-has-no-name",
        ),
        pytest.param(
            [("goes_by", "rev", "s1"), ("stream", None, "s1")],
            ("rev", None),
            10_000,
            10_000,
            id="nameless-stream-found-by-a-name-it-went-by",
        ),
        pytest.param(
            [("heard", "rev", "s1")],
            ("other", "s1"),
            100,
            0,
            id="a-session-is-not-compared-by-name",
        ),
    ],
)
def test_a_session_listens_whatever_name_it_calls_with(calls, asked, now, expected):
    clock = Clock()
    lst = Listening(clock=clock)
    for kind, name, session in calls:
        who = AgentIdentity("claude-code", name, session)
        if kind == "goes_by":
            lst.goes_by(who)
        else:
            lst.heard(who, stream=kind == "stream")
    clock.at = now
    assert lst.last_heard(AgentIdentity("claude-code", *asked)) == expected


async def test_wait_returns_on_wake_and_on_timeout():
    lst = Listening()
    await lst.wait(ID, 0.05)
    waiting = asyncio.create_task(lst.wait(ID, 5))
    await asyncio.sleep(0)
    lst.wake(AgentIdentity("claude-code", "rev"))
    lst.goes_by(ID)
    lst.wake(ID)
    await asyncio.wait_for(waiting, 1)


def _start(c, ask_id="ask_1", wid="w1"):
    events.append(
        c,
        wid,
        AgentEvent.ASK_STARTED,
        {
            "ask_id": ask_id,
            "kind": "gate_review",
            "agent": {"harness": "claude-code", "name": "rev", "session": "s1"},
            "grant_id": "gr_1",
            "answer_by": "x",
            "gate": "plan_approval",
        },
    )


async def test_an_ask_closes_once(database):
    await mk_item(database)
    await database.write(_start)
    first = await database.write(
        lambda c: agent_asks.close_ask(c, "ask_1", "declined", hand_back="declined")
    )
    again = await database.write(
        lambda c: agent_asks.close_ask(c, "ask_1", "declined", hand_back="declined")
    )
    assert (first, again) == (True, False)
    kinds = database.read(
        lambda c: [
            e["type"] for e in events.read_after(c, 0, "w1") if e["type"].startswith("agent_")
        ]
    )
    assert kinds == ["agent_ask_started", "agent_ask_closed", "agent_ask_handed_to_person"]
    assert database.read(agent_asks.open_asks) == []
    assert database.read(lambda c: agent_asks.ask_of(c, "ask_1"))["outcome"] == "declined"
