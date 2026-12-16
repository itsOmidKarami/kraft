"""Closing an item's open agent: one task per item, the record deleted once it is gone."""

from __future__ import annotations

import asyncio
import logging
import sys

import pytest
from support.fake_backend import Remote
from support.open_agent import agent_record, fixture_open_agent  # noqa: F401 -- the fixture
from support.reattach import _child
from support.store_fixtures import mk_item

from kraft import events, open_agents, proc_identity, store, supervisor
from kraft.store.agents import AgentRecord
from kraft.worker import backends


class _Closer:
    def __init__(self, *, fail=False, hang=False, left_for_stop=False):
        self.calls, self.fail, self.hang, self.left = [], fail, hang, left_for_stop

    async def close(self, rec):
        self.calls.append(rec.work_item_id)
        if self.hang:
            await asyncio.sleep(30)
        if self.fail:
            raise RuntimeError("docker went away")
        if self.left:
            raise open_agents.AgentLeftForStop("the server is stopping")


def _rec(**kw):
    base = {
        "work_item_id": "w1",
        "thread": 1,
        "job_ref": "j",
        "launch_session_id": "launch-1",
        "launch_key": {"qualified": "w1:launch-1", "pgid": None, "pid_start_time": None},
        "policy_hash": "h",
        "harness": "claude",
    }
    return AgentRecord(**{**base, **kw})


@pytest.fixture
def closer():
    c = _Closer()
    open_agents.install(c)
    yield c
    open_agents.install(None)


async def _open(database, **kw):
    await mk_item(database)
    await database.write(lambda c: store.agents.create(c, _rec(**kw)))


@pytest.mark.parametrize("left_for_stop", [True, False], ids=["left-for-stop", "docker-failed"])
async def test_only_a_close_that_failed_is_logged_with_a_traceback(database, caplog, left_for_stop):
    open_agents.install(_Closer(left_for_stop=left_for_stop, fail=not left_for_stop))
    await _open(database)

    with caplog.at_level(logging.DEBUG, logger="kraft.open_agents"):
        with pytest.raises(open_agents.AgentCloseTimeout):
            await open_agents.close(database, "w1", timeout=5)

    assert any(r.exc_info for r in caplog.records) is not left_for_stop
    open_agents.install(None)


