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
import sqlite3
from pathlib import Path

import pytest
from support.open_agent import agent_record, fixture_open_agent  # noqa: F401 -- the fixture
from support.remote import until
from support.sessions import tokens_in

from kraft import caps, control_frames, events, open_agents, proc_identity, store, supervisor, usage
from kraft.acp.spec import LaunchSpec
from kraft.adapters import subprocess as sp
from kraft.adapters.launched import Launched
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


async def test_an_acp_turn_ends_only_at_its_turn_end_event(open_agent, monkeypatch):
    """A rejected tool logs `stop`, then (after the client has settled, seconds later) `continuing`:
    no look at the log can tell that `stop` from the last one, so a `stop` is never the end,
    however many looks it survives. The loop is made to look, by hand, between writes."""
    claude = usage.READERS["claude-stream-json"]
    acp = dataclasses.replace(claude, turn_scan=usage.READERS["acp"].turn_scan)
    monkeypatch.setitem(usage.READERS, "claude-stream-json", acp)
    monkeypatch.setattr(supervisor, "POLL_S", 30)
    sup = await open_agent([{"hang": True}])
    await _log_has(sup.turn.log, "session")

    def write(event):
        line = f'{{"kraft_acp":1,"dir":"client","t":0,"event":"{event}"}}\n'
        with open(sup.turn.log, "a") as fh:
            fh.write(line)

    write("stop")
    for _ in range(3):  # a pause as long as the client's settle: the looks go by, the end does not
        await _tick(sup)
    assert not sup.first.done()
    write("continuing")
    await _tick(sup)
    sup.launch.result_path.write_text('{"status": "done"}')
    write("stop")
    await _tick(sup)
    await _tick(sup)
    assert not sup.first.done()  # a `stop` alone is not the end, new or old
    write("turn_end")
    await _tick(sup)
    assert await asyncio.wait_for(sup.first, 3) == "done"


async def test_the_loop_looks_for_a_turns_end_from_where_it_last_looked(open_agent, monkeypatch):
    seen = []
    claude = usage.READERS["claude-stream-json"]

    def scan(log, offset):
        seen.append(offset)
        return claude.turn_scan(log, offset)

    monkeypatch.setitem(
        usage.READERS, "claude-stream-json", dataclasses.replace(claude, turn_scan=scan)
    )
    monkeypatch.setattr(supervisor, "POLL_S", 30)
    sup = await open_agent([{"hang": True}])
    await _log_has(sup.turn.log, "session")
    await _tick(sup)
    with open(sup.turn.log, "a") as fh:
        fh.write('{"type": "assistant"}\n')
    await _tick(sup)
    await _tick(sup)

    assert seen[0] == sup.turn.offset
    assert sorted(seen) == seen and seen[-1] > seen[0]  # each look starts past the last one's lines
    assert seen[-1] == sup.turn.scanned


