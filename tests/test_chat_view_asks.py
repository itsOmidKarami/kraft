"""What the chat shows of an agent's asks: per turn, from the rows, and only where there are any."""

from __future__ import annotations

import pytest
from support.store_fixtures import mk_item

from kraft import chat_view, events, store
from kraft.store import asks


async def _turn(database, sid="e1"):
    await database.write(
        lambda c: store.create_session(
            c,
            id=sid,
            work_item_id="w1",
            node_id="verify",
            hook_point="escalation",
            log_path="/l",
            result_path="/r",
            harness="claude",
        )
    )
    await database.write(
        lambda c: events.append(
            c,
            "w1",
            "escalation_message",
            {"session_id": sid, "message": "hi", "auto": False, "thread": 1, "turn": 1},
        )
    )


def _ask(database, sid="e1", call="c1", text='{"command":"ls"}', ask_s=300.0):
    return database.write(
        lambda c: asks.create(
            c,
            "w1",
            session_id=sid,
            node_id="verify",
            frame_id=f"ask-{call}",
            call_id=call,
            tools=["Bash"],
            title="ls",
            text=text,
            sha="sha",
            why="Bash is not in verify's allowed_tools",
            ask_s=ask_s,
        )
    )


def _turns(database, run_dirs):
    row = database.read(lambda c: c.execute("SELECT * FROM work_items WHERE id = 'w1'").fetchone())
    return chat_view.turns(database, run_dirs, row)


async def test_a_turn_with_no_ask_has_no_asks_key_so_the_payload_is_as_it_was(database, run_dirs):
    await mk_item(database)
    await _turn(database, "e1")
    await _turn(database, "e2")
    await _ask(database, "e2")
    first, second = _turns(database, run_dirs)
    assert "asks" not in first
    assert [a["id"] for a in second["asks"]] and len(second["asks"]) == 1


async def test_an_ask_is_shown_with_what_was_asked_and_who_decided(database, run_dirs):
    await mk_item(database)
    await _turn(database)
    ask_id = await _ask(database)
    [turn] = _turns(database, run_dirs)
    [shown] = turn["asks"]
    assert shown == {
        "id": ask_id,
        "tools": ["Bash"],
        "title": "ls",
        "input": '{"command":"ls"}',
        "sha": "sha",
        "why": "Bash is not in verify's allowed_tools",
        "state": "pending",
        "decided_by": None,
        "reason": None,
        "device": None,
        "device_agent": None,
        "created_at": shown["created_at"],
        "expires_at": shown["expires_at"],
    }
    await database.write(
        lambda c: asks.answer(c, "w1", ask_id, allow=False, device_id="dev-1", device_agent="UA")
    )
    [turn] = _turns(database, run_dirs)
    assert (turn["asks"][0]["state"], turn["asks"][0]["decided_by"]) == ("denied", "person")
    assert (turn["asks"][0]["device"], turn["asks"][0]["device_agent"]) == ("dev-1", "UA")


@pytest.mark.parametrize(
    ("decided", "shown"), [(False, 5000), (True, asks.DECIDED_INPUT)], ids=["pending", "decided"]
)
async def test_only_a_decided_ask_has_its_arguments_cut(database, run_dirs, decided, shown):
    await mk_item(database)
    await _turn(database)
    ask_id = await _ask(database, text="x" * 5000)
    if decided:
        await database.write(
            lambda c: asks.answer(c, "w1", ask_id, allow=True, device_id="d", device_agent=None)
        )
    [turn] = _turns(database, run_dirs)
    assert len(turn["asks"][0]["input"]) == shown


async def test_several_asks_come_in_the_order_they_were_put(database, run_dirs):
    await mk_item(database)
    await _turn(database)
    for call in ("c1", "c2", "c3"):
        await _ask(database, call=call)
    [turn] = _turns(database, run_dirs)
    assert [a["created_at"] for a in turn["asks"]] == sorted(a["created_at"] for a in turn["asks"])
    assert len(turn["asks"]) == 3
