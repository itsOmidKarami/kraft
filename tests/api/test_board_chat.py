"""The item's chat state on the board and the detail (`board.chat_state`)."""

from __future__ import annotations

import pytest

from kraft.api.routes import board

_CALM = {
    "taken_over": False,
    "turn_live": False,
    "waiting": False,
    "door_open": True,
    "refused": False,
    "budget_held": False,
    "last_turn": "done",
}


@pytest.mark.parametrize(
    ("facts", "state"),
    [
        ({"taken_over": True, "turn_live": True}, "taken_over"),
        ({"turn_live": True, "door_open": False}, "working"),
        ({"waiting": True, "door_open": False}, "not_started"),
        ({"refused": True}, "refused"),
        ({"refused": True, "door_open": False, "budget_held": True}, "refused"),
        ({"refused": True, "door_open": False}, "read_only"),
        ({"door_open": False, "last_turn": "failed"}, "read_only"),
        ({"last_turn": "config_error"}, "failed"),
        ({}, "closed"),
    ],
    ids=[
        "a-takeover-first",
        "a-running-turn",
        "a-message-waiting",
        "the-newest-refused",
        "refused-on-a-cap-that-binds",
        "refused-but-the-item-moved-on",
        "a-closed-door-over-a-failure",
        "the-last-turn-failed",
        "nothing-open",
    ],
)
def test_the_chat_state_takes_the_first_fact_that_holds(facts, state):
    """One state from the database, in precedence order, for the column, the
    phone card and the board."""
    assert board.chat_state(**{**_CALM, **facts}) == state
