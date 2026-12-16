"""The board says which agent has an item's gate, and until when: list rows
and the detail alike, the item still `needs_you`."""

from __future__ import annotations

import pytest
from support.agent_asks import at_gate, seat_agent
from support.api import _orchestrator_db

from kraft import agent_asks


def _do(fn):
    import sqlite3

    with _orchestrator_db() as c, c:
        c.row_factory = sqlite3.Row
        fn(c)


def open_untaken(ask_id):
    pass


def open_taken(ask_id):
    _do(lambda c: agent_asks.take_ask(c, ask_id))


def deadline_handed(ask_id):
    _do(lambda c: agent_asks.hand_back(c, ask_id, "deadline"))


def closed(ask_id):
    _do(lambda c: agent_asks.close_ask(c, ask_id, "declined", hand_back="declined"))


@pytest.mark.parametrize(
    ("arrange", "shown"),
    [
        pytest.param(open_untaken, True, id="open"),
        pytest.param(open_taken, True, id="taken"),
        pytest.param(deadline_handed, False, id="handed-back"),
        pytest.param(closed, False, id="closed"),
    ],
)
def test_with_agent_on_the_board(client, repo, arrange, shown):
    wid = at_gate(client, repo)
    ask_id = seat_agent(client, wid)
    arrange(ask_id)
    (row,) = [r for r in client.get("/api/work-items").json()["items"] if r["id"] == wid]
    detail = client.get(f"/api/work-items/{wid}").json()
    assert row["with_agent"] == detail["with_agent"]
    assert row["display_status"] == detail["display_status"] == "needs_you"
    if shown:
        assert row["with_agent"] | {"until": None} == {
            "ask_id": ask_id,
            "name": "reviewer",
            "harness": "claude-code",
            "until": None,
        }
    else:
        assert row["with_agent"] is None
