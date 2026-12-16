"""An open agent's supervisor forwards the driver's ask frames to the item's desk; it does nothing
else with them."""

from __future__ import annotations

import asyncio

import pytest
from support.asks import asked, asks_desk, person_turn  # noqa: F401 -- asks_desk is the fixture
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


pytestmark = pytest.mark.usefixtures("asks_desk")


async def test_an_open_agents_ask_frame_reaches_its_items_desk(open_agent, database):
    await person_turn(database)
    sup = await open_agent([{"frames": [_ASK], "sleep": 0.3}], asks=True)
    await until(lambda: asked(database))
    [row] = asked(database)
    assert (row["state"], row["session_id"], row["call_id"]) == ("pending", "s1", "c1")
    assert asks_mod.desk_for("w1") is not None
    assert await sup.first == "done"


async def test_without_a_desk_the_frame_is_dropped_and_the_supervisor_carries_on(
    open_agent, database
):
    sup = await open_agent([{"frames": [_ASK], "sleep": 0.2}])  # not a person's turn: no desk
    assert await sup.first == "done"
    assert asked(database) == []


async def test_while_asking_is_off_the_frame_is_dropped_whoever_reads_it(
    open_agent, database, monkeypatch
):
    monkeypatch.setattr(driver, "ENABLED", False)
    sup = await open_agent([{"frames": [_ASK], "sleep": 0.2}], asks=True)
    assert await sup.first == "done"
    assert asked(database) == [] and asks_mod.desk_for("w1") is None


async def test_the_desk_goes_when_its_agent_does(open_agent, database):
    await person_turn(database)
    sup = await open_agent([{"frames": [_ASK], "sleep": 0.1}], asks=True)
    await until(lambda: asked(database))
    assert await sup.first == "done"
    assert "w1" in asks_mod._desks  # the agent stays open, idle, with its desk
    sup.request_close("test")
    await asyncio.wait_for(sup.closed.wait(), 10)
    assert "w1" not in asks_mod._desks
