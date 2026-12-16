"""An open agent's supervisor, run against the scripted stand-in driver (`support.open_driver`)
through a real `run_task` and the local link: the log decides a turn's end, a frame only wakes the
loop, and what the supervisor closes it closes for good.

The timers (`POLL_S`, `IDLE_CLOSE_S`, `START_WAIT_S`) are patched on the module, which the
supervisor reads when it uses them. Every wait is bounded by a couple of seconds, so a patch the
supervisor ignored fails the test in seconds."""

from __future__ import annotations

import asyncio
import dataclasses
import os
import signal

import pytest
from support.open_agent import agent_record, fixture_open_agent  # noqa: F401 -- the fixture
from support.remote import until

from kraft import caps, open_agents, proc_identity, store, supervisor, usage
from kraft.adapters import subprocess as sp
from kraft.remote import local_link


def _row(database, sid="s1"):
    return database.read(lambda c: store.session_status(c, sid, work_item_id="w1"))


async def _log_has(log, text):
    await until(lambda: log.exists() and text in log.read_text())


async def _tick(sup):
    """Make the loop look once, and wait until it has."""
    seen = sup.ticks
    sup.wake.set()
    await until(lambda: sup.ticks > seen)


@pytest.mark.parametrize(
    ("entry", "silent", "ends"),
    [
        ({"frame": "drop"}, False, True),
        ({}, True, True),
        ({"frame": "lie"}, False, False),
    ],
    ids=["frame-dropped", "silent-channel", "frame-without-an-end-in-the-log"],
)
async def test_a_turn_ends_by_its_log_whatever_its_frame_said(
    open_agent, database, monkeypatch, entry, silent, ends
):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    if silent:  # no frame reaches the supervisor, not even `hello`
        monkeypatch.setattr(local_link.current(), "_deliver", lambda *_: None)
    sup = await open_agent([entry])

    if ends:
        assert await asyncio.wait_for(sup.first, 5) == "done"
        assert sup.state == supervisor.IDLE
        assert agent_record(database).current_turn_sid is None
    else:
        await until(lambda: sup.turn is not None and sup.turn.started)
        await asyncio.sleep(0.4)  # the lying `turn_end` frame has long arrived
        assert not sup.first.done() and sup.state == supervisor.TURN


@pytest.mark.parametrize("wake", ["frame", "none"])
async def test_a_frame_wakes_the_loop_early_and_only_the_poll_looks_without_one(
    open_agent, monkeypatch, wake
):
    monkeypatch.setattr(supervisor, "POLL_S", 30)  # nothing but a wake gets the loop to look
    sup = await open_agent([{"sleep": 0.3, **({} if wake == "frame" else {"frame": "drop"})}])

    if wake == "frame":
        assert await asyncio.wait_for(sup.first, 5) == "done"
        return
    await _log_has(sup.turn.log, '"result"')
    await asyncio.sleep(0.8)  # past the 0.5 s a `POLL_S` bound at import would have looked after
    assert not sup.first.done() and sup.state == supervisor.TURN
    sup.wake.set()
    assert await asyncio.wait_for(sup.first, 3) == "done"


async def test_a_stop_that_a_continuing_follows_is_not_the_end_of_the_turn(
    open_agent, monkeypatch, tmp_path
):
    """An ACP rejected tool logs `stop`, then `continuing`: the end is taken only when a `stop`
    is still the last line one look later. The loop is made to look, by hand, between writes."""
    claude = usage.READERS["claude-stream-json"]
    settling = dataclasses.replace(
        claude, turn_end=usage.READERS["acp"].turn_end, turn_end_settles=True
    )
    monkeypatch.setitem(usage.READERS, "claude-stream-json", settling)
    monkeypatch.setattr(supervisor, "POLL_S", 30)
    sup = await open_agent([{"hang": True}])
    await _log_has(sup.turn.log, "session")

    def write(event):
        line = f'{{"kraft_acp":1,"dir":"client","t":0,"event":"{event}"}}\n'
        with open(sup.turn.log, "a") as fh:
            fh.write(line)

    write("stop")
    await _tick(sup)
    assert not sup.first.done()  # a stop alone is not yet the end
    write("continuing")
    await _tick(sup)
    sup.launch.result_path.write_text('{"status": "done"}')
    write("stop")
    await _tick(sup)
    assert not sup.first.done()  # this stop is new: it has to still be last one look later
    await _tick(sup)
    assert await asyncio.wait_for(sup.first, 3) == "done"