@pytest.mark.parametrize(
    "case",
    [
        "idle-closes",
        "idle-only-skips-a-turn",
        "idle-only-loses-to-a-delivery",
        "idle-only-closes-a-closing-record-mid-turn",
        "timeout",
        "shared-task",
        "failing-closer",
        "failing-closer-is-not-restarted-by-every-tick",
    ],
)
async def test_close_runs_one_task_and_keeps_a_record_it_could_not_close(
    database, closer, case, monkeypatch
):
    mid_turn = case in ("idle-only-skips-a-turn", "idle-only-closes-a-closing-record-mid-turn")
    await _open(database, current_turn_sid="t1" if mid_turn else None)
    if case == "idle-only-closes-a-closing-record-mid-turn":
        # A close that failed after a pause left this: the sandbox may be alive.
        await database.write(lambda c: store.agents.mark_closing(c, "w1"))
        assert await open_agents.close(database, "w1", idle_only=True, timeout=5) is True
        assert closer.calls == ["w1"] and agent_record(database) is None
    elif case == "failing-closer-is-not-restarted-by-every-tick":
        closer.fail = True
        await open_agents.begin_close(database, "w1")
        failed = open_agents.leaving_task(database, "w1")
        assert failed is not None and failed.done()  # still leaving: a start must wait
        assert open_agents.leaving_task(database, "w1") is failed
        assert closer.calls == ["w1"]  # no second close from the ticks
        open_agents._failed.clear()
        retry = open_agents.leaving_task(database, "w1")
        await retry
        assert closer.calls == ["w1", "w1"]  # once the back-off has passed, it tries again
    elif case == "idle-closes":
        assert await open_agents.close(database, "w1", timeout=5) is True
        assert closer.calls == ["w1"]
        assert agent_record(database) is None
    elif case == "idle-only-skips-a-turn":
        assert await open_agents.close(database, "w1", idle_only=True, timeout=5) is False
        assert closer.calls == [] and agent_record(database).closing_at is None
    elif case == "idle-only-loses-to-a-delivery":
        # The door read the agent idle, and a delivery committed a turn before its write.
        stale = database.read(lambda c: store.agents.get(c, "w1"))
        await database.write(lambda c: store.agents.set_turn(c, "w1", "t1"))
        reads = iter([stale])
        real_read = database.read
        monkeypatch.setattr(database, "read", lambda fn: next(reads, None) or real_read(fn))
        assert await open_agents.close(database, "w1", idle_only=True, timeout=5) is False
        assert closer.calls == [] and agent_record(database).closing_at is None
    elif case == "timeout":
        closer.hang = True
        with pytest.raises(open_agents.AgentCloseTimeout, match="Couldn't stop"):
            await open_agents.close(database, "w1", timeout=0.1)
        assert agent_record(database).closing
        open_agents.closing_task("w1").cancel()
    elif case == "shared-task":
        closer.hang = True
        first = asyncio.ensure_future(open_agents.close(database, "w1", timeout=5))
        await asyncio.sleep(0.05)
        second = asyncio.ensure_future(open_agents.close(database, "w1", timeout=0.1))
        with pytest.raises(open_agents.AgentCloseTimeout):
            await second
        assert closer.calls == ["w1"]
        task = open_agents.closing_task("w1")
        assert task is not None and not first.done()
        task.cancel()
        first.cancel()
    else:
        closer.fail = True
        task = open_agents.begin_close(database, "w1")
        await task  # never raises: `deps.hold` re-raises what a task raises
        assert task.exception() is None and agent_record(database).closing
        with pytest.raises(open_agents.AgentCloseTimeout):
            await open_agents.close(database, "w1", timeout=5)


async def test_no_record_closes_nothing(database, closer):
    await mk_item(database)
    assert await open_agents.close(database, "w1", timeout=1) is False
    assert open_agents.begin_close(database, "w1") is None
    assert closer.calls == []


@pytest.mark.skipif(sys.platform == "win32", reason="process groups")
async def test_key_closer_kills_the_group_closes_the_sandbox_and_waits_for_it(
    database, run_dirs, tmp_path, monkeypatch
):
    """The record alone is enough: a group kill by its key, the backend's close,
    and the poll until the backend says the sandbox is empty."""
    fake = Remote(tmp_path)
    monkeypatch.setitem(backends._BACKENDS, fake.kind, fake)
    with _child([sys.executable, "-c", "import time; time.sleep(60)"]) as (proc, start):
        key = {"qualified": "w1:launch-1", "pgid": proc.pid, "pid_start_time": start}
        await _open(database, launch_key=key, sandbox="remote", egress=False)
        fake.session_alive = True

        async def _empty():
            await asyncio.sleep(0.3)
            fake.session_alive = False

        emptier = asyncio.ensure_future(_empty())
        open_agents.install(open_agents.KeyCloser(database, run_dirs))
        try:
            assert await open_agents.close(database, "w1", timeout=5) is True
        finally:
            open_agents.install(None)
        await emptier
        assert not proc_identity.group_alive(proc.pid)
    assert fake.closed == ["launch-1"] and agent_record(database) is None


@pytest.mark.parametrize("backend_raises", [True, False], ids=["cannot-tell", "gone"])
async def test_a_sandbox_that_cannot_be_asked_counts_as_alive(
    database, run_dirs, tmp_path, monkeypatch, backend_raises
):
    """Fail closed: a backend whose `alive` raises leaves the close timing out, not done."""
    fake = Remote(tmp_path)

    async def alive(key):
        raise OSError("docker socket gone")

    if backend_raises:
        fake.alive = alive
    monkeypatch.setitem(backends._BACKENDS, fake.kind, fake)
    await _open(database, sandbox="remote")
    open_agents.install(open_agents.KeyCloser(database, run_dirs, wait_s=0.3))
    try:
        if backend_raises:
            with pytest.raises(open_agents.AgentCloseTimeout):
                await open_agents.close(database, "w1", timeout=5)
            assert agent_record(database).closing
        else:
            assert await open_agents.close(database, "w1", timeout=5) is True
    finally:
        open_agents.install(None)


