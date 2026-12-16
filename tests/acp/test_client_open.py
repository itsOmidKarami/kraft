"""An open driver (`spec.open`): a prompt per `message` frame on one session, a log per turn, and
the turn's end last in it."""

from __future__ import annotations

import json
import time

import pytest
from support.acp import (
    ControlEnds,
    client_process,
    events,
    fake_gate,
    log_records,
    message,
    open_inprocess,
    play_open,
    recorded,
    run_client,
)

from kraft.acp import log

DENY_BASH = {"policy": True, "always_deny": ["Bash"], "tool_names": {"execute": ["Bash"]}}


def _sent(tmp_path) -> list[dict]:
    """The `session/prompt` requests the fake agent was sent, in order."""
    return [m for m in recorded(tmp_path) if m.get("method") == "session/prompt"]


def _texts(tmp_path) -> list[str]:
    return [m["params"]["prompt"][0]["text"] for m in _sent(tmp_path)]


def test_two_messages_are_two_prompts_on_one_session(tmp_path):
    frames, code = play_open(tmp_path)

    assert code == 143
    assert [f["t"] for f in frames] == ["hello", "ready", "turn_end", "turn_end", "gone"]
    assert frames[1]["session"] == _sent(tmp_path)[0]["params"]["sessionId"]
    assert frames[2:4] == [
        {"t": "turn_end", "turn": n, "stop": "end_turn", "code": 0} for n in (1, 2)
    ]
    assert frames[4] == {"t": "gone", "why": "close"}
    methods = [m.get("method") for m in recorded(tmp_path)]
    assert methods.count("session/new") == 1 and methods.count("session/prompt") == 2
    assert len({m["params"]["sessionId"] for m in _sent(tmp_path)}) == 1


@pytest.mark.parametrize(
    ("flags", "fields", "env", "settles"),
    [
        ("", {}, {}, False),
        (
            "ask_all,end_on_reject",
            DENY_BASH,
            {
                "KRAFT_FAKE_ACP_CALLS": json.dumps(
                    [{"id": "c1", "name": "shell", "kind": "execute"}]
                )
            },
            True,
        ),
        ("unprompted=400:stderr", {}, {}, False),
    ],
    ids=["plain", "after-a-continuing-round", "stderr-between-turns"],
)
def test_every_turn_log_ends_with_its_turn_end(tmp_path, flags, fields, env, settles):
    """`turn_end` is the last line of a turn's log: after a `continuing` round, and with the
    agent's stderr between turns held back for the next turn's log."""
    ends = ControlEnds()
    with client_process(tmp_path, flags, control=ends, open=True, env=env, **fields) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        ends.read(until="turn_end")
        if "unprompted" in flags:
            time.sleep(0.7)  # the agent's stderr line lands while no turn is running
        ends.send(message(2, "two", tmp_path / "turn-2.log"))
        ends.read(until="turn_end")
        ends.send({"t": "close"})
        ends.read(timeout=10)
        proc.wait(30)
    first, second = log_records(tmp_path / "turn-1.log"), log_records(tmp_path / "turn-2.log")
    for recs in (first, second):
        assert [r["event"] for r in recs if r["dir"] == "client"][-1] == "turn_end"
        assert recs[-1]["event"] == "turn_end"
        assert len(events(recs, "turn_end")) == 1  # not one per `stop`
    assert bool(events(first, "continuing")) is settles
    if "unprompted" in flags:
        assert [r["event"] for r in second if r["dir"] == "client"][:3] == [
            "session",
            "stderr",
            "prompting",
        ]
        assert not events(first, "stderr")


@pytest.mark.parametrize("how", ["close", "eof"])
def test_what_the_agent_wrote_to_stderr_between_turns_is_in_the_log_when_the_driver_ends_idle(
    tmp_path, how
):
    """Held lines wait for the next turn's log; with no next turn they go into the last one,
    after its `turn_end`, rather than being lost with the process."""
    ends = ControlEnds()
    with client_process(tmp_path, "unprompted=400:stderr", control=ends, open=True) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        ends.read(until="turn_end")
        time.sleep(0.7)  # the agent's stderr line lands while no turn is running
        if how == "close":
            ends.send({"t": "close"})
        else:
            ends.eof()
        ends.read(timeout=10)
        assert proc.wait(30) == 143
    recs = log_records(tmp_path / "turn-1.log")
    seen = [r["event"] for r in recs if r["dir"] == "client"]
    assert seen[-2:] == ["turn_end", "stderr"]
    assert events(recs, "stderr")[0]["text"] == "idle-noise"


def test_a_later_turns_log_opens_with_the_session_line_naming_the_model(tmp_path):
    play_open(tmp_path)

    for n in (1, 2):
        recs = log_records(tmp_path / f"turn-{n}.log")
        assert recs[0]["event"] == "session"
        assert recs[0]["model"] == "fake-model" and recs[0]["turn"] == n
        assert recs[0]["continued"] is (n == 2)


def test_each_turns_session_line_names_the_cost_the_last_turn_ended_with(tmp_path):
    play_open(tmp_path, "cost_grows", prompts=("one", "two", "three"))

    lines = [events(log_records(tmp_path / f"turn-{n}.log"), "session")[0] for n in (1, 2, 3)]
    assert [line.get("cost_before") for line in lines] == [None, 0.25, 0.5]
    assert "cost_before" not in lines[0]  # a process's first turn has no baseline