async def test_a_wind_down_that_raises_still_settles_the_walk(open_agent, monkeypatch):
    """`run_task` waits on the turn; a supervisor that ends without settling it must fail it."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await open_agent([{"hang": True}])
    await until(lambda: sup.turn.started)

    async def boom(**_kw):
        raise RuntimeError("the sandbox would not close")

    monkeypatch.setattr(sup.launch, "teardown", boom)
    sup.request_close("test")

    assert await asyncio.wait_for(sup.first, 5) == "failed"
    await asyncio.wait_for(sup.closed.wait(), 5)


async def test_closed_is_set_last_even_when_the_agent_will_not_leave(open_agent, monkeypatch):
    """The wait for the last member gives up: whoever sees `closed` finds the supervisor already
    out of the registry, however many times it is set."""
    seen = []

    async def never_gone(*_a, **_kw):
        return True

    monkeypatch.setattr(open_agents, "_members_left", never_gone)
    monkeypatch.setattr(open_agents, "GONE_WAIT_S", 0.2)
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await open_agent([{"hang": True}])
    await until(lambda: sup.turn.started)
    real_set = sup.closed.set
    monkeypatch.setattr(
        sup.closed, "set", lambda: (seen.append((supervisor.get("w1"), sup.state)), real_set())
    )

    sup.request_close("test")
    await asyncio.wait_for(sup.closed.wait(), 5)

    assert seen == [(None, supervisor.CLOSED)] and not sup.clean


async def test_a_turn_reads_the_clock_when_it_begins(monkeypatch):
    monkeypatch.setattr(caps, "monotonic", lambda: 1234.5)

    assert supervisor.Turn("s1", Path("log"), 0, None, None).active_at == 1234.5


async def test_a_supervisor_cancelled_while_the_server_runs_fails_the_walk_instead(
    open_agent, monkeypatch
):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await open_agent([{"hang": True}])
    await until(lambda: sup.turn.started)

    sup.task.cancel()

    assert await asyncio.wait_for(sup.first, 5) == "failed"  # no CancelledError it never got


async def test_the_closer_waits_for_the_whole_of_one_wind_down(open_agent, monkeypatch):
    """Its patience is the wind-down's own bounds, read when it is asked: a closer that gave up
    sooner would kill by key under a teardown that is still going."""
    sup = await open_agent([{}])
    patience = supervisor.soft_close_s(sup)
    launch = sup.launch

    assert patience > supervisor.CLOSE_FRAME_S + open_agents.GONE_WAIT_S + launch.group_kill_grace
    monkeypatch.setattr(open_agents, "GONE_WAIT_S", open_agents.GONE_WAIT_S + 7)
    monkeypatch.setattr(supervisor, "CLOSE_FRAME_S", supervisor.CLOSE_FRAME_S + 3)
    monkeypatch.setattr(launch, "group_kill_grace", launch.group_kill_grace + 5)
    assert supervisor.soft_close_s(sup) == patience + 15


@pytest.mark.parametrize("by", ["error", "cancel", "start"])
async def test_a_launch_that_fails_before_its_supervisor_starts_leaves_nothing(
    open_agent, database, monkeypatch, by
):
    """The record's write is the window between a launched driver and its supervisor: a refused
    write (a second open launch) and a cancel that lands on it must tear the launch down, and
    drop a record of its own that the write left, but never another launch's."""
    launches, tasks = [], []
    real_teardown = Launched.teardown

    async def teardown(self, **kw):
        launches.append(self)
        return await real_teardown(self, **kw)

    monkeypatch.setattr(Launched, "teardown", teardown)
    real_open = sp._open_the_agent

    async def opened(*a, **kw):
        tasks.append(asyncio.current_task())
        return await real_open(*a, **kw)

    monkeypatch.setattr(sp, "_open_the_agent", opened)
    other = store.agents.AgentRecord(
        work_item_id="w1",
        thread=1,
        job_ref="r",
        launch_session_id="other",
        launch_key="{}",
        policy_hash="h",
        harness="fake",
        sandbox=None,
        egress=False,
        current_turn_sid=None,
    )
    if by == "error":
        await database.write(lambda c: store.agents.create(c, other))
    elif by == "start":

        def start(self):
            raise RuntimeError("no loop for the supervisor")

        monkeypatch.setattr(supervisor.Supervisor, "start", start)
    else:
        real_create = store.agents.create

        def create(c, rec):
            real_create(c, rec)  # the write goes through, then the cancel lands on its waiter
            tasks[0].cancel()

        monkeypatch.setattr(store.agents, "create", create)

    raised = {"error": sqlite3.IntegrityError, "cancel": asyncio.CancelledError}
    with pytest.raises(raised.get(by, RuntimeError)):
        await open_agent([{"hang": True}])

    (launch,) = launches
    assert not proc_identity.group_alive(launch.pgid, launch.key.pid_start_time)
    assert not local_link.current().has_control("w1/s1")
    rec = agent_record(database)
    assert (rec.launch_session_id if rec else None) == ("other" if by == "error" else None)
    assert supervisor.get("w1") is None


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