async def test_a_settle_that_raises_still_drops_the_record_and_fails_the_turn(
    database, run_dirs, monkeypatch
):
    """At startup a turn whose settling raises is failed on its own, never left `running` for
    `reattach` to adopt, and the record still goes."""
    await _open(database, current_turn_sid="t1")
    await database.write(
        lambda c: store.create_session(
            c,
            id="t1",
            work_item_id="w1",
            node_id="implementation",
            hook_point="escalation",
            log_path="/l",
            result_path="/r",
        )
    )
    await database.write(lambda c: store.session_running(c, "t1", 4242, 0.0, work_item_id="w1"))

    async def boom(*_a, **_k):
        raise RuntimeError("log unreadable")

    monkeypatch.setattr(open_agents, "_settle_turn", boom)
    assert await open_agents.kill_all_at_startup(database, run_dirs) == ["w1"]
    assert agent_record(database) is None
    assert database.read(lambda c: store.session_status(c, "t1", work_item_id="w1")) == "failed"


@pytest.mark.parametrize("how", ["supervisor", "slow-supervisor", "no-supervisor", "members-left"])
async def test_the_supervisors_closer_asks_it_first_and_kills_by_key_when_it_cannot(
    open_agent, database, monkeypatch, how
):
    monkeypatch.setattr(supervisor, "soft_close_s", lambda _sup: 0.3)
    killed_by_key = []
    real_kill = open_agents.kill_by_key

    async def kill(rec, **kw):
        killed_by_key.append(rec.work_item_id)
        return await real_kill(rec, **kw)

    monkeypatch.setattr(open_agents, "kill_by_key", kill)
    sup = await open_agent([{}])
    await asyncio.wait_for(sup.first, 5)
    launch = sup.launch
    if how == "slow-supervisor":  # it neither asks the agent to go nor tears it down in time

        async def slow(**_kw):
            await asyncio.sleep(30)

        async def silent():
            return None

        monkeypatch.setattr(launch, "teardown", slow)
        monkeypatch.setattr(sup, "_ask_to_leave", silent)
    if how == "no-supervisor":
        supervisor._registry.pop("w1")
    if how == "members-left":  # the supervisor says clean, the closer's own look finds a member
        looks = []
        real_left = open_agents._members_left

        async def left(rec, *, killed):
            looks.append(1)
            return True if len(looks) == 2 else await real_left(rec, killed=killed)

        monkeypatch.setattr(open_agents, "_members_left", left)

    assert await open_agents.close(database, "w1", timeout=10) is True

    assert agent_record(database) is None
    assert not proc_identity.group_alive(launch.pgid, launch.key.pid_start_time)
    assert bool(killed_by_key) is (how != "supervisor")


@pytest.mark.parametrize("mid_turn", [True, False], ids=["mid-turn", "idle"])
async def test_a_turn_settled_at_startup_says_kraft_restarted_in_the_chat(
    database, run_dirs, mid_turn
):
    """Every open agent, idle or mid-turn, gets the divider once, in the write that deletes it."""
    await _open(database, current_turn_sid="t1" if mid_turn else None)
    if mid_turn:
        await database.write(
            lambda c: store.create_session(
                c,
                id="t1",
                work_item_id="w1",
                node_id="implementation",
                hook_point="escalation",
                log_path="/l",
                result_path="/r",
            )
        )
        await database.write(lambda c: store.session_running(c, "t1", 4242, 0.0, work_item_id="w1"))

    await open_agents.kill_all_at_startup(database, run_dirs)

    noted = database.read(lambda c: events.read_after(c, 0, "w1"))
    assert [e["payload"] for e in noted if e["type"] == "open_agent_closed"] == [
        {"reason": "restart"}
    ]
    assert agent_record(database) is None
