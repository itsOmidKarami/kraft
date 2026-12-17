"""A message delivered to an idle open agent (`delivery.deliver`), against the scripted stand-in
driver: one write decides it, a message the agent cannot take keeps its record, and an idle agent
holds no slot.

The agent is a real supervised process (`support.open_agent`) on a stopped item with a chain, so
the pre-turn check has a policy to run under. A race is injected between the delivery's look and
its write by wrapping `escalate.begin_turn`, which runs between them."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from support.escalate import _acp_agent, fixture_escalation_profile  # noqa: F401 -- autouse
from support.open_agent import agent_record, fixture_open_agent  # noqa: F401 -- the fixture
from support.remote import until

from kraft import delivery, escalate, events, executor, ids, store, supervisor
from kraft.api.routes import lifecycle
from kraft.store import chat
from kraft.vocab import EscalationEvent

LAUNCH = executor.LaunchContext(repo_entry=None, skills_dir=None)


async def _idle_agent(open_agent, database, script):
    """An open agent whose first turn is over: idle, on a stopped item, under its own rules."""
    await open_agent.stuck()
    row = database.read(lambda c: c.execute("SELECT * FROM work_items").fetchone())
    sup = await open_agent(script, policy_hash=escalate.policy_hash(database, row, LAUNCH))
    assert await asyncio.wait_for(sup.first, 5) == "done"
    return sup


async def _message(database, text="hi") -> int:
    return await database.write(lambda c: chat.create(c, "w1", thread=1, text=text, sender="human"))


def _deliver(database, run_dirs, mid, message="hi"):
    return delivery.deliver(
        database,
        run_dirs,
        work_item_id="w1",
        message=message,
        launch=LAUNCH,
        message_id=mid,
        cursor=database.read(lambda c: events.last_seq(c, "w1")),
    )


def _turns(database):
    return database.read(
        lambda c: c.execute(
            "SELECT id, status, pid FROM worker_sessions WHERE hook_point = 'escalation'"
        ).fetchall()
    )


def _recorded(database):
    return [
        e
        for e in database.read(lambda c: events.read_after(c, 0, "w1"))
        if e["type"] == EscalationEvent.ESCALATION_MESSAGE
    ]


@pytest.mark.parametrize(
    "description", [None, "d" * (2 << 20)], ids=["a-short-item", "a-description-over-the-frame"]
)
async def test_a_message_is_delivered_as_a_turn_of_its_own_in_one_write(
    open_agent, database, run_dirs, monkeypatch, description
):
    """A description longer than a whole control frame is cut in the delivered prompt
    (`turn_prompt(bound=True)`), so the turn is still sent and runs."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await _idle_agent(open_agent, database, [{}, {"sleep": 0.4}])
    if description is not None:
        await database.write(
            lambda c: c.execute("UPDATE work_items SET description = ?", (description,))
        )
    mid = await _message(database)

    turn = asyncio.ensure_future(_deliver(database, run_dirs, mid))
    await until(lambda: bool(_turns(database)))

    # Running, on the driver's own pid, named by the agent's record, and the message consumed.
    [row] = _turns(database)
    assert (row["status"], row["pid"]) == ("running", sup.launch.proc.pid)
    assert agent_record(database).current_turn_sid == row["id"]
    assert database.read(lambda c: chat.waiting(c, "w1")) is None
    assert escalate.escalation_running(database, "w1") == row["id"]
    assert sup.link._held == {ids.session_ref("w1", row["id"])}
    [event] = _recorded(database)
    assert (event["payload"]["session_id"], event["payload"]["message"]) == (row["id"], "hi")

    outcome = await asyncio.wait_for(turn, 5)

    assert (outcome.kind, outcome.status) == (delivery.DELIVERED, "done")
    assert _turns(database)[0]["status"] == "done"
    rec = agent_record(database)
    assert (rec.current_turn_sid, rec.closing, rec.last_turn_at is not None) == (None, False, True)
    # An idle agent holds no slot, and its control is still known to the link.
    assert sup.link._held == set()
    assert sup.link.has_control(sup.ref)