@pytest.mark.parametrize(
    ("worker_gone", "prompt", "why"),
    [
        (True, "next", "could not be sent"),
        (False, "x" * control_frames.LINE_LIMIT, "was not accepted (too large)"),
    ],
    ids=["the-worker-is-gone", "a-frame-over-the-line-limit"],
)
async def test_a_message_that_cannot_be_sent_fails_the_turn_and_closes_the_agent(
    open_agent, database, monkeypatch, worker_gone, prompt, why
):
    """A frame the control channel cannot encode is refused by the worker's `Control.send`, so
    the supervisor sees a refusal, not an error: the turn row settles as failed."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await open_agent([{}])
    await asyncio.wait_for(sup.first, 5)
    if worker_gone:
        local_link.current().set_connected(False)  # `send` raises `Closed`

    turn = await open_agent.turn(sup, "t2", prompt)

    assert await asyncio.wait_for(turn.done, 5) == "failed"
    await asyncio.wait_for(sup.closed.wait(), 5)
    assert sup.close_reason == "send"
    assert why in turn.log.read_text()
    assert _row(database, "t2") == "failed"
    await until(lambda: agent_record(database) is None)


@pytest.mark.parametrize(
    "idle_for",
    [0.3, 60, "a-delivery-won"],
    ids=["closes-when-idle-long-enough", "not-before", "a-delivery-won"],
)
async def test_an_idle_agent_closes_after_the_idle_time(
    open_agent, database, monkeypatch, idle_for
):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    monkeypatch.setattr(
        supervisor, "IDLE_CLOSE_S", 0.3 if idle_for == "a-delivery-won" else idle_for
    )
    sup = await open_agent([{}])
    await asyncio.wait_for(sup.first, 5)

    if idle_for == "a-delivery-won":
        # A delivery committed a turn the loop has not been told of: the record decides.
        await database.write(lambda c: store.agents.set_turn(c, "w1", "committed"))
        sup.idle_since -= 10  # long past the limit, so only the record can hold the close off
        seen = sup.ticks
        await until(lambda: sup.ticks >= seen + 2)
        assert sup.state == supervisor.IDLE and agent_record(database).closing_at is None
        return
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
    now = [1000.0]
    monkeypatch.setattr(caps, "monotonic", lambda: now[0])
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    monkeypatch.setattr(supervisor, "PROGRESS_S", 0.05)
    sup = await open_agent([{}, {"no_session": True, "sleep": 0.3}, {"hang": True}])
    await asyncio.wait_for(sup.first, 5)

    now[0] += 100  # idle for far longer than the limit below: nothing is written
    quiet = await open_agent.turn(sup, "t2", idle_s=0.9)
    assert await asyncio.wait_for(quiet.done, 5) == "done"  # the clock began with the turn

    stuck = await open_agent.turn(sup, "t3", idle_s=0.4)
    await until(lambda: stuck.last_size > 0)  # the turn's session line has been seen
    now[0] += 1.0  # then it goes quiet for longer than its limit
    assert await asyncio.wait_for(stuck.done, 5) == caps.TIME_CAPPED  # a silent turn is cut
    await asyncio.wait_for(sup.closed.wait(), 5)
    assert sup.close_reason == "watchdog"
    await until(lambda: agent_record(database) is None)


async def test_a_close_during_turn_end_still_settles_a_finished_turn_as_finished(open_agent):
    """The scan cursor is already past the turn's end line once the loop has found it; a close
    landing while `_end_turn` still runs settles the turn from there, and must still see in the
    log that it ended, not wipe its result."""
    sup = await open_agent([{}])
    assert await asyncio.wait_for(sup.first, 5) == "done"
    log = sup.launch.log_path
    turn = supervisor.Turn("s1", log, 0, None, None, scanned=log.stat().st_size)

    await sup._settle(turn)

    assert await asyncio.wait_for(turn.done, 5) == "done"
    assert "done" in sup.launch.result_path.read_text()


async def test_a_turn_that_logs_its_end_but_writes_no_result_does_not_settle_on_the_last_one(
    open_agent,
):
    """The result file is shared by every turn of the agent: a turn begins with it empty."""
    sup = await open_agent([{}, {"no_result": True}])
    assert await asyncio.wait_for(sup.first, 5) == "done"
    assert "done" in sup.launch.result_path.read_text()  # turn 1 left its result behind

    turn = await open_agent.turn(sup, "t2")

    assert await asyncio.wait_for(turn.done, 5) == "failed"


@pytest.mark.parametrize(
    ("protocol", "later", "waited"),
    [
        (None, False, "0.3"),
        ("acp", False, "1.2"),
        ("acp", True, "0.3"),
        ("claude-stream-json", False, "0.3"),
    ],
    ids=["a-first-turn", "an-acp-first-turn", "an-acp-later-turn", "a-claude-driver-first-turn"],
)
async def test_a_turn_with_no_session_line_fails_and_the_agent_closes(
    open_agent, database, monkeypatch, protocol, later, waited
):
    """Turn 1 of an ACP launch writes its session line after the handshake, so it is given one
    handshake request's timeout on top of `START_WAIT_S`; no other turn is. The stand-in driver
    runs under no spec: the launch's is set as the supervisor starts, before turn 1 begins."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    monkeypatch.setattr(supervisor, "START_WAIT_S", 0.3)
    if protocol is not None:
        start = supervisor.Supervisor.start

        def with_spec(self):
            self.launch.agent = LaunchSpec(
                protocol=protocol,
                agent_argv=[],
                cwd="/",
                prompt="",
                context="",
                result_path="/r",
                handshake_timeout_s=0.9,
            )
            start(self)

        monkeypatch.setattr(supervisor.Supervisor, "start", with_spec)
    lost = {"no_session": True, "hang": True}
    sup = await open_agent([{}, lost] if later else [lost])
    if later:
        assert await asyncio.wait_for(sup.first, 5) == "done"
        turn = await open_agent.turn(sup, "t2")
        assert await asyncio.wait_for(turn.done, 5) == "failed"
    else:
        turn = sup.turn
        assert await asyncio.wait_for(sup.first, 5) == "failed"
    await asyncio.wait_for(sup.closed.wait(), 5)
    assert sup.close_reason == "start"
    assert f"wrote no session line in {waited} s" in turn.log.read_text()
    await until(lambda: agent_record(database) is None)


