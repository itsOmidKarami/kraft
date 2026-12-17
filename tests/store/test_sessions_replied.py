"""`agent_replied`: written with the exit of a person's escalation turn."""

import pytest
from support.sessions import _exit, _session
from support.store_fixtures import mk_item

from kraft import events, store


async def _escalation_turn(database, sid, *, auto, thread=3, turn=2):
    await mk_item(database)
    await _session(database, sid, node_id="implementation", hook_point="escalation", thread=thread)
    await database.write(
        lambda c: events.append(
            c,
            "w1",
            "escalation_message",
            {"session_id": sid, "message": "m", "auto": auto, "thread": thread, "turn": turn},
        )
    )


def _replies(database):
    return [
        e["payload"]
        for e in database.read(lambda c: events.read_after(c, 0, "w1"))
        if e["type"] == "agent_replied"
    ]


@pytest.mark.parametrize(
    ("auto", "status", "reason", "written"),
    [
        (False, "done", None, True),
        (False, "failed", None, True),
        (True, "done", None, False),
        (False, "done", "Kraft restarted", False),
    ],
    ids=["person-done", "person-failed", "automatic-turn", "restart"],
)
async def test_agent_replied_is_written_for_a_persons_turn_that_ended_on_its_own(
    database, auto, status, reason, written
):
    """The reply is written in the exit's own transaction, after `worker_session_exited`, so the
    chat already shows the answer when a notification about it fires."""
    await _escalation_turn(database, "e1", auto=auto)
    await _exit(database, "e1", status, reason=reason)

    expected = [{"session_id": "e1", "status": status, "thread": 3, "turn": 2}]
    assert _replies(database) == (expected if written else [])
    if written:
        types = [e["type"] for e in database.read(lambda c: events.read_after(c, 0, "w1"))]
        assert types[-2:] == ["worker_session_exited", "agent_replied"]


async def test_agent_replied_is_not_written_for_a_turn_a_stop_ended(database):
    """A Stop pauses the row first, so the exit that follows it writes nothing."""
    await _escalation_turn(database, "e1", auto=False)
    await database.write(lambda c: store.stop_escalation_session(c, "w1", "e1", by_person=True))
    await _exit(database, "e1", "failed")

    assert _replies(database) == []


async def test_agent_replied_is_not_written_for_a_session_that_is_not_an_escalation_turn(database):
    await mk_item(database)
    await _session(database, "s1")
    await _exit(database, "s1", "done")

    assert _replies(database) == []