@pytest.mark.parametrize(
    ("entry", "status", "closes_by"),
    [
        ({"die": 7}, "failed", "exit"),
        ({"exit": 0}, "done", "exit"),
        ({"lines": [{"type": "assistant"}], "frame": "drop", "exit": 0}, "done", "exit"),
    ],
    ids=["dies-mid-turn", "exits-after-its-turn", "exits-with-its-frame-lost"],
)
async def test_an_agent_that_exits_ends_its_turn_and_is_closed_for_good(
    open_agent, database, monkeypatch, entry, status, closes_by
):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await open_agent([entry])

    assert await asyncio.wait_for(sup.first, 5) == status
    await asyncio.wait_for(sup.closed.wait(), 5)
    assert sup.clean and sup.close_reason == closes_by
    await until(lambda: agent_record(database) is None)  # the one close deletes the record
    assert supervisor.get("w1") is None
    assert not local_link.current().has_control("w1/s1")
    assert not proc_identity.group_alive(sup.launch.pgid, sup.launch.key.pid_start_time)


async def test_a_message_that_cannot_be_sent_fails_the_turn_and_closes_the_agent(
    open_agent, database, monkeypatch
):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await open_agent([{}])
    await asyncio.wait_for(sup.first, 5)
    local_link.current().set_connected(False)  # `send` raises `Closed`

    turn = await open_agent.turn(sup, "t2")

    assert await asyncio.wait_for(turn.done, 5) == "failed"
    await asyncio.wait_for(sup.closed.wait(), 5)
    assert sup.close_reason == "send"
    await until(lambda: agent_record(database) is None)


@pytest.mark.parametrize("idle_for", [0.3, 60], ids=["closes-when-idle-long-enough", "not-before"])
async def test_an_idle_agent_closes_after_the_idle_time(
    open_agent, database, monkeypatch, idle_for
):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    monkeypatch.setattr(supervisor, "IDLE_CLOSE_S", idle_for)
    sup = await open_agent([{}])
    await asyncio.wait_for(sup.first, 5)

    if idle_for == 60:
        await asyncio.sleep(0.6)
        assert sup.state == supervisor.IDLE and agent_record(database) is not None
        return
    await asyncio.wait_for(sup.closed.wait(), 5)
    assert sup.close_reason == "idle" and sup.clean
    await until(
        lambda: agent_record(database) is None
    )  # through `open_agents`: the one close per item
    assert not proc_identity.group_alive(sup.launch.pgid, sup.launch.key.pid_start_time)


async def test_the_idle_watchdog_counts_only_a_running_turn(open_agent, database, monkeypatch):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    monkeypatch.setattr(supervisor, "PROGRESS_S", 0.05)
    sup = await open_agent([{}, {"no_session": True, "sleep": 0.5}, {"hang": True}])
    await asyncio.wait_for(sup.first, 5)

    await asyncio.sleep(1.2)  # idle for longer than the limit below: nothing is written
    quiet = await open_agent.turn(sup, "t2", idle_s=0.9)
    assert await asyncio.wait_for(quiet.done, 5) == "done"  # the turn's own quiet is short

    stuck = await open_agent.turn(sup, "t3", idle_s=0.4)
    assert await asyncio.wait_for(stuck.done, 5) == caps.TIME_CAPPED  # a silent turn is cut
    await asyncio.wait_for(sup.closed.wait(), 5)
    assert sup.close_reason == "watchdog"
    await until(lambda: agent_record(database) is None)


async def test_a_turn_with_no_session_line_fails_and_the_agent_closes(
    open_agent, database, monkeypatch
):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    monkeypatch.setattr(supervisor, "START_WAIT_S", 0.6)
    sup = await open_agent([{"no_session": True, "hang": True}])

    assert await asyncio.wait_for(sup.first, 5) == "failed"
    await asyncio.wait_for(sup.closed.wait(), 5)
    assert sup.close_reason == "start"
    assert "wrote no session line" in sup.launch.log_path.read_text()
    await until(lambda: agent_record(database) is None)


@pytest.mark.parametrize("closing", [False, True], ids=["agent-killed", "close-in-flight"])
async def test_a_server_that_is_stopping_neither_settles_a_turn_nor_deletes_the_record(
    open_agent, database, monkeypatch, closing
):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await open_agent([{"hang": True}])
    await until(lambda: sup.turn.started)
    sp.server_stopping()
    closing_task = None
    if closing:
        closing_task = open_agents.begin_close(database, "w1")  # a door's close, as the stop begins
    else:
        os.killpg(sup.launch.pgid, signal.SIGKILL)  # what `kill_at_stop` does

    await asyncio.wait_for(sup.closed.wait(), 5)
    await supervisor.stop_all()
    if closing_task is not None:
        await asyncio.wait_for(closing_task, 5)  # it ends without deleting the record

    assert sup.left_for_stop
    assert _row(database) == "running"  # the next start settles it as failed
    rec = agent_record(database)
    assert rec is not None and rec.current_turn_sid == "s1"
    assert (rec.closing_at is not None) is closing  # a door's own mark; the supervisor wrote none