async def test_a_second_message_is_delivered_once_the_first_turn_ended(
    open_agent, database, run_dirs, monkeypatch
):
    """A message that comes while a turn is live is turned away; one that comes after it is
    delivered: the end of a turn is one write (the agent is idle and is not closing in it)."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await _idle_agent(open_agent, database, [{}, {"sleep": 0.4}, {}])
    first, second = await _message(database), await _message(database, "again")
    turn = asyncio.ensure_future(_deliver(database, run_dirs, first))
    await until(lambda: bool(_turns(database)))

    during = await _deliver(database, run_dirs, second, "again")
    await turn
    after = await _deliver(database, run_dirs, second, "again")

    assert (during.kind, during.why) == (delivery.DECLINED, delivery.TURN_LIVE)
    assert after.kind == delivery.DELIVERED
    assert [r["status"] for r in _turns(database)] == ["done", "done"]
    assert sup.state == supervisor.IDLE


@pytest.mark.parametrize(
    ("race", "why"),
    [
        pytest.param("closing", delivery.CLOSING, id="closing"),
        pytest.param("a-turn", delivery.TURN_LIVE, id="a-turn"),
        pytest.param("a-takeover", delivery.TAKEN_OVER, id="a-takeover"),
    ],
)
async def test_a_message_the_agent_cannot_take_is_declined_and_keeps_its_record(
    open_agent, database, run_dirs, monkeypatch, race, why
):
    """Each guard is the write's own: the race lands after the delivery's look and before its
    write, so only the transaction can see it. Nothing is written, and the message stays
    `waiting` for whoever owns it to resubmit or return."""
    sup = await _idle_agent(open_agent, database, [{}, {}])
    mid = await _message(database)
    begin = escalate.begin_turn

    async def raced(*a, **k):
        begun = await begin(*a, **k)
        if race == "closing":
            await database.write(lambda c: store.agents.mark_closing(c, "w1"))
        elif race == "a-turn":
            await database.write(lambda c: store.agents.set_turn(c, "w1", "other"))
        else:
            await database.write(
                lambda c: c.execute(
                    "UPDATE work_items SET takeover_pid = 999999, takeover_agent_starting = 1"
                )
            )
        return begun

    monkeypatch.setattr(escalate, "begin_turn", raced)

    outcome = await _deliver(database, run_dirs, mid)

    assert (outcome.kind, outcome.why) == (delivery.DECLINED, why)
    assert database.read(lambda c: chat.waiting(c, "w1"))["id"] == mid
    assert _turns(database) == [] and _recorded(database) == []
    assert agent_record(database).current_turn_sid == ("other" if race == "a-turn" else None)
    assert sup.link._held == set()  # the turn's slot went back


async def test_a_message_the_pre_turn_check_refuses_is_kept_refused_and_starts_nothing(
    open_agent, database, run_dirs
):
    await _idle_agent(open_agent, database, [{}, {}])
    await database.write(lambda c: store.set_budget(c, "w1", 0.05))
    await database.write(
        lambda c: (
            store.create_session(
                c,
                id="spent",
                work_item_id="w1",
                node_id="implementation",
                hook_point="escalation",
                log_path="/l",
                result_path="/r",
            ),
            c.execute(
                "UPDATE worker_sessions SET status = 'done', cost_usd = 0.07 WHERE id = 'spent'"
            ),
        )
    )
    mid = await _message(database)

    outcome = await _deliver(database, run_dirs, mid)

    assert outcome.kind == delivery.REFUSED
    record = database.read(lambda c: chat.get(c, "w1", mid))
    assert (record["state"], record["breach"]["scope"]) == ("refused", "work_item")
    assert [r["id"] for r in _turns(database)] == ["spent"] and _recorded(database) == []
    assert agent_record(database).current_turn_sid is None


async def test_a_withdrawn_message_starts_no_turn(open_agent, database, run_dirs):
    await _idle_agent(open_agent, database, [{}, {}])
    mid = await _message(database)
    await database.write(lambda c: chat.withdraw(c, "w1"))

    outcome = await _deliver(database, run_dirs, mid)

    assert outcome.kind == delivery.WITHDRAWN
    assert _turns(database) == [] and _recorded(database) == []
    assert agent_record(database).current_turn_sid is None


async def test_a_changed_policy_reopens_the_agent_and_writes_nothing(
    open_agent, database, run_dirs
):
    """An agent runs under the rules it started with: a grant the item gained since is a new
    hash, so the message is not delivered to it, and nothing is consumed or recorded."""
    from support.escalate import _NODE
    from support.harness import v1_resolved

    from kraft.policy import InstancePolicy, InstancePolicyInput
    from kraft.templates.environment import WorkItemTarget

    await _idle_agent(open_agent, database, [{}, {}])
    mid = await _message(database)
    changed = v1_resolved([_NODE]).materialize(
        target=WorkItemTarget.for_repository("target"),
        effective_policy=InstancePolicy.from_input(
            InstancePolicyInput.model_validate({"defaults": {"escalation_grants": ["git-commit"]}})
        ),
    )
    await database.write(
        lambda c: c.execute("UPDATE work_items SET materialized_chain = ?", (changed.to_json(),))
    )

    outcome = await _deliver(database, run_dirs, mid)

    assert (outcome.kind, outcome.why) == (delivery.REOPEN, delivery.RULES)
    assert database.read(lambda c: chat.waiting(c, "w1"))["id"] == mid
    assert _turns(database) == [] and _recorded(database) == []


async def test_a_turn_that_asked_for_a_retry_closes_the_agent_before_the_retry_runs(
    open_agent, database, run_dirs, monkeypatch
):
    """The retry runs only once the close is confirmed, so the turn's end marks the agent
    closing in the same write that clears it: the next message is turned away, and the door's
    wait for the close (`lifecycle._closed_after_turn`) returns once the agent is gone."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await _idle_agent(open_agent, database, [{}, {"sleep": 0.4}])
    mid, next_mid = await _message(database), await _message(database, "again")
    turn = asyncio.ensure_future(_deliver(database, run_dirs, mid))
    await until(lambda: bool(_turns(database)))
    await database.write(
        lambda c: events.append(c, "w1", EscalationEvent.WORK_ITEM_SELF_RETRY_REQUESTED, {})
    )

    outcome = await asyncio.wait_for(turn, 5)

    assert outcome.kind == delivery.DELIVERED
    rec = agent_record(database)
    assert (rec.closing, rec.current_turn_sid) == (True, None)
    declined = await _deliver(database, run_dirs, next_mid, "again")
    assert (declined.kind, declined.why) == (delivery.DECLINED, delivery.CLOSING)
    assert database.read(lambda c: chat.waiting(c, "w1"))["id"] == next_mid
    st = SimpleNamespace(db=database)
    assert await lifecycle._closed_after_turn(st, "w1") is True
    assert agent_record(database) is None and sup.state == supervisor.CLOSED


