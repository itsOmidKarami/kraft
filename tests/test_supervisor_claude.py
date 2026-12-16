"""A Claude open agent's supervisor over Kraft's real driver (`kraft.acp.claude_driver`) and the
stand-in stream agent: the driver and the supervisor agree on a turn's end (the first `result` in
the log), on an idle close, and on what a violation does."""

from __future__ import annotations

import asyncio
import json
import os
import signal

import pytest
from support.acp import client_argv
from support.acp import spec as spec_file
from support.claude_stream import agent_argv, lines
from support.open_agent import agent_record, fixture_open_agent  # noqa: F401 -- the fixture
from support.remote import until

from kraft import item_paths, proc_identity, supervisor

ASSISTANT = {"type": "assistant", "message": {"content": []}}


@pytest.fixture(name="start")
def fixture_start(open_agent, run_dirs, tmp_path, monkeypatch):
    """`await start(script)`: an open agent whose driver is the real Claude driver."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)

    async def go(turns, *, sid="s1"):
        files = item_paths.session_files(run_dirs, "w1", sid)
        files.folder.mkdir(parents=True, exist_ok=True)
        path = spec_file(
            tmp_path,
            at=files.instruction.with_name("claude-launch.json"),
            protocol="claude-stream-json",
            agent_argv=agent_argv({"turns": turns, "write_result": True}),
            open=True,
            result_path=str(files.result),
            cancel_wait_s=0.5,
            grace_s=2.0,
        )
        return await open_agent([], sid=sid, cmd=client_argv(path), driver=True, driver_spec=path)

    return go


async def test_two_turns_each_end_at_their_own_result_line(start, open_agent, database):
    sup = await start([{"lines": [ASSISTANT]}, {}])
    assert await asyncio.wait_for(sup.first, 20) == "done"
    assert sup.state == supervisor.IDLE
    turn = await open_agent.turn(sup, "t2", "again")
    assert await asyncio.wait_for(turn.done, 20) == "done"
    for sid in ("s1", "t2"):
        log = item_paths.session_files(open_agent.run_dirs, "w1", sid).log
        objs = lines(log)
        assert objs[0]["subtype"] == "init" and sum(o["type"] == "result" for o in objs) == 1
        assert objs[-1]["type"] == "result"
    assert agent_record(database).current_turn_sid is None


async def test_an_idle_claude_agent_closes_for_good(start, database, monkeypatch):
    monkeypatch.setattr(supervisor, "IDLE_CLOSE_S", 0.3)
    sup = await start([{}])
    await asyncio.wait_for(sup.first, 20)
    await asyncio.wait_for(sup.closed.wait(), 20)
    assert sup.close_reason == "idle" and sup.clean
    await until(lambda: agent_record(database) is None)
    assert not proc_identity.group_alive(sup.launch.pgid, sup.launch.key.pid_start_time)


async def test_output_nobody_asked_for_closes_the_agent_and_says_why(start, open_agent, database):
    sup = await start([{}, {"after": [ASSISTANT]}])
    await asyncio.wait_for(sup.first, 20)
    turn = await open_agent.turn(sup, "t2", "again")
    await asyncio.wait_for(turn.done, 20)
    await asyncio.wait_for(sup.closed.wait(), 20)
    assert sup.gone_why == "violation" and sup.clean
    log = item_paths.session_files(open_agent.run_dirs, "w1", "t2").log
    assert "kraft: failed:" in log.read_text()
    await until(lambda: agent_record(database) is None)


async def test_a_driver_killed_mid_turn_fails_the_turn_and_closes(start, database):
    sup = await start([{"hang": True}])
    await until(lambda: sup.turn is not None and sup.turn.started)
    os.kill(sup.launch.proc.pid, signal.SIGKILL)
    assert await asyncio.wait_for(sup.first, 20) == "failed"
    await asyncio.wait_for(sup.closed.wait(), 20)
    assert supervisor.get("w1") is None
    assert json.loads(sup.launch.result_path.read_text() or "{}").get("status") != "done"
