"""The chat as the detail shows it: its turns and the dividers between them."""

from __future__ import annotations

import json

import pytest
from support.store_fixtures import mk_item

from kraft import chat_view, events, store


@pytest.fixture
async def database(database):
    await mk_item(database)
    return database


def _row(database):
    return database.read(lambda c: c.execute("SELECT * FROM work_items WHERE id = 'w1'").fetchone())


def _event(database, kind: str, payload: dict | None = None):
    return database.write(lambda c: events.append(c, "w1", kind, payload or {}))


def _message(database, thread: int = 1, sid: str = "e1"):
    return _event(
        database,
        "escalation_message",
        {"session_id": sid, "message": "hi", "auto": False, "thread": thread, "turn": 1},
    )


@pytest.mark.parametrize(
    ("timeline", "want"),
    [
        pytest.param(
            ["message", "work_item_retried"], ["Closed: you retried the item"], id="retried"
        ),
        pytest.param(["message", "gate_approved"], [chat_view.READ_ONLY], id="left-the-door"),
        pytest.param(
            ["message", "work_item_resumed", "work_item_completed"],
            [chat_view.READ_ONLY],
            id="read-only-once",
        ),
        pytest.param(["work_item_retried", "message"], [], id="no-turn-before"),
        pytest.param(["message", "thread2"], ["Thread 2: a new conversation"], id="new-thread"),
    ],
)
async def test_dividers_mark_each_change_to_the_conversation(database, timeline, want):
    for kind in timeline:
        if kind == "message":
            await _message(database)
        elif kind == "thread2":
            await _message(database, thread=2, sid="e2")
        else:
            await _event(database, kind)
    got = chat_view.dividers(database, _row(database))
    assert [d["text"] for d in got] == want
    assert all(d["at"] for d in got)


@pytest.mark.parametrize("by_person", [True, False], ids=["stop", "another-door"])
async def test_a_turn_a_person_stopped_says_so(database, run_dirs, tmp_path, by_person):
    """Stop by the person reads as theirs; a door that stops the turn on its
    way (a retry, an abandon) does not. Its answer is what the log concluded."""
    log = tmp_path / "e1.log"
    log.write_text(json.dumps({"type": "result", "result": "Done."}) + "\n")
    await database.write(
        lambda c: store.create_session(
            c,
            id="e1",
            work_item_id="w1",
            node_id="verify",
            hook_point="escalation",
            log_path=str(log),
            result_path="/r/e1",
            harness="claude",
        )
    )
    await _message(database)
    await database.write(
        lambda c: store.stop_escalation_session(c, "w1", "e1", by_person=by_person)
    )

    [turn] = chat_view.turns(database, run_dirs, _row(database))

    assert turn["stopped_by_you"] is by_person
    assert (turn["status"], turn["answer"], turn["node"]) == ("paused", "Done.", "verify")
