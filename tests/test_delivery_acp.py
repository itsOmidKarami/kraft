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

from kraft import delivery, escalate, events, executor, open_agents, paths, store, supervisor
from kraft.acp import log
from kraft.policy import InstancePolicy, InstancePolicyInput
from kraft.store import chat
from kraft.templates.environment import WorkItemTarget
from kraft.vocab import ChainEvent, WorkItemEvent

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


def _chain_on(profile: str) -> str:
    """`w1`'s chain, its escalation turns on `profile`."""
    return (
        v1_resolved([_NODE])
        .materialize(
            target=WorkItemTarget.for_repository("target"),
            effective_policy=InstancePolicy.from_input(
                InstancePolicyInput.model_validate({"defaults": {"escalation_harness": profile}})
            ),
        )
        .to_json()
    )


async def _stuck_on_acp(database, run_dirs, profile: str = "acp") -> None:
    """Item `w1`, stopped for a person, its escalation turns on `profile`."""
    (run_dirs.worktrees / "w1").mkdir(parents=True, exist_ok=True)

    def make(c):
        c.execute("UPDATE work_items SET materialized_chain = ?", (_chain_on(profile),))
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
    # Each turn ends through `finish_turn`, which tells the person the agent replied.
    replied = [
        (e["payload"]["session_id"], e["payload"]["status"])
        for e in database.read(lambda c: events.read_after(c, 0, "w1"))
        if e["type"] == "agent_replied"
    ]
    assert replied == [(t["id"], "done") for t in turns]


@pytest.mark.parametrize(
    ("parts", "cut"),
    [
        ("short", []),
        (
            "huge",
            ["the description", "why it stopped", "the suggestion's reason", "the judge's read"],
        ),
        ("a-huge-reason", ["why it stopped"]),
    ],
    ids=["a-short-item", "an-item-with-huge-parts", "a-huge-reason-keeps-its-suggestion"],
)
async def test_the_longest_message_the_door_takes_fits_an_open_agents_message_frame(
    database, run_dirs, parts, cut
):
    """A control character is six bytes in JSON: a message of them at the door's limit, inside
    a delivered turn's prompt, is still one frame (`control_frames.LINE_LIMIT`), and one more is
    refused. However long the item's description, last stop and judge's read are, each is cut
    to its share with a note, the suggested action and its command are kept, and the message is
    sent whole."""
    from kraft import control_frames

    await _seed_needs_human(database, run_dirs, "w1")
    over = control_frames.LINE_LIMIT  # each part alone would overflow the frame
    if parts != "short":
        huge = parts == "huge"
        stop = {
            "reason": "\U0001f600" * over,  # twelve bytes each as JSON writes it
            "suggested_action": {"action": "retry", "reason": "r" * over if huge else "flaky"},
        }

        def grow(c):
            events.append(c, "w1", WorkItemEvent.NEEDS_HUMAN, stop)
            if huge:
                c.execute("UPDATE work_items SET description = ?", ("\x01" * over,))
                events.append(
                    c,
                    "w1",
                    ChainEvent.JUDGE_VERDICT,
                    {"node_id": "implementation", "reasoning": "j" * over},
                )

        await database.write(grow)
    row = database.read(lambda c: c.execute("SELECT * FROM work_items WHERE id = 'w1'").fetchone())
    longest = "\x01" * (escalate.MESSAGE_MAX_BYTES // 6)

    assert escalate.message_too_long(longest) is None
    assert escalate.message_too_long(longest + "\x01") is not None
    prompt = escalate.turn_prompt(
        database, row, message=longest, auto=False, sandbox=None, bound=True
    )
    control_frames.encode({"t": "message", "turn": 2, "log": "/x" * 100, "prompt": prompt})
    assert prompt.endswith(f"The human's message:\n{longest}")
    # Each part within its share, as JSON writes it; the rest is Kraft's own 2 KiB.
    shares = escalate.MESSAGE_MAX_BYTES + 3 * escalate.PART_MAX_BYTES
    assert len(json.dumps(prompt)) <= shares + 4 * 1024
    kinds = ["the description", "why it stopped", "the suggestion's reason", "the judge's read"]
    assert [what for what in kinds if f"[Kraft cut {what} here" in prompt] == cut
    if parts != "short":
        assert "What Kraft suggests a person do: retry -- " in prompt
        assert "(`kraft item retry`)\n" in prompt
    if parts == "a-huge-reason":
        assert "retry -- flaky (`kraft item retry`)" in prompt


async def test_an_agent_opened_on_a_new_thread_on_another_harness_takes_the_next_message(
    open_agent, database, run_dirs, escalation_profile, monkeypatch
):
    """Thread 1 ran on one ACP harness, then the item's escalation harness changed and a person
    started thread 2. The agent thread 2 opens holds the rules of thread 2's own harness, so the
    next message is delivered to it, not reopened under "changed" rules (Kraft-nqghj)."""
    monkeypatch.setattr(supervisor, "POLL_S", 0.05)
    other = json.loads((paths.default_harnesses_dir() / "fake-acp.yaml").read_text())
    (paths.default_harnesses_dir() / "fake-acp-b.yaml").write_text(
        json.dumps({**other, "id": "fake-acp-b"})
    )
    write_harness_profiles(escalation_profile, {"acp-b": {"provider": "fake-acp-b"}})
    await _stuck_on_acp(database, run_dirs, "acp-b")
    dispatch = escalate.dispatch(
        database, run_dirs, work_item_id="w1", message="one", launch=LAUNCH
    )
    assert await asyncio.wait_for(dispatch, 30) == "done"
    assert await open_agents.close(database, "w1", timeout=10)
    # What makes thread 2's launch differ from its delivery: a thread 1 to resume, on its own
    # harness, whose profile file is not thread 2's.
    row = database.read(lambda c: c.execute("SELECT * FROM work_items").fetchone())
    assert row["escalation_session_id"] is not None
    assert escalate._thread_runtime(database, "w1", 1)["harness"] == "fake-acp-b"
    await database.write(
        lambda c: c.execute("UPDATE work_items SET materialized_chain = ?", (_chain_on("acp"),))
    )
    _sent().unlink(missing_ok=True)  # thread 1's agent's updates

    second = escalate.dispatch(
        database, run_dirs, work_item_id="w1", message="two", launch=LAUNCH, new_thread=True
    )
    assert await asyncio.wait_for(second, 30) == "done"
    sup = open_agent.started[-1]
    rec = agent_record(database)
    assert (rec.thread, rec.harness) == (2, "fake-acp")
    row = database.read(lambda c: c.execute("SELECT * FROM work_items").fetchone())
    assert rec.policy_hash == escalate.policy_hash(database, row, LAUNCH)
    await asyncio.to_thread(until_sent, "available_commands_update", "session_info_update")
    mid = await database.write(lambda c: chat.create(c, "w1", thread=2, text="three", sender="h"))
    third = await asyncio.wait_for(
        delivery.deliver(
            database,
            run_dirs,
            work_item_id="w1",
            message="three",
            launch=LAUNCH,
            message_id=mid,
            cursor=database.read(lambda c: events.last_seq(c, "w1")),
        ),
        30,
    )

    assert (third.kind, third.status) == (delivery.DELIVERED, "done")
    assert supervisor.get("w1") is sup