@pytest.mark.parametrize(
    "door",
    ["", "racing", "after"],
    ids=["agent-killed", "close-in-flight", "close-after-the-supervisor-left"],
)
async def test_a_server_that_is_stopping_neither_settles_a_turn_nor_deletes_the_record(
    open_agent, database, monkeypatch, door
):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await open_agent([{"hang": True}])
    await until(lambda: sup.turn.started)
    sp.server_stopping()
    closing, closing_task = bool(door), None
    if door == "racing":
        closing_task = open_agents.begin_close(database, "w1")  # a door's close, as the stop begins
    elif door == "after":
        await asyncio.wait_for(sup.closed.wait(), 5)  # left for the stop, out of the registry
        closing_task = open_agents.begin_close(database, "w1")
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


@pytest.mark.parametrize(
    ("entry", "idle_s", "poke", "reason"),
    [
        ({}, 0.2, None, "idle"),
        ({"exit": 0}, 60, None, "exit"),
        # Reasons the loop reaches only through a turn's caps, a left job or the agent's own
        # frame: the supervisor is told the reason it would have found, and the divider follows.
        ({}, 60, "gone", "exit"),
        ({}, 60, "job", "job"),
        ({}, 60, "watchdog", "watchdog"),
    ],
    ids=["idle", "exit", "gone", "job", "watchdog"],
)
async def test_a_close_the_agents_own_life_caused_is_noted_for_the_chat(
    open_agent, database, monkeypatch, entry, idle_s, poke, reason
):
    """The chat draws its divider from the event, written once, before the wind-down."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    monkeypatch.setattr(supervisor, "IDLE_CLOSE_S", idle_s)
    sup = await open_agent([entry])
    if poke == "gone":
        sup.gone_why = "bye"
    elif poke is not None:
        sup.close_reason = poke
    if poke is not None:
        sup.wake.set()
    await asyncio.wait_for(sup.closed.wait(), 5)

    noted = database.read(lambda c: events.read_after(c, 0, "w1"))
    assert [e["payload"] for e in noted if e["type"] == "open_agent_closed"] == [{"reason": reason}]


async def test_cancel_turn_sends_one_frame_and_leaves_the_agent_open_with_the_turns_usage(
    open_agent, database
):
    """A Stop on an open ACP agent: one `cancel` frame, no signal to the group, the turn settles
    `paused` with the usage of its own log (not turn 1's), and the next message has an agent."""
    sup = await open_agent([{}, {"hang": True, "on_cancel": "end", "usage": 7}])
    assert await asyncio.wait_for(sup.first, 5) == "done"
    turn = await open_agent.turn(sup, "t2")
    await _log_has(turn.log, "init")  # the stand-in writes to turn 2's log from here
    await database.write(lambda c: store.stop_escalation_session(c, "w1", "t2", by_person=True))

    assert await asyncio.wait_for(sup.cancel_turn(), 10) is True

    assert await asyncio.wait_for(turn.done, 5) == "paused"
    assert _row(database, "t2") == "paused" and tokens_in(database, "t2") == 7
    assert sup.state == supervisor.IDLE and await sup.launch.alive()
    assert turn.log.read_text().count('"subtype": "control_seen"') == 1
    assert sup.close_reason is None


async def test_cancel_turn_closes_the_agent_when_the_turn_does_not_end(open_agent, monkeypatch):
    monkeypatch.setattr(supervisor, "CANCEL_WAIT_S", 0.1)
    monkeypatch.setattr(supervisor, "CANCEL_SLACK_S", 0.1)
    sup = await open_agent([{"hang": True}])  # the stand-in ignores a `cancel` frame
    await _log_has(sup.launch.log_path, "init")

    assert await asyncio.wait_for(sup.cancel_turn(), 5) is False

    assert sup.close_reason == "cancel_timeout"
    await asyncio.wait_for(sup.closed.wait(), 10)


async def test_a_close_in_a_later_turn_tears_down_with_that_turns_log(
    open_agent, database, monkeypatch
):
    """The launch's own log is turn 1's. `finish_turn` records a paused turn's usage again from
    its own log, so the argument is seen at the call and not in the row."""
    seen = []
    teardown = Launched.teardown

    async def spy(self, **kw):
        seen.append(kw.get("turn_log"))
        return await teardown(self, **kw)

    monkeypatch.setattr(Launched, "teardown", spy)
    sup = await open_agent([{}, {"hang": True}])
    assert await asyncio.wait_for(sup.first, 5) == "done"
    turn = await open_agent.turn(sup, "t2")
    await _log_has(turn.log, "init")

    sup.request_close("test")

    await asyncio.wait_for(sup.closed.wait(), 10)
    assert seen == [turn.log]
