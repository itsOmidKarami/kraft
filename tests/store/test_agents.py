"""An item's open-agent record: one per item, a turn set and cleared, closing kept once."""

from __future__ import annotations

import sqlite3

import pytest
from support.store_fixtures import mk_item

from kraft.store import agents


def _rec(wid="w1", **kw):
    base = {
        "work_item_id": wid,
        "thread": 1,
        "job_ref": "w1-job",
        "launch_session_id": "launch-1",
        "launch_key": {"qualified": "w1:launch-1", "pgid": 7, "pid_start_time": 1.5},
        "policy_hash": "h",
        "harness": "claude",
        "sandbox": "docker",
        "egress": True,
    }
    return agents.AgentRecord(**{**base, **kw})


@pytest.mark.parametrize(
    "case",
    [
        "round-trip",
        "duplicate-create",
        "set-then-clear-turn",
        "closing-twice",
        "by-launch",
        "turn-of",
    ],
)
async def test_the_open_agent_record_contract(database, case):
    await mk_item(database)
    await mk_item(database, "w2")
    await database.write(lambda c: agents.create(c, _rec()))
    if case == "round-trip":
        got = database.read(lambda c: agents.get(c, "w1"))
        assert got.launch_key == {"qualified": "w1:launch-1", "pgid": 7, "pid_start_time": 1.5}
        assert (got.sandbox, got.egress, got.idle, got.closing) == ("docker", True, True, False)
        assert database.read(lambda c: agents.get(c, "w2")) is None
    elif case == "duplicate-create":
        with pytest.raises(sqlite3.IntegrityError):
            await database.write(lambda c: agents.create(c, _rec(launch_session_id="other")))
        await database.write(lambda c: agents.create(c, _rec("w2")))
        assert [r.work_item_id for r in database.read(agents.all)] == ["w1", "w2"]
    elif case == "set-then-clear-turn":
        await database.write(lambda c: agents.set_turn(c, "w1", "t1"))
        assert database.read(lambda c: agents.turns_running(c)) == 1
        assert database.read(lambda c: agents.get(c, "w1")).current_turn_sid == "t1"
        await database.write(lambda c: agents.clear_turn(c, "w1"))
        got = database.read(lambda c: agents.get(c, "w1"))
        assert (got.idle, got.last_turn_at is not None) == (True, True)
        assert database.read(lambda c: agents.turns_running(c)) == 0
    elif case == "closing-twice":
        await database.write(lambda c: agents.mark_closing(c, "w1"))
        first = database.read(lambda c: agents.get(c, "w1")).closing_at
        assert first is not None
        await database.write(lambda c: agents.mark_closing(c, "w1"))
        assert database.read(lambda c: agents.get(c, "w1")).closing_at == first
    elif case == "by-launch":
        assert database.read(lambda c: agents.get_by_launch(c, "w1", "launch-1")) is not None
        assert database.read(lambda c: agents.get_by_launch(c, "w1", "nope")) is None
        assert database.read(lambda c: agents.get_by_launch(c, "w2", "launch-1")) is None
    else:
        assert database.read(lambda c: agents.turn_of(c, "w1", "launch-1")) == "launch-1"
        await database.write(lambda c: agents.set_turn(c, "w1", "t1"))
        assert database.read(lambda c: agents.turn_of(c, "w1", "launch-1")) == "t1"
        assert database.read(lambda c: agents.turn_of(c, "w1", "stranger")) == "stranger"
        assert database.read(lambda c: agents.turn_of(c, "w2", "launch-1")) == "launch-1"
