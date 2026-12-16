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
        "slots-ended-at-stop",
        "set-turn-while-a-turn-is-live",
        "set-turn-while-closing",
        "mark-closing-idle-only-skips-a-turn",
        "end-turn-with-a-self-retry-closes",
        "end-turn-with-an-older-self-retry-stays-open",
        "end-turn-after-a-job-closes",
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
        assert database.read(lambda c: agents.get(c, "w1")).current_turn_sid == "t1"
        await database.write(lambda c: agents.clear_turn(c, "w1"))
        got = database.read(lambda c: agents.get(c, "w1"))
        assert (got.idle, got.last_turn_at is not None) == (True, True)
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
    elif case == "slots-ended-at-stop":
        # Counted: the agent's running launch row and running turn row (both in
        # `running_local_sessions`). Not: its idle record, a stranger's row, or a worker of
        # another item that happens to share a session id.
        from kraft import store

        await database.write(lambda c: agents.set_turn(c, "w1", "t1"))
        for wid, sid in (("w1", "launch-1"), ("w1", "t1"), ("w1", "other"), ("w2", "t1")):
            await database.write(
                lambda c, wid=wid, sid=sid: store.create_session(
                    c,
                    id=sid,
                    work_item_id=wid,
                    node_id="verify",
                    hook_point="on.test.run",
                    log_path=f"/l/{sid}",
                    result_path=f"/r/{sid}",
                )
            )
            await database.write(
                lambda c, wid=wid, sid=sid: store.session_running(c, sid, 11, 1.0, work_item_id=wid)
            )
        assert database.read(store.running_local_sessions) == 4
        assert database.read(agents.slots_ended_at_stop) == 2
    elif case == "set-turn-while-a-turn-is-live":
        assert await database.write(lambda c: agents.set_turn(c, "w1", "t1")) is True
        assert await database.write(lambda c: agents.set_turn(c, "w1", "t2")) is False
        assert database.read(lambda c: agents.get(c, "w1")).current_turn_sid == "t1"
    elif case == "set-turn-while-closing":
        await database.write(lambda c: agents.mark_closing(c, "w1"))
        assert await database.write(lambda c: agents.set_turn(c, "w1", "t1")) is False
        assert database.read(lambda c: agents.get(c, "w1")).current_turn_sid is None
    elif case == "mark-closing-idle-only-skips-a-turn":
        await database.write(lambda c: agents.set_turn(c, "w1", "t1"))
        assert await database.write(lambda c: agents.mark_closing(c, "w1", idle_only=True)) is False
        assert database.read(lambda c: agents.get(c, "w1")).closing_at is None
        await database.write(lambda c: agents.clear_turn(c, "w1"))
        assert await database.write(lambda c: agents.mark_closing(c, "w1", idle_only=True)) is True
    elif case.startswith("end-turn"):
        from kraft import events
        from kraft.vocab import EscalationEvent

        await database.write(lambda c: agents.set_turn(c, "w1", "t1"))
        if case != "end-turn-after-a-job-closes":
            ask = lambda c: events.append(  # noqa: E731
                c, "w1", EscalationEvent.WORK_ITEM_SELF_RETRY_REQUESTED, {}
            )
            if case == "end-turn-with-an-older-self-retry-stays-open":
                await database.write(ask)  # before the turn's cursor
            cursor = database.read(lambda c: events.last_seq(c, "w1"))
            if case == "end-turn-with-a-self-retry-closes":
                await database.write(ask)
        else:
            cursor = None
        why = await database.write(
            lambda c: agents.end_turn(c, "w1", retry_since=cursor, job=cursor is None)
        )
        got = database.read(lambda c: agents.get(c, "w1"))
        assert got.current_turn_sid is None and got.last_turn_at is not None
        closes = case != "end-turn-with-an-older-self-retry-stays-open"
        assert (why, got.closing) == (
            {
                "end-turn-with-a-self-retry-closes": "retry",
                "end-turn-after-a-job-closes": "job",
            }.get(case),
            closes,
        )
    else:
        assert database.read(lambda c: agents.turn_of(c, "w1", "launch-1")) == "launch-1"
        await database.write(lambda c: agents.set_turn(c, "w1", "t1"))
        assert database.read(lambda c: agents.turn_of(c, "w1", "launch-1")) == "t1"
        assert database.read(lambda c: agents.turn_of(c, "w1", "stranger")) == "stranger"
        assert database.read(lambda c: agents.turn_of(c, "w2", "launch-1")) == "launch-1"
