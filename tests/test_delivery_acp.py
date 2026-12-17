"""An ACP agent kept open from end to end: a person's message launches it open
(`escalate.dispatch`), and the next one is delivered to it as a turn of its own
(`delivery.deliver`), over Kraft's real ACP driver and the stand-in agent. The agent sends the
updates codex-acp was measured sending unasked (`idle_updates`), one of them between the turns."""

from __future__ import annotations

import asyncio
import json
import sys
import time

import pytest
from support.acp import FAKE
from support.escalate import (  # noqa: F401 -- autouse
    _NODE,
    _seed_needs_human,
    fixture_escalation_profile,
)
from support.harness import v1_resolved, write_harness_profiles
from support.open_agent import agent_record, fixture_open_agent  # noqa: F401 -- the fixture

from kraft import delivery, escalate, events, executor, paths, store, supervisor
from kraft.acp import log
from kraft.policy import InstancePolicy, InstancePolicyInput
from kraft.store import chat
from kraft.templates.environment import WorkItemTarget

LAUNCH = executor.LaunchContext(repo_entry=None, skills_dir=None)


def _sent():
    """Where the stand-in agent notes each unasked update once it has sent it."""
    return paths.kraft_home() / "sent"


def until_sent(*kinds: str) -> None:
    """Until the agent has sent exactly `kinds`, and a moment for the driver to read the last."""
    deadline = time.monotonic() + 20
    while (_sent().read_text().split() if _sent().exists() else []) != list(kinds):
        assert time.monotonic() < deadline, "the agent never sent its update"
        time.sleep(0.02)
    time.sleep(0.1)


@pytest.fixture(autouse=True)
def acp_profile(escalation_profile):
    """The escalation profile `acp`, on an ACP entry running the stand-in agent: its flags ride
    in the command, as nothing else of a test's environment reaches it."""
    entry = {
        "id": "fake-acp",
        "kind": "acp",
        "command": [
            "env",
            "KRAFT_FAKE_ACP=idle_updates,cost_grows",
            f"KRAFT_FAKE_ACP_SENT={_sent()}",
            sys.executable,
            str(FAKE),
        ],
        "reports": ["tokens", "cost"],
    }
    harnesses = paths.default_harnesses_dir()
    harnesses.mkdir(parents=True, exist_ok=True)
    (harnesses / "fake-acp.yaml").write_text(json.dumps(entry))
    write_harness_profiles(escalation_profile, {"acp": {"provider": "fake-acp"}})


async def _stuck_on_acp(database, run_dirs) -> None:
    """Item `w1`, stopped for a person, its escalation turns on the profile `acp`."""
    chain = v1_resolved([_NODE]).materialize(
        target=WorkItemTarget.for_repository("target"),
        effective_policy=InstancePolicy.from_input(
            InstancePolicyInput.model_validate({"defaults": {"escalation_harness": "acp"}})
        ),
    )
    (run_dirs.worktrees / "w1").mkdir(parents=True, exist_ok=True)

    def make(c):
        c.execute("UPDATE work_items SET materialized_chain = ?", (chain.to_json(),))
        store.enter_node(c, "w1", "implementation")
        store.mark_needs_human(c, "w1", "implementation", "stuck", kind="failed")

    await database.write(make)


def _turns(database):
    return database.read(
        lambda c: c.execute(
            "SELECT id, status, log_path, cost_usd FROM worker_sessions "
            "WHERE hook_point = 'escalation' ORDER BY created_at, rowid"
        ).fetchall()
    )


async def test_a_persons_two_messages_are_two_turns_of_one_open_acp_agent(
    open_agent, database, run_dirs, monkeypatch
):
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    await _stuck_on_acp(database, run_dirs)

    first = await asyncio.wait_for(
        escalate.dispatch(database, run_dirs, work_item_id="w1", message="one", launch=LAUNCH), 30
    )

    assert first == "done"
    [sup] = open_agent.started
    assert sup.state == supervisor.IDLE
    row = database.read(lambda c: c.execute("SELECT * FROM work_items").fetchone())
    rec = agent_record(database)
    assert rec.harness == "fake-acp"
    # What gives turn 1 its handshake's time (`supervisor.Turn.handshake_s`).
    assert sup.launch.agent.protocol == "acp"
    assert rec.policy_hash == escalate.policy_hash(database, row, LAUNCH)
    # The `session_info_update` the agent sends half a second after a turn lands idle.
    await asyncio.to_thread(until_sent, "available_commands_update", "session_info_update")
    mid = await database.write(lambda c: chat.create(c, "w1", thread=1, text="two", sender="h"))
    second = await asyncio.wait_for(
        delivery.deliver(
            database,
            run_dirs,
            work_item_id="w1",
            message="two",
            launch=LAUNCH,
            message_id=mid,
            cursor=database.read(lambda c: events.last_seq(c, "w1")),
        ),
        30,
    )

    assert (second.kind, second.status) == (delivery.DELIVERED, "done")
    assert sup.state == supervisor.IDLE and supervisor.get("w1") is sup  # the same agent
    turns = _turns(database)
    assert [t["status"] for t in turns] == ["done", "done"]
    assert len({t["log_path"] for t in turns}) == 2  # each turn its own log
    for t in turns:
        recs = list(log.records(open(t["log_path"]).read().splitlines()))
        ends = [r for r in recs if r.get("event") in ("turn_end", "policy_violation")]
        assert [r["event"] for r in ends] == ["turn_end"]
    # The running cost is $0.25 a prompt: each turn counts its own.
    assert [t["cost_usd"] for t in turns] == [pytest.approx(0.25), pytest.approx(0.25)]


async def test_the_longest_message_the_door_takes_fits_an_open_agents_message_frame(
    database, run_dirs
):
    """A control character is six bytes in JSON: a message of them at the door's limit, inside
    a short item's turn prompt, is still one frame (`control_frames.LINE_LIMIT`), and one more is
    refused. A long item description can still overflow it (Kraft-21k65)."""
    from kraft import control_frames

    await _seed_needs_human(database, run_dirs, "w1")
    row = database.read(lambda c: c.execute("SELECT * FROM work_items WHERE id = 'w1'").fetchone())
    longest = "\x01" * (escalate.MESSAGE_MAX_BYTES // 6)

    assert escalate.message_too_long(longest) is None
    assert escalate.message_too_long(longest + "\x01") is not None
    prompt = escalate.turn_prompt(database, row, message=longest, auto=False, sandbox=None)
    control_frames.encode({"t": "message", "turn": 2, "log": "/x" * 100, "prompt": prompt})