async def test_a_turn_row_the_agent_never_began_is_failed_when_the_agent_closes(
    open_agent, database
):
    """A delivery committed the row and the close came before the supervisor was told: the row
    must not stay `running` for ever."""
    sup = await _idle_agent(open_agent, database, [{}])

    def commit(c):
        store.create_session(
            c,
            id="orphan",
            work_item_id="w1",
            node_id="implementation",
            hook_point="escalation",
            log_path="/l",
            result_path="/r",
        )
        store.session_running(c, "orphan", sup.launch.proc.pid, None, work_item_id="w1")
        store.agents.set_turn(c, "w1", "orphan")

    await database.write(commit)

    sup.request_close("test")
    await asyncio.wait_for(sup.closed.wait(), 10)
    await until(lambda: agent_record(database) is None)

    assert [(r["id"], r["status"]) for r in _turns(database)] == [("orphan", "failed")]


async def test_a_turn_the_supervisor_cannot_begin_is_failed_and_frees_its_slot(
    open_agent, database, run_dirs, monkeypatch
):
    sup = await _idle_agent(open_agent, database, [{}, {}])
    mid = await _message(database)

    async def cannot(*_a, **_k):
        raise RuntimeError("the agent closed")

    monkeypatch.setattr(sup, "begin_turn", cannot)

    outcome = await _deliver(database, run_dirs, mid)

    assert (outcome.kind, outcome.status) == (delivery.DELIVERED, "failed")
    assert [r["status"] for r in _turns(database)] == ["failed"]
    assert agent_record(database).current_turn_sid is None
    assert sup.link._held == set()


