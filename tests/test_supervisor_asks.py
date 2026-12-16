"""An open agent's supervisor forwards the driver's ask frames to the item's desk; it does nothing
else with them."""

from __future__ import annotations

import pytest
from support.open_agent import fixture_open_agent  # noqa: F401 -- the fixture
from support.remote import until

from kraft import asks as asks_mod
from kraft.acp import asks as driver

_TEXT = driver.canonical({"command": "ls"})
_ASK = {
    "t": "ask",
    "id": "ask-1",
    "call": "c1",
    "tool": "Bash",
    "names": ["Bash"],
    "title": "ls",
    "input": _TEXT,
    "sha": driver.digest(_TEXT),
    "why": "Bash is not in the allowed tools",
    "ask_s": 300.0,
}


@pytest.fixture(autouse=True)
def _desk_policy():
    async def classify(*_):
        return True

    asks_mod.install(classify)
    yield
    asks_mod.install(None)
    asks_mod.drop_all()


def _asked(database):
    return [dict(r) for r in database.read(lambda c: c.execute("SELECT * FROM agent_asks"))]


async def test_an_open_agents_ask_frame_reaches_its_items_desk(open_agent, database):
    sup = await open_agent([{"frames": [_ASK], "sleep": 0.3}], asks=True)
    await until(lambda: _asked(database))
    [row] = _asked(database)
    assert (row["state"], row["session_id"], row["call_id"]) == ("pending", "s1", "c1")
    assert asks_mod.desk_for("w1") is not None
    assert await sup.first == "done"


async def test_without_a_desk_the_frame_is_dropped_and_the_supervisor_carries_on(
    open_agent, database
):
    sup = await open_agent([{"frames": [_ASK], "sleep": 0.2}])  # not a person's turn: no desk
    assert await sup.first == "done"
    assert _asked(database) == []
