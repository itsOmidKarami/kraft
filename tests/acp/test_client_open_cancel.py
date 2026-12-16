"""An open driver cancels a turn on the worker's word (`cancel{turn}`) and keeps the agent; a
cancel nothing answers, and a `close` or SIGINT around one, end it as a pause does."""

from __future__ import annotations

import json
import signal
import time

import pytest
from support.acp import (
    ControlEnds,
    client_process,
    events,
    log_records,
    message,
    recorded,
)

from kraft.acp import log

DENY_BASH = {"policy": True, "always_deny": ["Bash"], "tool_names": {"execute": ["Bash"]}}
ONE_CALL = {"KRAFT_FAKE_ACP_CALLS": json.dumps([{"id": "c1", "name": "shell", "kind": "execute"}])}


def _cancels(tmp_path) -> int:
    return [m.get("method") for m in recorded(tmp_path)].count("session/cancel")


def _prompts(tmp_path) -> int:
    return [m.get("method") for m in recorded(tmp_path)].count("session/prompt")


def _wait_log(path, match, timeout=10.0) -> None:
    """Until a record of `path` satisfies `match`: the turn is where the test needs it."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if path.exists() and any(match(r) for r in log.records(path.read_text().splitlines())):
            return
        time.sleep(0.05)
    raise TimeoutError(f"the log {path} never showed it")


def _prompting(rec) -> bool:
    return rec.get("event") == "prompting"


def _rejected(rec) -> bool:
    return rec.get("event") == "ask" and rec.get("answer") == "reject_once"


@pytest.mark.parametrize(
    ("flags", "env", "fields", "ready"),
    [
        ("slow_on=1", {}, {}, _prompting),
        ("ask_all,end_on_reject,slow_on=1", ONE_CALL, DENY_BASH, _rejected),
    ],
    ids=["plain", "after-a-rejection"],
)
def test_a_cancel_ends_the_turn_cancelled_and_keeps_the_agent(tmp_path, flags, env, fields, ready):
    """The agent's answer is the turn's (`stop`, with its usage), `turn_end` says `cancelled`,
    and nothing continues the turn even though a rejection ended it `cancelled` too."""
    ends = ControlEnds()
    with client_process(tmp_path, flags, control=ends, open=True, env=env, **fields) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        _wait_log(tmp_path / "turn-1.log", ready)
        ends.send({"t": "cancel", "turn": 1})
        frames = ends.read(until="turn_end")
        assert proc.poll() is None  # the agent stays open
        ends.send({"t": "close"})
        ends.read(timeout=10)
        assert proc.wait(30) == 143
    assert [f for f in frames if f["t"] == "turn_end"] == [
        {"t": "turn_end", "turn": 1, "stop": "cancelled", "code": 0}
    ]
    recs = log_records(tmp_path / "turn-1.log")
    assert [r["event"] for r in recs if r["dir"] == "client"][-2:] == ["stop", "turn_end"]
    assert events(recs, "stop")[-1]["stop_reason"] == "cancelled"
    assert any(r.get("msg", {}).get("result", {}).get("usage") for r in recs)
    assert not events(recs, "continuing")
    assert (_cancels(tmp_path), _prompts(tmp_path)) == (1, 1)


def test_the_next_message_after_a_cancel_is_a_prompt_on_the_same_session(tmp_path):
    ends = ControlEnds()
    with client_process(tmp_path, "slow_on=1", control=ends, open=True) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        _wait_log(tmp_path / "turn-1.log", _prompting)
        ends.send({"t": "cancel", "turn": 1})
        ends.read(until="turn_end")
        ends.send(message(2, "two", tmp_path / "turn-2.log"))
        frames = ends.read(until="turn_end")
        ends.send({"t": "close"})
        ends.read(timeout=10)
        proc.wait(30)
    assert frames[-1] == {"t": "turn_end", "turn": 2, "stop": "end_turn", "code": 0}
    prompts = [m for m in recorded(tmp_path) if m.get("method") == "session/prompt"]
    assert len(prompts) == 2 and len({m["params"]["sessionId"] for m in prompts}) == 1


def test_an_unanswered_cancel_logs_cancel_timeout_and_exits_130(tmp_path):
    """`late` answers the cancel a second on, after the driver gave up at 0.3 s: closing is the
    plain answer, so the agent is ended and no `turn_end` says the turn finished."""
    ends = ControlEnds()
    with client_process(
        tmp_path, "slow_on=1,late", control=ends, open=True, cancel_wait_s=0.3
    ) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        _wait_log(tmp_path / "turn-1.log", _prompting)
        ends.send({"t": "cancel", "turn": 1})
        frames = ends.read(timeout=10)
        assert proc.wait(30) == 130
    recs = log_records(tmp_path / "turn-1.log")
    assert events(recs, "cancel_timeout")
    assert not events(recs, "turn_end") and "turn_end" not in [f["t"] for f in frames]
    assert not events(recs, "policy_violation")  # its late answer is not a violation


@pytest.mark.parametrize("how", ["sigint", "cancel-frame", "sigterm"])
def test_a_close_while_a_cancel_is_out_waits_for_its_answer(tmp_path, how):
    """The agent answers the cancel after a second (`late`); a `close` (or SIGTERM) 100 ms in must
    not end it first (it is given 0.2 s to leave on its own), or the turn's `stop` and its usage
    are lost."""
    ends = ControlEnds()
    with client_process(
        tmp_path, "slow_on=1,late", control=ends, open=True, cancel_wait_s=3.0, grace_s=0.2
    ) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        _wait_log(tmp_path / "turn-1.log", _prompting)
        if how == "sigint":
            proc.send_signal(signal.SIGINT)
        else:
            ends.send({"t": "cancel", "turn": 1})
        time.sleep(0.1)
        if how == "sigterm":
            proc.send_signal(signal.SIGTERM)
        else:
            ends.send({"t": "close"})
        ends.read(timeout=10)
        code = proc.wait(30)
    recs = log_records(tmp_path / "turn-1.log")
    assert code == (130 if how == "sigint" else 143)
    assert events(recs, "stop")[-1]["stop_reason"] == "cancelled"
    assert any(r.get("msg", {}).get("result", {}).get("usage") for r in recs)
    assert not events(recs, "cancel_timeout")


def test_sigint_mid_turn_in_open_mode_logs_stop_and_exits_130_with_no_failed_result(tmp_path):
    ends = ControlEnds()
    with client_process(tmp_path, "slow_on=1", control=ends, open=True) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        _wait_log(tmp_path / "turn-1.log", _prompting)
        proc.send_signal(signal.SIGINT)  # the client only: the fake ignores SIGINT itself
        ends.read(timeout=10)
        assert proc.wait(30) == 130
    recs = log_records(tmp_path / "turn-1.log")
    assert events(recs, "stop")[-1]["stop_reason"] == "cancelled"
    assert not events(recs, "turn_end")
    result = tmp_path / "result.json"  # a pause is not a failed result
    assert not result.exists() or json.loads(result.read_text()).get("status") != "failed"


@pytest.mark.parametrize("turn", [2, True], ids=["another-turn", "a-bool"])
def test_a_cancel_for_a_turn_that_is_not_the_live_one_is_ignored(tmp_path, turn):
    ends = ControlEnds()
    with client_process(tmp_path, "slow_on=1", control=ends, open=True) as proc:
        ends.read(until="ready")
        ends.send(message(1, "one", tmp_path / "turn-1.log"))
        _wait_log(tmp_path / "turn-1.log", _prompting)
        ends.send({"t": "cancel", "turn": turn})
        _wait_log(
            tmp_path / "turn-1.log",
            lambda r: r.get("event") == "control_ignored" and r.get("frame") == "cancel",
        )
        assert _cancels(tmp_path) == 0
        ends.send({"t": "cancel", "turn": 1})  # the live turn's own still ends it
        ends.read(until="turn_end")
        ends.send({"t": "close"})
        ends.read(timeout=10)
        proc.wait(30)
