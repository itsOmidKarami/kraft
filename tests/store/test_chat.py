"""A chat message's record: consumed by its turn's row, returned by what ends it otherwise."""

from __future__ import annotations

import json

import pytest
from support.sessions import _session
from support.store_fixtures import mk_item

from kraft import store
from kraft.store import chat


@pytest.fixture
async def database(database):
    await mk_item(database)
    return database


def _new(database, text="help"):
    return database.write(
        lambda c: chat.create(c, "w1", thread=1, text=text, sender="you", new_thread=False)
    )


def _sessions(database):
    return database.read(
        lambda c: c.execute("SELECT id FROM worker_sessions WHERE work_item_id = 'w1'").fetchall()
    )


@pytest.mark.parametrize(
    "before",
    [
        pytest.param(None, id="waiting-is-consumed"),
        pytest.param("withdraw", id="withdrawn-starts-nothing"),
        pytest.param("return", id="returned-starts-nothing"),
    ],
)
async def test_a_turns_row_consumes_its_message_only_while_it_waits(database, before):
    """The row and the delete are one write: a message withdrawn or returned
    first leaves no row, and the turn's start raises `MessageWithdrawn`."""
    mid = await _new(database)
    if before == "withdraw":
        assert (await database.write(lambda c: chat.withdraw(c, "w1")))["id"] == mid
    elif before == "return":
        await database.write(lambda c: chat.return_waiting(c, "w1", chat.RETRIED))
    if before is None:
        await _session(database, "s1", hook_point="escalation", chat_message_id=mid)
        assert [r["id"] for r in _sessions(database)] == ["s1"]
        assert database.read(lambda c: chat.messages(c, "w1")) == []
        return
    with pytest.raises(store.MessageWithdrawn):
        await _session(database, "s1", hook_point="escalation", chat_message_id=mid)
    assert _sessions(database) == []


async def test_return_waiting_keeps_the_message_its_queue_still_holds(database):
    """A queued `escalate` replays its message by id: returning it would strand
    the replay, so only the startup sweep of an emptied queue may."""
    mid = await _new(database)
    request = {"verb": "escalate", "body": {"message": "help", "message_id": mid}}
    await database.write(
        lambda c: c.execute(
            "UPDATE work_items SET status = 'queued', queued_request = ? WHERE id = 'w1'",
            (json.dumps(request),),
        )
    )
    assert await database.write(lambda c: chat.sweep(c)) == 0
    assert database.read(lambda c: chat.waiting(c, "w1"))["id"] == mid
    await database.write(lambda c: c.execute("UPDATE work_items SET status = 'paused' WHERE 1"))
    assert await database.write(lambda c: chat.sweep(c)) == 1
    got = database.read(lambda c: chat.get(c, "w1", mid))
    assert (got["state"], got["reason"]) == ("returned", chat.RESTARTED)


async def test_a_new_message_replaces_a_refused_or_returned_one(database):
    old = await database.write(
        lambda c: chat.refuse(c, "w1", reason="cap", breach={"scope": "daily"}, text="a")
    )
    assert database.read(lambda c: chat.get(c, "w1", old))["breach"] == {"scope": "daily"}
    new = await _new(database, "b")
    assert [m["id"] for m in database.read(lambda c: chat.messages(c, "w1"))] == [new]