async def test_a_turn_left_with_a_running_job_fails_and_closes_the_agent(
    open_agent, database, monkeypatch
):
    """The job lives in the agent's sandbox, so the agent cannot stay open past a turn that left
    one: the turn fails, and the agent is closing in the write that ends the turn."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    command = "just test --no-testmon 2>&1 | tail -200"
    call = {
        "type": "assistant",
        "message": {
            "content": [
                {
                    "type": "tool_use",
                    "id": "tu1",
                    "name": "Bash",
                    "input": {"command": command, "run_in_background": True},
                }
            ]
        },
    }
    started = {
        "type": "system",
        "subtype": "task_started",
        "task_id": "t1",
        "tool_use_id": "tu1",
        "description": command,
        "is_backgrounded": True,
    }
    sup = await open_agent([{"lines": [call, started]}])

    assert await asyncio.wait_for(sup.first, 5) == "failed"
    await until(lambda: agent_record(database) is None)

    assert sup.state == supervisor.CLOSED


async def test_a_message_an_acp_agent_could_not_be_counted_for_is_refused(
    open_agent, database, run_dirs, monkeypatch
):
    """The pre-turn check's ACP half runs inside the write, with the harness on the agent's
    record: a dollar cap in effect and an agent that reports neither cost nor tokens."""
    _acp_agent(monkeypatch, [])
    await open_agent.stuck()
    row = database.read(lambda c: c.execute("SELECT * FROM work_items").fetchone())
    sup = await open_agent(
        [{}, {}], policy_hash=escalate.policy_hash(database, row, LAUNCH), harness="fake-acp"
    )
    await asyncio.wait_for(sup.first, 5)
    await database.write(lambda c: store.set_budget(c, "w1", 5.0))
    mid = await _message(database)

    outcome = await _deliver(database, run_dirs, mid)

    assert outcome.kind == delivery.REFUSED
    record = database.read(lambda c: chat.get(c, "w1", mid))
    assert (record["state"], record["breach"]["scope"]) == ("refused", "uncountable")
    assert _turns(database) == [] and _recorded(database) == []


@pytest.mark.parametrize("ends", ["by itself", "by a close"])
async def test_a_delivery_a_cancel_reaches_mid_commit_still_begins_its_turn(
    open_agent, database, run_dirs, monkeypatch, ends
):
    """A door's stop cancels the turn's task. The row the write committed must reach the
    supervisor, or the agent would hold a `running` turn nobody watches, and the turn it let
    begin keeps its slot until the turn ends, never freed under it."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    sup = await _idle_agent(open_agent, database, [{}, {} if ends == "by itself" else {"hang": 1}])
    mid = await _message(database)
    begin, reached = sup.begin_turn, asyncio.Event()

    async def slowly(*a, **k):
        reached.set()
        await asyncio.sleep(0.2)
        return await begin(*a, **k)

    monkeypatch.setattr(sup, "begin_turn", slowly)
    turn = asyncio.ensure_future(_deliver(database, run_dirs, mid))
    await asyncio.wait_for(reached.wait(), 5)

    turn.cancel()
    with pytest.raises(asyncio.CancelledError):
        await turn

    if ends == "by a close":
        # The turn is still running: its slot is held, not freed by the cancelled delivery.
        assert len(sup.link._held) == 1
        sup.request_close("test")
        await asyncio.wait_for(sup.closed.wait(), 10)
        await until(lambda: [r["status"] for r in _turns(database)] == ["failed"])
    else:
        await until(lambda: [r["status"] for r in _turns(database)] == ["done"])
        await until(lambda: agent_record(database).current_turn_sid is None)
    await until(lambda: sup.link._held == set())


async def test_a_launch_row_that_is_gone_reopens_the_agent_and_writes_nothing(
    open_agent, database, run_dirs
):
    sup = await _idle_agent(open_agent, database, [{}, {}])
    mid = await _message(database)
    await database.write(
        lambda c: c.execute("DELETE FROM worker_sessions WHERE id = ?", (sup.launch.session_id,))
    )

    outcome = await _deliver(database, run_dirs, mid)

    assert (outcome.kind, outcome.why) == (delivery.REOPEN, delivery.NO_AGENT)
    assert database.read(lambda c: chat.waiting(c, "w1"))["id"] == mid
    assert _turns(database) == [] and _recorded(database) == []
    assert sup.link._held == set()