@pytest.mark.parametrize(
    ("flags", "fields"),
    [
        ("no_resume,replay,replay_cost,no_cost", {"resume": "old-session"}),
        ("bool_cost", {}),
    ],
    ids=["a-replayed-cost-is-history", "a-boolean-amount-is-no-cost"],
)
def test_a_cost_that_is_not_the_agents_own_is_never_the_next_turns_baseline(
    tmp_path, flags, fields
):
    play_open(tmp_path, flags, **fields)

    lines = [events(log_records(tmp_path / f"turn-{n}.log"), "session")[0] for n in (1, 2)]
    assert ["cost_before" in line for line in lines] == [False, False]


def test_a_one_shot_launch_never_writes_a_baseline(tmp_path):
    done, recs = run_client(tmp_path, "cost_grows")

    assert done.returncode == 0
    assert events(recs, "session") and "cost_before" not in events(recs, "session")[0]


async def test_a_cost_that_lands_before_turn_end_is_in_the_next_turns_baseline(
    tmp_path, monkeypatch
):
    """The baseline is the cost when `turn_end` was written, so a late cost inside the turn (a
    check still running holds it open) is that turn's spend and not the next one's."""
    call = {"id": "c1", "name": "shell", "kind": "execute", "ask": False}
    client, control, out, task = open_inprocess(
        tmp_path,
        monkeypatch,
        "unprompted=100:cost",  # $1.00 reported 0.1 s after the answer, while the check waits
        ask=fake_gate({"Bash": "allow"}, delay=0.4),
        env={"KRAFT_FAKE_ACP_CALLS": json.dumps([call])},
        policy=True,
        tool_names={"execute": ["Bash"]},
    )
    await control.until("ready")
    control.send(message(1))
    await control.until("turn_end")
    control.send(message(2))
    await control.until("turn_end", 2)
    control.send({"t": "close"})
    assert await task == 143
    sessions = events(list(log.records(out.getvalue().splitlines())), "session")
    assert [s.get("cost_before") for s in sessions] == [None, 1.0]


def test_a_message_with_no_log_keeps_the_current_one_and_still_gets_its_session_line(tmp_path):
    ends = ControlEnds()
    with client_process(tmp_path, control=ends, open=True) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        ends.read(until="turn_end")
        ends.send(message(2, "two"))  # no `log`: the file already being written
        ends.read(until="turn_end")
        ends.send({"t": "close"})
        ends.read(timeout=10)
        proc.wait(30)
    sessions = events(log_records(tmp_path / "turn-1.log"), "session")
    assert [s.get("turn") for s in sessions] == [1, 2]


@pytest.mark.parametrize(
    ("flags", "system_prompt"),
    [("no_system_prompt", False), ("", True)],
    ids=["folded-into-the-first-prompt", "system-prompt-object"],
)
def test_the_context_is_sent_once_per_process_not_per_message(tmp_path, flags, system_prompt):
    play_open(tmp_path, flags, ("one", "two", "three"))

    texts = _texts(tmp_path)
    if system_prompt:
        assert texts == ["one", "two", "three"]
        new = next(m for m in recorded(tmp_path) if m.get("method") == "session/new")
        assert "ctx" in json.dumps(new["params"]["systemPrompt"])
    else:
        assert texts == ["ctx\n\none", "two", "three"]


def test_a_message_while_a_turn_runs_is_ignored_and_logged(tmp_path):
    ends = ControlEnds()
    with client_process(tmp_path, "slow", control=ends, open=True) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        deadline = time.monotonic() + 30
        while not _sent(tmp_path):
            assert time.monotonic() < deadline, "the turn never started"
            time.sleep(0.05)
        ends.send(message(2, "two", tmp_path / "turn-2.log"))
        ends.send({"t": "close"})
        frames = ends.read(timeout=10)
        assert proc.wait(30) == 143
    ignored = events(log_records(tmp_path / "turn-1.log"), "control_ignored")
    assert [e["frame"] for e in ignored] == ["message"]
    assert len(_sent(tmp_path)) == 1 and not (tmp_path / "turn-2.log").exists()
    assert not any(f["t"] == "turn_end" for f in frames)


@pytest.mark.parametrize("how", ["close", "eof"])
def test_a_close_or_eof_before_the_first_message_prompts_nothing(tmp_path, how):
    ends = ControlEnds()
    with client_process(tmp_path, control=ends, open=True) as proc:
        frames = ends.read(until="ready")
        if how == "close":
            ends.send({"t": "close"})
        else:
            ends.eof()
        frames += ends.read(timeout=5)
        assert proc.wait(30) == 143
    assert [f["t"] for f in frames] == ["hello", "ready", "gone"]
    assert not _sent(tmp_path)


@pytest.mark.parametrize(
    ("flags", "fields", "env", "event"),
    [
        (
            "",
            DENY_BASH,
            {
                "KRAFT_FAKE_ACP_CALLS": json.dumps(
                    [{"id": "c1", "kind": "execute", "name": "shell", "ask": False}]
                )
            },
            "policy_violation",
        ),
        (
            "ask_all,end_on_reject",
            {**DENY_BASH, "max_continuations": 0},
            {
                "KRAFT_FAKE_ACP_CALLS": json.dumps(
                    [{"id": "c1", "kind": "execute", "name": "shell"}]
                )
            },
            "rejection_limit",
        ),
    ],
    ids=["a-violation", "the-rejection-limit"],
)
def test_a_violation_or_a_rejection_limit_ends_the_driver_with_no_turn_end(
    tmp_path, flags, fields, env, event
):
    ends = ControlEnds()
    with client_process(tmp_path, flags, control=ends, open=True, env=env, **fields) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        frames = ends.read(timeout=15)
        assert proc.wait(30) == 77
    recs = log_records(tmp_path / "turn-1.log")
    assert events(recs, event) and not events(recs, "turn_end")
    assert not any(f["t"] == "turn_end" for f in frames)
